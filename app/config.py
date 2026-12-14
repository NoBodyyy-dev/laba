import os

PREFIX = os.environ.get("PREFIX", "library")
SCHEMA = os.environ.get("DB_SCHEMA", PREFIX)
DATABASE_URL = os.environ.get(
    "DATABASE_URL", f"postgresql://library:changeme@localhost:5432/{PREFIX}"
)
SECRET_KEY = os.environ.get("SECRET_KEY", "changeme")
PAGE_SIZE_MAX = 100

# объектное хранилище файлов книг (ДЗ 3)
S3_URL = os.environ.get("S3_URL", "http://localhost:9000")
S3_ACCESS_KEY = os.environ.get("S3_ACCESS_KEY", "library")
S3_SECRET_KEY = os.environ.get("S3_SECRET_KEY", "library-secret")
S3_BUCKET = os.environ.get("S3_BUCKET", "library-files")
