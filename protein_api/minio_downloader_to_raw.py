"""ProtDownloader, который пишет в бакет MinIO вместо папки.

Ключи в бакете:
alphafold/api/{ACC}/{sha256}.json
metadata/{sha256}.tsv
 в хлюч ставится хэш

Имя файла берётся из URL как есть (AF-P04637-F1-model_v4.cif), чтобы не терять версию модели.
"""

from datetime import UTC, datetime
from pathlib import Path

import requests
from botocore.exceptions import BotoCoreError, ClientError

from .downloader_to_raw import ProtDownloader
from .rate_limiter import RateLimiter
from .s3_service import S3BucketService
from .tracker import Tracker
import hashlib

class MinioDownloader(ProtDownloader):
    def __init__(
        self,
        tracker: Tracker,
        storage: S3BucketService,
        limiters: dict[str, RateLimiter] | None = None,
    ):
        super().__init__(tracker=tracker, limiters=limiters)
        self.storage = storage

    def download(self, query: str, wanted: str, out: Path | None = None) -> dict:
        self.tracker.run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        return super().download(query, wanted, out)

    def put_if_new(self, prefix: str, body: bytes, ext: str, content_type: str) -> None:
        digest = hashlib.sha256(body).hexdigest()
        key = f"{prefix}/{digest}.{ext}"
        if self.storage.exists(key):
            print(f"Skip if {key} already exists")
            return
        self.storage.put_object(key, body, content_type)

    def save_api_response(self, uniprot_id: str, response: requests.Response) -> None:
      #  key = f"alphafold/api/{uniprot_id}/{self.tracker.run_id}.json"
#        self.storage.put_object(key, response.content, "application/json")
# поменяла на put_if_new
        self.put_if_new(f"alphafold/api/{uniprot_id}", response.content, "json", "application/json")

    def save_metadata(self, rows: list[dict], out: Path | None) -> None:
     #   key = f"metadata/{self.tracker.run_id}.tsv"
        body = self.metadata_to_tsv(rows).encode("utf-8")
        self.put_if_new("metadata", body, "tsv", "text/tab-separated-values")

    def should_download(self, entry_id: str, file_type: str, key: str) -> bool:
        row = self.tracker.get(entry_id, file_type)
        if row is None:
            return True
        if row.status == "not_found":
            return False
        return not (row.status == "ok" and row.filename == key and self.storage.exists(key))

    def download_files(
        self,
        url_dictionary: dict,
        destination_path: Path | None,
        tracker: Tracker,
        entry_id: str,
    ) -> dict:
        downloaded = skipped = failed = 0
        for file_type, url in url_dictionary.items():
            key = f"alphafold/files/{entry_id}/{url.rsplit('/', 1)[-1]}"

            if not self.should_download(entry_id, file_type, key):
                print(f"Already have {key}, skipping")
                skipped += 1
                continue

            try:
                response = self._get(url, timeout=30)
                if response.status_code == 200:
                    self.storage.put_object(
                        key, response.content, response.headers.get("Content-Type")
                    )
                    self.tracker.add_record(
                        entry_id,
                        file_type,
                        "ok",
                        filename=key,
                        url=url,
                        http_status=200,
                        size_bytes=len(response.content),
                    )
                    downloaded += 1
                else:
                    print(f"  ❌ {file_type}: {response.status_code} {response.reason}")
                    self.tracker.add_record(
                        entry_id,
                        file_type,
                        "not_found" if response.status_code == 404 else "failed",
                        filename=key,
                        url=url,
                        http_status=response.status_code,
                        error_message=response.reason,
                    )
                    failed += 1
            except (requests.RequestException, BotoCoreError, ClientError) as e:
                print(f"  🚫 Error with {file_type} ({url}): {e}")
                self.tracker.add_record(
                    entry_id,
                    file_type,
                    "failed",
                    filename=key,
                    url=url,
                    error_message=str(e),
                )
                failed += 1

        return {"downloaded": downloaded, "skipped": skipped, "failed": failed}
