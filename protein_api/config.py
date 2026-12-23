import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

REFS_DIR = BASE_DIR / "uniprot_dicts"
DATA_DIR = BASE_DIR / "data"
OUT_DIR = DATA_DIR / "downloads"
DB_PATH = OUT_DIR / "downloads.db"
OUT_DIR.mkdir(parents=True, exist_ok=True)

class Config:
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{DB_PATH}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    UNIPROT_CALLS = 5
    UNIPROT_PERIOD = 1.0

    ALPHAFOLD_CALLS = 3
    ALPHAFOLD_PERIOD = 1.0


# MinIO: 
MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://localhost:9000")
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY") or os.getenv("MINIO_ROOT_USER")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY") or os.getenv("MINIO_ROOT_PASSWORD")
MINIO_RAW_BUCKET = os.getenv("MINIO_RAW_BUCKET", "raw")
