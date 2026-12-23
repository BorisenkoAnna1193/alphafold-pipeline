import csv  # to read and write CSV files
import io
import os  # to work with the file system
import re  # to use regular expressions for parsing URLs
from pathlib import Path
from urllib.parse import urlparse

import requests  # to make HTTP requests to the API
from requests.adapters import HTTPAdapter, Retry

from .rate_limiter import RateLimiter
from .tracker import Tracker

# split into 2 classes - for uniport and for alphafold,
# хорошо бы переписать сразу в minio

AFDB_API = "https://alphafold.ebi.ac.uk/api/prediction/{acc}"
UNIPROT_API = "https://rest.uniprot.org"


UNIPROT_SEARCH = "https://rest.uniprot.org/uniprotkb/search"
AFDB_API_BASE_URL = "https://alphafold.ebi.ac.uk/api/prediction/"

UNIPROT_COLUMNS = "accession,protein_name,gene_primary,organism_name,keyword,length"
LIMIT = 50

FILE_TYPES = {
    "cif": ("cifUrl", "cif структура (кристаллографический формат)"),
    "pdb": ("pdbUrl", "PDB структура (текстовый формат)"),
    "pae_image": ("paeImageUrl", "PAE image (предсказанная ошибка выравнивания)"),
    "alphamissense_tsv": (
        "amAnnotationsUrl",
        "AlphaMissense annotations (только для человека)",
    ),
}

RE_NEXT_LINK = re.compile(r'<(.+)>; rel="next"')


class ProtDownloader:
    def __init__(
        self, tracker: Tracker, limiters: dict[str, RateLimiter] | None = None
    ):
        self.session = requests.Session()
        self.tracker = tracker
        self.limiters = limiters or {}
        retries = Retry(
            total=5,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "OPTIONS"],
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retries))

    def _get(self, url: str, **kwargs) -> requests.Response:
        """Единая точка для всех GET-запросов: ждёт слот лимитера и использует сессию с Retry."""
        parsed_url = urlparse(url)
        limiter = self.limiters.get(parsed_url.netloc)
        if limiter:
            limiter.wait_for_slot()
            print(f"Waiting for rate limiter slot before requesting {url}")
        return self.session.get(url, **kwargs)

    def get_next_link(self, headers) -> str | None:
        if "Link" in headers:
            match = RE_NEXT_LINK.match(headers["Link"])
            if match:
                return match.group(1)
        return None

    def get_batch(self, batch_url):
        while batch_url:
            response = self._get(batch_url, timeout=30)
            response.raise_for_status()
            total = response.headers["x-total-results"]
            yield response, total
            batch_url = self.get_next_link(response.headers)

    def search_url(self, query: str, size: int) -> str:
        return (
            requests.Request(
                "GET",
                UNIPROT_SEARCH,
                params={
                    "fields": UNIPROT_COLUMNS,
                    "format": "tsv",
                    "query": query,
                    "size": size,
                },
            )
            .prepare()
            .url
        )

    def search_uniprot(self, query: str, limit: int) -> tuple[list[dict], int]:
        url = self.search_url(query, size=500)
        proteins: list[dict] = []
        header = None
        total = 0
        for batch, total in self.get_batch(url):
            lines = batch.text.splitlines()
            if header is None:
                header = lines[0].split("\t")
            for line in lines[1:]:
                proteins.append(dict(zip(header, line.split("\t"))))
                if len(proteins) >= limit:
                    break
            print(f"{len(proteins)} / {total}")
            if len(proteins) >= limit:
                break
        return proteins, int(total)

    # --------------------------------------------------------------------------- #
    #  1. Get response from API endpoint
    #  This section defines a function to retrieve protein structure prediction data from the AlphaFold Database
    #   using its public API.
    # --------------------------------------------------------------------------- #
    def get_afdb_response(self, uniprot_id: str):
        """Fetches prediction data from the AlphaFold Database API for a given UniProt ID.

        Args:
        uniprot_id (str): The UniProt accession ID for the protein of interest. Example: "P12345"

        Returns:
        dict or str: A dictionary containing the API response (usually a list of prediction entries) if the request is successful (HTTP status code 200).
        Returns an error message string if the request fails."""
        uniprot_id = (
            uniprot_id.upper()
        )  # this will ensure that the UniProt ID is uppercase
        request_url = (
            AFDB_API_BASE_URL + uniprot_id
        )  # construct the full URL by appending the base URL and the UniProt ID
        print(f"➡️ Sending request to: {request_url}")  # to see the URL

        response = self._get(request_url, timeout=10)  # query the URL
        if response.status_code == 200:  # if the request was successful (200 means OK)
            print(f"✅ Success! Received data for {uniprot_id}")
            self.save_api_response(uniprot_id, response)
            return response.json()

        else:
            error_message = f"❌ API request failed for {uniprot_id} with status: {response.status_code} - {response.reason}"
            print(error_message)
            if response.status_code == 404 or response.status_code == 400:
                print(
                    f"ℹ️  Hint: A status code of 404/400 often means the UniProt ID '{uniprot_id}' is not available in the AlphaFold Database or the ID is incorrect."
                )
            return None

    # --------------------------------------------------------------------------- #
    #  2. Programmatic file download
    #  A significant advantage of utilizing API endpoints is the ability to automate data retrieval,
    #  thereby eliminating the need for manual downloads.
    #  The following code cells will demonstrate how to programmatically download structure files and associated data
    #  (such as pLDDT values, Predicted Aligned Error (PAE) images, and AlphaMissense annotations, where available) directly
    #  to a specified folder within your Google Drive.
    # --------------------------------------------------------------------------- #
    def collect_urls(self, entry: dict, file_type: str) -> dict:
        """Из одной записи API собрать словарь «тип файла → ссылка».
        file_type = "all" — все доступные, иначе только один тип."""
        urls_to_download = {}
        for ftype, (
            field,
            _,
        ) in FILE_TYPES.items():  # check it was successful and that we have a list
            if ftype != "all" and ftype != file_type:
                continue
            if entry.get(field):  # #check it was successful and that we have a list
                urls_to_download[ftype] = entry[field]
                print(f"🔗 {ftype}: {entry[field]}")
            elif ftype == "alphamissense_tsv":
                print(
                    "⚠️ No AlphaMissense annotations available for this entry. Is it human?"
                )
        if not urls_to_download:
            print("No downloable URLs found in the API response.")
        return urls_to_download

    def download_files(
        self,
        url_dictionary: dict,
        destination_path: Path,
        tracker: Tracker,
        entry_id: str,
    ) -> dict:
        destination_path.mkdir(parents=True, exist_ok=True)
        if not destination_path.exists():  # if the folder doesn't exist
            os.makedirs(destination_path)

        downloaded = 0
        skipped = 0
        failed = 0
        for file_type, url in url_dictionary.items():
            if not url:  #  Skip if a URL is empty or None
                print(f"🚫 Skipping {file_type} as URL is missing.")
                continue
            original_filename = url.split("/")[-1]
            file_extension = (
                "." + original_filename.split(".")[-1]
                if "." in original_filename
                else ""
            )

            if file_type == "cif":
                filename = f"{entry_id}_model{file_extension or '.cif'}"
            elif file_type == "pdb":
                filename = f"{entry_id}_model{file_extension or '.pdb'}"
            elif file_type == "pae_image":
                filename = f"{entry_id}_pae{file_extension or '.png'}"
            elif file_type == "alphamissense_tsv":  # Assuming you used this key earlier
                filename = f"{entry_id}_alphamissense{file_extension or '.tsv'}"  # Or .csv if it's a csv
            else:
                filename = f"{entry_id}_{file_type}{file_extension}"

            full_file_path = destination_path / filename
            if not self.tracker.should_download(entry_id, file_type, full_file_path):
                print(f"Already have {filename}, skipping")
                skipped += 1
                continue
            try:
                file_response = self._get(url, stream=True, timeout=30)
                if file_response.status_code == 200:
                    tmp_path = full_file_path.with_name(full_file_path.name + ".part")
                    with open(tmp_path, "wb") as f:
                        for chunk in file_response.iter_content(
                            chunk_size=8192
                        ):  # Download in 8KB chunks
                            f.write(chunk)
                    tmp_path.rename(
                        full_file_path
                    )  # Rename to final filename after download
                    #   print(f"  ✅ Successfully downloaded: {filename}")
                    size = full_file_path.stat().st_size
                    self.tracker.add_record(
                        entry_id,
                        file_type,
                        "ok",
                        filename=filename,
                        url=url,
                        http_status=200,
                        size_bytes=size,
                    )
                    downloaded += 1
                elif file_response.status_code == 404:
                    print(f"Not found on server: {file_type}")
                    self.tracker.add_record(
                        entry_id,
                        file_type,
                        "not_found",
                        filename=filename,
                        url=url,
                        http_status=404,
                        error_message=file_response.reason,
                    )
                    failed += 1
                else:
                    print(
                        f"  ❌ Failed to download {file_type}. Status: {file_response.status_code} - {file_response.reason}"
                    )
                    self.tracker.add_record(
                        entry_id,
                        file_type,
                        "failed",
                        filename=filename,
                        url=url,
                        http_status=file_response.status_code,
                        error_message=file_response.reason,
                    )
                    failed += 1

            except requests.exceptions.RequestException as e:
                print(f"  🚫 Error downloading {file_type} from {url}: {e}")
                self.tracker.add_record(
                    entry_id,
                    file_type,
                    "failed",
                    filename=filename,
                    url=url,
                    error_message=str(e),
                )
                failed += 1
            except Exception as e:
                print(f"  🛑 An unexpected error occurred with {file_type}: {e}")
                print("-" * 20)  # Separator for each file download attempt
                self.tracker.add_record(
                    entry_id,
                    file_type,
                    "failed",
                    filename=filename,
                    url=url,
                    error_message=str(e),
                )
                failed += 1

        print("=" * 30 + f"\n🏁 All attempted downloads for {entry_id} complete.")
        return {"downloaded": downloaded, "skipped": skipped, "failed": failed}

    def save_api_response(self, uniprot_id: str, response: requests.Response) -> None:
        """Сохранить сырой ответ AlphaFold API. Локально не сохраняем, переопределяется в MinioDownloader."""

    @staticmethod
    def metadata_to_tsv(rows: list[dict]) -> str:
        buffer = io.StringIO()
        writer = csv.DictWriter(
            buffer, fieldnames=list(rows[0]) if rows else ["Entry"], delimiter="\t"
        )
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue()

    def save_metadata(self, rows: list[dict], out: Path) -> None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "metadata.tsv").write_text(self.metadata_to_tsv(rows), encoding="utf-8")

    def download(self, query: str, wanted: str, out: Path) -> dict:
        proteins, total = self.search_uniprot(query, LIMIT)
        stats = {
            "total": total,
            "processed": len(proteins),
            "ok": 0,
            "no model": 0,
            "models": 0,
            "files": 0,
            "skipped": 0,
            "failed": 0,
        }
        rows = []
        for protein in proteins:
            acc = protein["Entry"]
            api_response = self.get_afdb_response(acc)
            if not (isinstance(api_response, list) and api_response):
                stats["no model"] += 1
                rows.append({**protein, "model": "", "status": "no model", "plddt": ""})
                continue
            stats["ok"] += 1
            for entry in api_response:
                urls_to_download = self.collect_urls(entry, wanted)
                res = self.download_files(
                    urls_to_download, out, self.tracker, entry["entryId"]
                )
                stats["files"] += res["downloaded"]
                stats["skipped"] += res["skipped"]
                stats["failed"] += res["failed"]
                stats["models"] += 1
                rows.append(
                    {
                        **protein,
                        "model": entry["entryId"],
                        "status": "ok",
                        "plddt": entry.get("globalMetricValue", ""),
                    }
                )

        self.save_metadata(rows, out)
        return stats


# def get_afdb_response(uniprot_id):
#     """
#     Fetches prediction data from the AlphaFold Database API for a given UniProt ID.

#     Args:
#       uniprot_id (str): The UniProt accession ID for the protein of interest. Example: "P12345"

#     Returns:
#       dict or str: A dictionary containing the API response (usually a list of prediction entries) if the request is successful (HTTP status code 200).
#       Returns an error message string if the request fails.
#     """

#     AFDB_API_BASE_URL = "https://alphafold.ebi.ac.uk/api/prediction/"
#     uniprot_id = uniprot_id.upper()  # this will ensure that the UniProt ID is uppercase

#     request_url = (
#         AFDB_API_BASE_URL + uniprot_id
#     )  # construct the full URL by appending the base URL and the UniProt ID
#     print(f"➡️ Sending request to: {request_url}")  # to see the URL

#     response = requests.get(request_url, timeout=10)  # query the URL
#     if response.status_code == 200:  # if the request was successful (200 means OK)
#         result = response.json()
#         print(f"✅ Success! Received data for {uniprot_id}")
#         return result

#     else:
#         error_message = f"❌ API request failed for {uniprot_id} with status: {response.status_code} - {response.reason}"
#         print(error_message)
#         if response.status_code == 404 or response.status_code == 400:
#             print(
#                 f"ℹ️  Hint: A status code of 404/400 often means the UniProt ID '{uniprot_id}' is not available in the AlphaFold Database or the ID is incorrect."
#             )


# def download_files(url_dictionary):
#     destination_path = "/content/drive/MyDrive/AFDB_API_course_downloads"

#     if not os.path.exists(destination_path):  # if the folder doesn't exist
#         os.makedirs(destination_path)
#         print(f"✅ Directory created: {destination_path}")
#     else:
#         print(f"ℹ️ Directory already exists: {destination_path}")

#     for file_type, url in url_dictionary.items():
#         if not url:  # Skip if a URL is empty or None
#             print(f"🚫 Skipping {file_type} as URL is missing.")
#             continue
#         try:
#             original_filename = url.split("/")[-1]
#             file_extension = ""
#             match = re.search(r"AF-([A-Z0-9]+)-F\d+", url)
#             if match:
#                 uniprot_id = match.group(1)

#             if "." in original_filename:
#                 file_extension = "." + original_filename.split(".")[-1]

#             if file_type == "cif":
#                 filename = f"{uniprot_id}_model{file_extension or '.cif'}"
#             elif file_type == "pdb":
#                 filename = f"{uniprot_id}_model{file_extension or '.pdb'}"
#             elif file_type == "pae_image":
#                 filename = f"{uniprot_id}_pae{file_extension or '.png'}"
#             elif file_type == "alphamissense_tsv":  # Assuming you used this key earlier
#                 filename = f"{uniprot_id}_alphamissense{file_extension or '.tsv'}"  # Or .csv if it's a csv
#             else:
#                 # Fallback for other types: use the file_type and original extension
#                 filename = f"{uniprot_id}_{file_type}{file_extension}"

#             full_file_path = os.path.join(destination_path, filename)

#             file_response = requests.get(url, stream=True, timeout=30)

#             if file_response.status_code == 200:
#                 with open(full_file_path, "wb") as f:
#                     for chunk in file_response.iter_content(
#                         chunk_size=8192
#                     ):  # Download in 8KB chunks
#                         f.write(chunk)
#                 print(f"  ✅ Successfully downloaded: {filename}")
#             else:
#                 print(
#                     f"  ❌ Failed to download {file_type}. Status: {file_response.status_code} - {file_response.reason}"
#                 )

#         except requests.exceptions.RequestException as e:
#             print(f"  🚫 Error downloading {file_type} from {url}: {e}")
#         except Exception as e:
#             print(f"  🛑 An unexpected error occurred with {file_type}: {e}")
#         print("-" * 20)  # Separator for each file download attempt

#     print("=" * 30 + f"\n🏁 All attempted downloads for {uniprot_id} complete.")
