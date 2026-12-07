"""ProjectDocumentVersion's storage backend (#457): local disk by default, S3-compatible object storage
when configured -- toggled by settings.PROJECT_DOCUMENT_STORAGE_BACKEND, with its own bucket and credentials.
Used only by ProjectDocumentVersion.file.

Same per-call backend resolution as etl_script_storage.EtlScriptStorage (Django resolves a FileField's
``storage=`` once at class definition, so the setting is re-checked on every operation instead).
"""
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class ProjectDocumentStorage(Storage):
    def _backend(self) -> Storage:
        from django.conf import settings

        if settings.PROJECT_DOCUMENT_STORAGE_BACKEND != "s3":
            return FileSystemStorage()

        from storages.backends.s3 import S3Storage

        kwargs: dict = {
            "bucket_name": settings.PROJECT_DOCUMENT_S3_BUCKET,
            "signature_version": "s3v4",
        }
        if settings.PROJECT_DOCUMENT_S3_REGION_NAME:
            kwargs["region_name"] = settings.PROJECT_DOCUMENT_S3_REGION_NAME
        if settings.PROJECT_DOCUMENT_S3_ACCESS_KEY_ID:
            kwargs["access_key"] = settings.PROJECT_DOCUMENT_S3_ACCESS_KEY_ID
        if settings.PROJECT_DOCUMENT_S3_SECRET_ACCESS_KEY:
            kwargs["secret_key"] = settings.PROJECT_DOCUMENT_S3_SECRET_ACCESS_KEY
        if settings.PROJECT_DOCUMENT_S3_ENDPOINT_URL:
            kwargs["endpoint_url"] = settings.PROJECT_DOCUMENT_S3_ENDPOINT_URL
            kwargs["addressing_style"] = "path"
        return S3Storage(**kwargs)

    def _open(self, name, mode="rb"):
        return self._backend()._open(name, mode)

    def _save(self, name, content):
        return self._backend()._save(name, content)

    def delete(self, name):
        return self._backend().delete(name)

    def exists(self, name):
        return self._backend().exists(name)

    def size(self, name):
        return self._backend().size(name)

    def url(self, name):
        return self._backend().url(name)

    def path(self, name):
        return self._backend().path(name)

    def get_available_name(self, name, max_length=None):
        # Stored names already end in a uuid; never let the backend rename (or overwrite) one.
        return name
