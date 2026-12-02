from datetime import UTC, datetime
from pathlib import Path
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text, event

# run_id = datetime.now(timezone.utc).isoformat(timespec="seconds")
db = SQLAlchemy()  # Initialize SQLAlchemy instance


class DownloadsHistory(db.Model):
    __tablename__ = "downloads_history"
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.String, nullable=False)
    timestamp = db.Column(db.String, nullable=False)
    entry_id = db.Column(db.String, nullable=False)
    file_type = db.Column(db.String, nullable=False)
    url = db.Column(db.String)
    filename = db.Column(db.String)
    status = db.Column(db.String, nullable=False)
    http_status = db.Column(db.Integer)
    error_message = db.Column(db.String)
    size_bytes = db.Column(db.Integer)

DOWNLOADS_CURRENT_STATE_ = """ 
CREATE VIEW IF NOT EXISTS downloads_current_state AS 
    SELECT 
    id,
    entry_id,
    file_type,
    url,
    filename,
    status,
    http_status,
    error_message,
    attempts,
    timestamp AS last_attempt_time,
    size_bytes
    FROM (
        SELECT *,
                ROW_NUMBER() OVER (PARTITION BY entry_id, file_type ORDER BY id DESC)
                AS rn,
                COUNT(*) OVER (PARTITION BY entry_id, file_type) AS attempts
        FROM downloads_history
    ) subquery
    WHERE rn = 1;
"""    

event.listen(DownloadsHistory.__table__,
              'after_create',
                lambda target, connection, **kw: connection.execute(text(DOWNLOADS_CURRENT_STATE_)),)

class DownloadsCurrentState(db.Model):
    __tablename__ = "downloads_current_state"
    __table_args__ = {"info": {"is_view": True}}
   
    id = db.Column(db.Integer, primary_key=True)
    entry_id = db.Column(db.String, primary_key=True)
    file_type = db.Column(db.String, primary_key=True)
    url = db.Column(db.String)
    filename = db.Column(db.String)
    status = db.Column(db.String, nullable=False)
    http_status = db.Column(db.Integer)
    error_message = db.Column(db.String)
    attempts = db.Column(db.Integer, nullable=False)
    last_attempt_time = db.Column(db.String, nullable=False)
    size_bytes = db.Column(db.Integer)

class Tracker:
    def __init__(self,  run_id=None):
        if run_id:
            self.run_id = run_id
        else: self.run_id = datetime.now(UTC).isoformat(timespec="seconds")


    def add_record(
        self,
        entry_id,
        file_type,
        status,
        filename=None,
        url=None,
        http_status=None,
        error_message=None,
        size_bytes=None,
    ):
        timestamp = datetime.now(UTC).isoformat(timespec="seconds")
        new_record = DownloadsHistory(
            run_id=self.run_id,
            timestamp=timestamp,
            entry_id=entry_id,
            file_type=file_type,
            url=url,
            filename=filename,
            status=status,
            http_status=http_status,
            error_message=error_message,
            size_bytes=size_bytes,
        )
        db.session.add(new_record)
        db.session.commit()


    def get_records_history(self):
        return DownloadsHistory.query.all()


    def get_records_current_state(self):
        return DownloadsCurrentState.query.all()

    def get(self, entry_id, file_type):
        return DownloadsCurrentState.query.filter_by(
            entry_id=entry_id, file_type=file_type
        ).first()
    
    def should_download(self, entry_id, file_type, file_path):
        row = self.get(entry_id, file_type)
        if row is None:  # ни разу не пробовали
            return True  # No record exists, should download
        if row["status"] == "not_found":  # 404 — повтор не поможет
            return False
        if row["status"] == "ok":
            file_path = Path(file_path)
            if file_path.exists() and file_path.stat().st_size > 0:
                return False  # уже есть, качать не нужно
        return True  # Download if the last status was not 'success'
