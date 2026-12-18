"""


get_afdb_response(uniprot_id)  — один запрос к API AlphaFold по accession,
                                 возвращает список записей (моделей)
collect_urls(entry)            — из записи собрать словарь «тип файла → ссылка»
download_files(url_dictionary) — скачать все ссылки из словаря по кусочкам
                                 в папку, файлы вида P12345_model.cif
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

import requests  # to make HTTP requests to the API
from flask import Flask, render_template, request

from protein_api.downloader import DB_PATH, FILE_TYPES, LIMIT, ProtDownloader
from protein_api.rate_limiter import RateLimiter
from protein_api.tracker import Tracker, db

BASE_DIR = Path(__file__).resolve().parent
REFS_DIR = BASE_DIR / "uniprot_dicts"
OUT_DIR = BASE_DIR / "downloads"

FILTERS = {
    "protein_name": "Название белка",
    "gene": "Ген",
    "organism": "Организм (ID или латинское название)",
    "keyword": "Ключевое слово (только для человека)",
}


FORMATS = {key: (None, None, title) for key, (_, title) in FILE_TYPES.items()}
FORMATS["all"] = (
    None,
    None,
    "все доступные файлы ",
)  # такая возможность есть только в коллабе, в вебе не нужна ???


app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{DB_PATH}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
with app.app_context():
    real_tables = [t for t in db.metadata.sorted_tables if not t.info.get("is_view")]
    db.metadata.create_all(bind=db.engine, tables=real_tables)
#  Поиск ID через UniProt — uniprot.org/help/api_queries

tracker = Tracker()
limiters = {
    "rest.uniprot.org": RateLimiter(min_interval=0.2),
    "alphafold.ebi.ac.uk": RateLimiter(min_interval=0.25),
}
protloader = ProtDownloader(tracker=tracker, limiters=limiters)


def build_query(chosen: str, value: str) -> str:
    quoted = f'"{value}"' if " " in value else value
    if chosen == "protein_name":
        condition = f"protein_name:{quoted}"
    elif chosen == "gene":
        condition = f"gene:{quoted}"
    elif chosen == "organism":
        condition = (
            f"organism_id:{value}" if value.isdigit() else f"organism_name:{quoted}"
        )
    else:
        condition = (
            f"keyword:{value.upper()}"
            if re.fullmatch(r"(?i)KW-\d{4}", value)
            else f"keyword:{quoted}"
        )
    return f"(database:alphafolddb) AND ({condition})"


def read_csv(name: str) -> list[dict]:
    path = REFS_DIR / name
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


@app.route("/", methods=["GET", "POST"])
def index():
    message = query = error = None
    form = request.form if request.method == "POST" else {}

    if request.method == "POST":
        chosen = form.get("filter", "gene")
        value = (form.get("value") or "").strip()
        file_type = form.get("format", "cif")

        if chosen not in FILTERS or file_type not in FILE_TYPES:
            error = "Неизвестный фильтр или тип файла."
        elif not value:
            error = "Введите значение фильтра."
        else:
            query = build_query(chosen, value)
            try:
                stats = protloader.download(query, file_type, OUT_DIR)
                message = (
                    f"Найдено белков: {stats['total']}, обработано: {stats['processed']} "
                    f"(с моделью {stats['ok']}, без модели {stats['no model']}), "
                    f"скачано файлов: {stats['files']}, пропущено (уже были): {stats['skipped']}, "
                    f"ошибок: {stats['failed']}. Папка: {OUT_DIR}"
                )
            except requests.HTTPError as e:
                error = f"Сервер ответил ошибкой: {e}"
            except Exception as e:  # noqa: BLE001
                error = f"Ошибка: {e}"

    return render_template(
        "base.html",
        filters=FILTERS,
        file_types=FILE_TYPES,
        limit=LIMIT,
        organisms=read_csv("organisms.csv"),
        keywords=read_csv("keywords.csv"),
        form=form,
        message=message,
        query=query,
        error=error,
        tab=form.get("tab", "download"),
    )


if __name__ == "__main__":
    app.run(port=5002, debug=True)
