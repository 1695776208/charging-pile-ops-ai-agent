from __future__ import annotations

import uuid
from pathlib import Path
from typing import Tuple

from app.core.config import get_settings


class ObjectStorageService:
    """Unified file storage supporting local filesystem and MinIO / OSS."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_dir = Path(self.settings.LOCAL_STORAGE_DIR)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    async def save_bytes(self, content: bytes, filename: str, category: str = "general") -> Tuple[str, str]:
        safe_ext = Path(filename).suffix.lower() or ".bin"
        object_key = f"{category}/{uuid.uuid4().hex}{safe_ext}"

        if self.settings.STORAGE_TYPE == "minio":
            try:
                import io
                from minio import Minio

                client = Minio(
                    self.settings.MINIO_ENDPOINT,
                    access_key=self.settings.MINIO_ACCESS_KEY,
                    secret_key=self.settings.MINIO_SECRET_KEY,
                    secure=self.settings.MINIO_SECURE,
                )
                if not client.bucket_exists(self.settings.MINIO_BUCKET):
                    client.make_bucket(self.settings.MINIO_BUCKET)
                client.put_object(
                    self.settings.MINIO_BUCKET,
                    object_key,
                    io.BytesIO(content),
                    len(content),
                )
                return object_key, f"/uploads/{object_key}"
            except Exception:
                # Fall back to local disk cleanly if MinIO is unreachable
                pass

        target = self.base_dir / object_key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return object_key, f"/uploads/{object_key}"

    def resolve_local_path(self, object_key: str) -> Path:
        return self.base_dir / object_key


storage_service = ObjectStorageService()
