"""Объектное хранилище файлов книг (S3-совместимое, в стенде — Silo).

Ключ объекта строится из префикса стенда, номера книги, вида файла и
SHA-256 содержимого: одинаковые байты одной книги дают один объект, а по
ключу из строки book_files сервис находит нужный файл.
"""
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from . import config

client = boto3.client(
    "s3",
    endpoint_url=config.S3_URL,
    aws_access_key_id=config.S3_ACCESS_KEY,
    aws_secret_access_key=config.S3_SECRET_KEY,
    region_name="us-east-1",
    config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                  max_pool_connections=20, retries={"max_attempts": 2}),
)
BUCKET = config.S3_BUCKET
CHUNK = 64 * 1024
EXT = {"image/png": ".png", "image/jpeg": ".jpg", "application/pdf": ".pdf"}


def ensure_bucket():
    try:
        client.head_bucket(Bucket=BUCKET)
    except ClientError:
        client.create_bucket(Bucket=BUCKET)


def key_for(book_id: int, kind: str, sha256: str, content_type: str) -> str:
    return f"{config.SCHEMA}/books/{book_id:05d}/{kind}-{sha256[:16]}{EXT.get(content_type, '.bin')}"


def put(key: str, data: bytes, content_type: str, sha256: str):
    client.put_object(Bucket=BUCKET, Key=key, Body=data, ContentType=content_type,
                      Metadata={"sha256": sha256})


def size_of(key: str) -> int:
    return client.head_object(Bucket=BUCKET, Key=key)["ContentLength"]


def stream(key: str):
    """Тело объекта кусками по 64 КБ: файл не собирается в памяти сервиса целиком."""
    body = client.get_object(Bucket=BUCKET, Key=key)["Body"]
    try:
        yield from body.iter_chunks(CHUNK)
    finally:
        body.close()


def usage(prefix: str = "") -> tuple[int, int]:
    n = size = 0
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            n += 1
            size += obj["Size"]
    return n, size
