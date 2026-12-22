"""A tiny key/value store over a local folder or an S3 bucket."""

import mimetypes
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


class Store(Protocol):
    def read(self, key: str) -> bytes | None: ...
    def write(self, key: str, data: bytes, cache_control: str | None = None) -> None: ...
    def keys(self, prefix: str) -> list[str]: ...
    def delete(self, key: str) -> None: ...


class LocalStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def read(self, key: str) -> bytes | None:
        path = self.root / key
        return path.read_bytes() if path.is_file() else None

    def write(self, key: str, data: bytes, cache_control: str | None = None) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)

    def keys(self, prefix: str) -> list[str]:
        return sorted(
            p.relative_to(self.root).as_posix()
            for p in (self.root / prefix).rglob("*")
            if p.is_file() and p.suffix != ".tmp"
        )

    def delete(self, key: str) -> None:
        (self.root / key).unlink(missing_ok=True)


class S3Store:
    def __init__(self, bucket: str, client: "S3Client | None" = None) -> None:
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client("s3", config=Config(max_pool_connections=32))
        self.bucket = bucket
        self.client = client

    def read(self, key: str) -> bytes | None:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except self.client.exceptions.NoSuchKey:
            return None

    def write(self, key: str, data: bytes, cache_control: str | None = None) -> None:
        content_type = mimetypes.guess_type(key)[0] or "application/octet-stream"
        if key.endswith(".gz"):
            content_type = "application/gzip"
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            CacheControl=cache_control or "no-cache",
        )

    def keys(self, prefix: str) -> list[str]:
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=prefix
        )
        return [o["Key"] for page in pages for o in page.get("Contents", [])]

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


def open_store(url: str) -> Store:
    if url.startswith("s3://"):
        return S3Store(url.removeprefix("s3://").strip("/"))
    return LocalStore(Path(url))


def download(store: Store, prefix: str, dest: Path) -> int:
    """Copy every object under prefix into dest, keeping keys as paths."""
    local = LocalStore(dest)
    keys = store.keys(prefix)

    def copy(key: str) -> None:
        data = store.read(key)
        if data is not None:
            local.write(key, data)

    with ThreadPoolExecutor(32) as pool:
        list(pool.map(copy, keys))
    return len(keys)
