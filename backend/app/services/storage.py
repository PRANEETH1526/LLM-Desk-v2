"""Object storage for attachments — S3-compatible, with a local fallback.

Designed against an S3-compatible interface (works with AWS S3 or a local MinIO
via ``S3_ENDPOINT_URL``). The client uploads bytes directly using a pre-signed
PUT URL, so large files never stream through this backend.

For offline dev/tests a ``LocalStorage`` provider stores files on disk and routes
uploads/downloads through the backend's own attachment endpoints (no MinIO
needed). ``supports_presign`` tells the API which flow to advertise.
"""

from __future__ import annotations

import asyncio
import os
from abc import ABC, abstractmethod

from app.config import get_settings


class StorageError(Exception):
    pass


class StorageProvider(ABC):
    supports_presign: bool = False

    def key_for(self, user_id: str, attachment_id: str, filename: str) -> str:
        safe = os.path.basename(filename or "file").replace("\\", "_")
        return f"users/{user_id}/{attachment_id}/{safe}"

    @abstractmethod
    def presigned_put(self, key: str, content_type: str) -> str: ...

    @abstractmethod
    def presigned_get(self, key: str) -> str: ...

    @abstractmethod
    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...

    @abstractmethod
    async def get_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    async def exists(self, key: str) -> bool: ...


class S3Storage(StorageProvider):
    supports_presign = True

    def __init__(self):
        self._settings = get_settings()

    def _client(self):
        import boto3  # lazy: only needed when S3 is configured

        return boto3.client(
            "s3",
            # A blank endpoint must fall back to boto3's default (AWS S3). Passing
            # an empty string is NOT the same as None — botocore would try to use
            # "" as the endpoint and fail — so coerce blank/whitespace to None.
            endpoint_url=(self._settings.s3_endpoint_url or "").strip() or None,
            region_name=self._settings.s3_region,
            aws_access_key_id=self._settings.s3_access_key_id,
            aws_secret_access_key=self._settings.s3_secret_access_key,
        )

    def presigned_put(self, key: str, content_type: str) -> str:
        return self._client().generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self._settings.s3_bucket,
                "Key": key,
                "ContentType": content_type,
            },
            ExpiresIn=self._settings.s3_presign_expiry_seconds,
        )

    def presigned_get(self, key: str) -> str:
        return self._client().generate_presigned_url(
            "get_object",
            Params={"Bucket": self._settings.s3_bucket, "Key": key},
            ExpiresIn=self._settings.s3_presign_expiry_seconds,
        )

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        def _put():
            self._client().put_object(
                Bucket=self._settings.s3_bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )

        await asyncio.to_thread(_put)

    async def get_bytes(self, key: str) -> bytes:
        def _get():
            obj = self._client().get_object(Bucket=self._settings.s3_bucket, Key=key)
            return obj["Body"].read()

        return await asyncio.to_thread(_get)

    async def exists(self, key: str) -> bool:
        def _head():
            try:
                self._client().head_object(Bucket=self._settings.s3_bucket, Key=key)
                return True
            except Exception:
                return False

        return await asyncio.to_thread(_head)


class LocalStorage(StorageProvider):
    supports_presign = False

    def __init__(self):
        self._root = os.path.abspath(get_settings().storage_local_dir)
        os.makedirs(self._root, exist_ok=True)

    def _path(self, key: str) -> str:
        path = os.path.abspath(os.path.join(self._root, key))
        if not path.startswith(self._root + os.sep):
            raise StorageError("Invalid storage key")
        return path

    # Local presign returns backend-relative URLs; the attachments API fills in
    # the concrete upload/download endpoints (keyed by attachment id).
    def presigned_put(self, key: str, content_type: str) -> str:  # pragma: no cover
        return f"/attachments/blob/{key}"

    def presigned_get(self, key: str) -> str:  # pragma: no cover
        return f"/attachments/blob/{key}"

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        await asyncio.to_thread(_write_bytes, path, data)

    async def get_bytes(self, key: str) -> bytes:
        path = self._path(key)
        if not os.path.isfile(path):
            raise StorageError(f"Object not found: {key}")
        return await asyncio.to_thread(_read_bytes, path)

    async def exists(self, key: str) -> bool:
        return os.path.isfile(self._path(key))


def _write_bytes(path: str, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)


def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


_storage: StorageProvider | None = None


def get_storage() -> StorageProvider:
    global _storage
    if _storage is None:
        provider = get_settings().storage_provider.lower()
        _storage = LocalStorage() if provider == "local" else S3Storage()
    return _storage


def reset_storage_cache() -> None:
    global _storage
    _storage = None
