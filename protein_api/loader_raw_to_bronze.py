import io
import json

from datetime import UTC, datetime
from .s3_service import S3BucketService
import pyarrow.parquet as pq
import pyarrow as pa

FILE_TYPES_ = {"pdb": "pdb", 
              "cif": "cif", 
              "pae_image": "pae_image", 
              "json": "json", 
              "xml": "xml", 
              "tsv": "tsv", 
              "csv": "csv"}    

class LoaderRawToBronze:
    def __init__(self, raw: S3BucketService, bronze: S3BucketService):
        self.raw = raw
        self.bronze = bronze

    def load_to_bronze(self) -> dict:
        loaded_at = datetime.now(UTC)
        stats = {
            "proteins": self.load_proteins(loaded_at),
            "metadata": self.load_metadata(loaded_at),
        }
        print(f"Bronze load finished: {stats}")
        return stats

    def load_proteins(self, loaded_at: datetime): 
        written_num = 0
        for key in self.raw.list_objects("alphafold/api/"):
            if not key.endswith(".json"):
                continue  # skip no json files for now
            name = key.removeprefix("alphafold/api/").removesuffix(".json") 
            target = f"alphafold/proteins/{name}.parquet"
            if self.bronze.exists(target):
                print(f"Skip if {target} already exists")
                continue
            entries = json.loads(self.read_raw(key))
            if not entries:
                print(f"No entries found in {key}")
                continue
            parquet_file = pa.Table.from_pylist(entries)
            n = parquet_file.num_rows 
            parquet_file = parquet_file.append_column("source_key", pa.array([key] * n))
            parquet_file = parquet_file.append_column("loaded_at", pa.array([loaded_at] * n))

            self.write_parquet(target, parquet_file) 
          #  self.bronze.put_object(target, content, "application/json")
            written_num += 1
        return written_num  

    def load_metadata(self, loaded_at: datetime):
        lst = []
        for key in self.raw.list_objects("alphafold/files/"):
            _, _, entry_id, filename = key.split("/",3)  # alphafold/files/Q9UG01/Q9UG01_model.cif
            extension = filename.split(".")[-1]
            lst.append({
                "entry_id": entry_id,
                "filename": filename,
                "file_type": FILE_TYPES_.get(extension, "new_file_type"),
                "key": key,
                "loaded_at": datetime.now(UTC)
            })
        self.write_parquet("metadata.parquet", pa.Table.from_pylist(lst))
        return len(lst)

    def read_raw(self, key: str) -> bytes:
        response = self.raw.client.get_object(Bucket=self.raw.bucket_name, Key=key)
        content =response["Body"].read()
        return content      

    def write_parquet(self, key: str, table: pa.Table) -> None:
        buffer = io.BytesIO()
        pq.write_table(table, buffer)
        buffer.seek(0)
        self.bronze.put_object(key, buffer.read(), "application/octet-stream")

    def get_bronze_proteins(self) -> list[str]:
        return self.bronze.list_objects("alphafold/proteins/")      

    def get_bronze_metadata(self) -> list[str]:
        return self.bronze.list_objects("metadata.parquet")    

    