"""Attachment storage backends (F4).

Keys look like ``2026/09/<uuid>/<filename>``. Backends:

- ``local``  (default) — filesystem under ``ATTACHMENT_STORAGE_DIR``
- ``memory`` — obstore MemoryStore (tests / single-process dev only)
- ``s3``     — any S3-compatible object store (MinIO, R2, AWS) via obstore

Selected by ``ATTACHMENT_STORAGE_BACKEND``. ``save_bytes`` / ``read_file`` /
``delete_file`` dispatch on the backend; the files domain needs no changes.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import re
import shutil
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")

_S3_STORE: Any | None = None
_MEMORY_STORE: Any | None = None


def storage_backend() -> str:
    """Configured attachment backend: ``local`` | ``memory`` | ``s3``."""
    return (os.environ.get("ATTACHMENT_STORAGE_BACKEND") or "local").strip().lower()


def storage_root() -> Path:
    root = os.environ.get("ATTACHMENT_STORAGE_DIR")
    base = Path(root) if root else Path(__file__).resolve().parents[4] / "storage" / "attachments"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _object_store() -> Any:
    """The obstore store for non-local backends (lazy singleton)."""
    global _S3_STORE, _MEMORY_STORE  # noqa: PLW0603 — module-level lazy singleton cache
    backend = storage_backend()
    if backend == "memory":
        if _MEMORY_STORE is None:
            from obstore.store import MemoryStore

            _MEMORY_STORE = MemoryStore()
        return _MEMORY_STORE
    if backend == "s3":
        if _S3_STORE is None:
            from obstore.store import S3Store

            bucket = os.environ.get("ATTACHMENT_S3_BUCKET", "")
            if not bucket:
                msg = "ATTACHMENT_S3_BUCKET is required for the s3 attachment backend"
                raise RuntimeError(msg)
            endpoint = os.environ.get("ATTACHMENT_S3_ENDPOINT") or None
            kwargs: dict[str, Any] = {}
            # object_store refuses plain HTTP endpoints unless explicitly
            # allowed — self-hosted stores (pgsty/silo, MinIO, rustfs) on
            # http://127.0.0.1 would fail every request with a BadScheme
            # builder error otherwise.
            if endpoint and endpoint.startswith("http://"):
                kwargs["allow_http"] = True
            _S3_STORE = S3Store(
                bucket=bucket,
                endpoint=endpoint,
                aws_access_key_id=os.environ.get("ATTACHMENT_S3_ACCESS_KEY_ID") or None,
                aws_secret_access_key=os.environ.get("ATTACHMENT_S3_SECRET_ACCESS_KEY") or None,
                region=os.environ.get("ATTACHMENT_S3_REGION") or None,
                **kwargs,
            )
        return _S3_STORE
    msg = f"no object store for backend {backend!r}"
    raise RuntimeError(msg)


def sanitize_filename(name: str) -> str:
    """Keep filenames safe across filesystems."""
    name = unicodedata.normalize("NFKC", name or "file")
    name = name.replace(" ", "_")
    cleaned = _UNSAFE.sub("_", name).strip("._") or "file"
    return cleaned[:200]


#: Content a browser would EXECUTE if it were served inline from our own
#: origin. Attachment bytes are user-uploaded and therefore untrusted, so these
#: are never rendered in place (Part 4): the raw endpoint neutralizes the type
#: and forces a download instead of letting a task description's ``report.html``
#: run scripts in the app.
ACTIVE_CONTENT_MIMES = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "text/javascript",
        "application/javascript",
        "application/x-javascript",
        "application/ecmascript",
    }
)


def is_active_content(mime_type: str) -> bool:
    """Whether ``mime_type`` would be executed (not just displayed) inline."""
    return (mime_type or "").split(";", 1)[0].strip().lower() in ACTIVE_CONTENT_MIMES


def inline_mime_for(mime_type: str) -> str:
    """The content type a raw attachment response may advertise.

    Executable types lose their declared type and go out as opaque bytes, so
    nothing the client claimed to be HTML can ever be rendered by the viewer.
    """
    if is_active_content(mime_type):
        return "application/octet-stream"
    return mime_type or "application/octet-stream"


def content_disposition_for(mime_type: str, download: bool = False) -> Literal["attachment", "inline"]:
    """``inline`` or ``attachment`` for a raw attachment response.

    ``download`` is the explicit user choice (``?download=1``); executable
    content is always an attachment whatever the caller asked for.
    """
    if download or is_active_content(mime_type):
        return "attachment"
    return "inline"


def preview_kind_for(mime_type: str, filename: str = "") -> str:
    """Map a mime type to a preview renderer kind."""
    mime = (mime_type or "").lower()
    if mime.startswith("image/"):
        return "image"
    if mime == "application/pdf":
        return "pdf"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if mime.startswith("text/") or mime in {
        "application/json",
        "application/xml",
        "application/javascript",
    }:
        return "text"
    lower = filename.lower()
    if lower.endswith((".md", ".py", ".ts", ".js", ".svelte", ".csv", ".log", ".yml", ".yaml", ".toml")):
        return "text"
    return "other"


def _new_key(filename: str) -> str:
    """Fresh date-partitioned storage key (cache-safe URLs, immutable content)."""
    return f"{datetime.now(UTC):%Y/%m}/{uuid4()}/{sanitize_filename(filename)}"


def _save_local(key: str, data: bytes) -> tuple[str, int]:
    path = storage_root() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return key, len(data)


def save_bytes(data: bytes, filename: str) -> tuple[str, int]:
    """Persist bytes via the configured backend; returns (storage_key, size).

    SYNC — tests, scripts and sync callers only. Request paths use
    :func:`save_bytes_async`: a 150 MB write (or S3 PUT) on the event loop
    stalls every request and socket on the worker for its duration.
    """
    key = _new_key(filename)
    backend = storage_backend()
    if backend in ("memory", "s3"):
        import obstore

        obstore.put(_object_store(), key, bytes(data))
        return key, len(data)
    return _save_local(key, data)


async def save_bytes_async(data: bytes, filename: str) -> tuple[str, int]:
    """Non-blocking :func:`save_bytes` for request paths.

    Object backends ride obstore's native async API (tokio under the hood —
    no thread, no GIL hold); the local filesystem has no async disk API in
    the stdlib, so its write runs in a worker thread. Either way the event
    loop never blocks: a loop stalled by an upload starves EVERY request and
    socket on the worker — unanswered omni pings force client reconnects
    (10s pong timeout) and publishes landing in that window are silently
    dropped, so the receiving side never sees the message (and its
    attachments) until a manual refresh.
    """
    key = _new_key(filename)
    if storage_backend() in ("memory", "s3"):
        import obstore

        await obstore.put_async(_object_store(), key, bytes(data))
        return key, len(data)
    return await asyncio.to_thread(_save_local, key, data)


async def delete_file_async(storage_key: str) -> None:
    """Non-blocking :func:`delete_file` — same loop-starvation rationale."""
    if storage_backend() in ("memory", "s3"):
        import obstore

        try:
            await obstore.delete_async(
                _object_store(), str(storage_key).replace("..", "").lstrip("/")
            )
        except Exception:  # noqa: BLE001 — best-effort; NotFound is fine
            return
        return
    await asyncio.to_thread(delete_file, str(storage_key))


async def read_file_async(storage_key: str) -> tuple[Path | bytes, str]:
    """Non-blocking :func:`read_file` — object backends pull full bytes."""
    if storage_backend() == "local":
        return await asyncio.to_thread(read_file, str(storage_key))
    import obstore

    safe_key = str(storage_key).replace("..", "").lstrip("/")
    result = await obstore.get_async(_object_store(), safe_key)
    payload = result.bytes()
    if inspect.isawaitable(payload):
        payload = await payload
    filename = safe_key.rsplit("/", 1)[-1]
    return bytes(payload), filename


def open_file(storage_key: str) -> tuple[Path, str]:
    """Resolve a storage key to (path, filename) — local backend only."""
    safe_key = str(storage_key).replace("..", "").lstrip("/")
    path = storage_root() / safe_key
    if not path.is_file():
        raise FileNotFoundError(storage_key)
    return path, path.name


def read_file(storage_key: str) -> tuple[Path | bytes, str]:
    """Resolve a storage key to (payload, filename).

    ``local`` returns a filesystem Path (streamed by the caller); object
    backends return the full bytes (≤ 150 MB cap enforced at upload).
    """
    if storage_backend() == "local":
        return open_file(storage_key)
    import obstore

    safe_key = str(storage_key).replace("..", "").lstrip("/")
    result = obstore.get(_object_store(), safe_key)
    filename = safe_key.rsplit("/", 1)[-1]
    return bytes(result.bytes()), filename


def delete_file(storage_key: str) -> None:
    """Best-effort delete of a stored file."""
    if storage_backend() in ("memory", "s3"):
        import obstore

        try:
            obstore.delete(_object_store(), str(storage_key).replace("..", "").lstrip("/"))
        except Exception:  # noqa: BLE001 — best-effort; NotFound is fine
            return
        return
    try:
        path, _ = open_file(storage_key)
    except FileNotFoundError:
        return
    shutil.rmtree(path.parent, ignore_errors=True)  # the uuid dir holds thumb too


def new_uuid() -> UUID:
    return uuid4()
