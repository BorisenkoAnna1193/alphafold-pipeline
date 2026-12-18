from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

REFS_DIR = BASE_DIR / "uniprot_dicts"
DATA_DIR = BASE_DIR / "data"
OUT_DIR = DATA_DIR / "downloads"
DB_PATH = OUT_DIR / "downloads.db"


class Config:
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{DB_PATH}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    UNIPROT_CALLS = 5
    UNIPROT_PERIOD = 1.0

    ALPHAFOLD_CALLS = 3
    ALPHAFOLD_PERIOD = 1.0
