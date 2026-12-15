"""xberg document extraction — the SprintFlow bridge to https://docs.xberg.io.

Sprinty reads documents with this module: any attachment (chat message,
DM, task/doc description, stream description or reading-room file) and any
public web URL can be turned into clean Markdown for the agent's context.

Design notes:

- The ``xberg`` package (Rust core, Python bindings) is a soft dependency:
  the module imports lazily and :func:`is_available` lets callers degrade
  gracefully ("document reading is disabled — install xberg") instead of
  breaking every Sprinty run.
- ``output_format`` MUST ride the per-input ``FileExtractionConfig`` (the
  skill/README contract — a top-level config is overridden by the machine
  config and fails silently to plain text).
- Every public entry returns :class:`XbergExtraction` or raises
  :class:`XbergError` with a message that is safe to hand to an LLM.
- URLs pass an SSRF guard first: only http(s), no credentials, and the
  resolved address must be public (xberg itself fetches the URL; this
  pre-check blocks prompt-injected probes at 127.0.0.1/10.x/169.254.x/…).
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import structlog

if TYPE_CHECKING:
    from xberg import ExtractInput

logger = structlog.get_logger()

#: Output rendering for LLM consumption (xberg supports markdown/html/plain/
#: json/djot — markdown is the agent's native reply format).
DEFAULT_OUTPUT_FORMAT = "markdown"

#: Hard byte cap mirroring the 50 MB attachment upload limit.
DEFAULT_MAX_BYTES = 50 * 1024 * 1024

#: Wall-clock cap per extraction (xberg's own timeout_secs).
DEFAULT_TIMEOUT_S = 120

_AVAILABILITY: bool | None = None


class XbergError(RuntimeError):
    """Raised with an LLM-safe message when extraction cannot proceed."""


@dataclass(frozen=True, slots=True)
class XbergExtraction:
    """One successful extraction."""

    content: str
    filename: str
    mime_type: str | None
    output_format: str
    ocr_used: bool
    quality_score: float | None = None
    warning: str | None = None


def output_format() -> str:
    """Configured rendering (``SPRINTY_XBERG_OUTPUT_FORMAT``, default markdown)."""
    return (os.environ.get("SPRINTY_XBERG_OUTPUT_FORMAT") or DEFAULT_OUTPUT_FORMAT).strip().lower()


def timeout_secs() -> int:
    return int(os.environ.get("SPRINTY_XBERG_TIMEOUT_S") or DEFAULT_TIMEOUT_S)


def max_bytes() -> int:
    return int(os.environ.get("SPRINTY_XBERG_MAX_BYTES") or DEFAULT_MAX_BYTES)


def is_available() -> bool:
    """True when the ``xberg`` package is importable (cached)."""
    global _AVAILABILITY  # noqa: PLW0603 — module-level one-shot import probe cache
    if _AVAILABILITY is None:
        try:
            import xberg  # noqa: F401

            _AVAILABILITY = True
        except Exception:  # noqa: BLE001 — any import failure means "off"
            _AVAILABILITY = False
            logger.info("xberg.package_missing — document reading tools will report disabled")
    return _AVAILABILITY


def install_hint() -> str:
    return "Document reading is disabled: the `xberg` package is not installed on the server (pip install xberg)."


def _load_xberg() -> ModuleType:
    if not is_available():
        raise XbergError(install_hint())
    import xberg

    return xberg


@dataclass(frozen=True, slots=True)
class _Source:
    """Normalized extraction input."""

    input_kind: str  # "bytes" | "uri"
    bytes: bytes | None = None
    uri: str | None = None
    filename: str = "document"
    mime_type: str | None = None


def _check_size(data: bytes, label: str) -> None:
    limit = max_bytes()
    if len(data) > limit:
        msg = f"{label} is {len(data) / 1e6:.1f} MB — over the {limit / 1e6:.0f} MB extraction limit."
        raise XbergError(msg)


def assert_public_http_url(url: str) -> str:
    """SSRF guard: http(s) only, no credentials, resolvable to a PUBLIC ip."""
    try:
        parsed = urlparse(url)
    except Exception as exc:
        msg = f"Invalid URL: {exc}"
        raise XbergError(msg) from exc
    if parsed.scheme not in ("http", "https"):
        msg = "Only http(s) URLs can be fetched."
        raise XbergError(msg)
    if not parsed.hostname:
        msg = "URL has no hostname."
        raise XbergError(msg)
    if parsed.username or parsed.password:
        msg = "URLs with embedded credentials are not allowed."
        raise XbergError(msg)
    port = parsed.port
    try:
        infos = socket.getaddrinfo(
            parsed.hostname, port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP
        )
    except OSError as exc:
        msg = f"Cannot resolve host {parsed.hostname!r}: {exc}"
        raise XbergError(msg) from exc
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if not addr.is_global:
            msg = (
                f"Host {parsed.hostname!r} resolves to a non-public address ({addr}) — "
                "internal/network URLs are not fetchable."
            )
            raise XbergError(msg)
    return url


def _build_input(source: _Source) -> ExtractInput:
    from xberg import ExtractInput, FileExtractionConfig

    cfg = FileExtractionConfig(output_format=output_format(), timeout_secs=timeout_secs())
    if source.input_kind == "bytes":
        return ExtractInput(
            kind="bytes",
            bytes=source.bytes,
            filename=source.filename,
            mime_type=source.mime_type,
            config=cfg,
        )
    return ExtractInput(kind="uri", uri=source.uri, config=cfg)


async def _extract(source: _Source) -> XbergExtraction:
    xberg = _load_xberg()
    if source.bytes is not None:
        _check_size(source.bytes, f"'{source.filename}'")
    try:
        result = await asyncio.wait_for(xberg.extract(_build_input(source)), timeout=timeout_secs() + 10)
    except XbergError:
        raise
    except TimeoutError as exc:
        msg = f"Extraction of '{source.filename}' timed out after {timeout_secs()}s."
        raise XbergError(msg) from exc
    except Exception as exc:
        logger.warning("xberg.extract_failed", filename=source.filename, error=str(exc))
        msg = f"xberg could not extract '{source.filename}': {exc}"
        raise XbergError(msg) from exc

    results = getattr(result, "results", None) or []
    if not results:
        msg = f"xberg returned no result for '{source.filename}'."
        raise XbergError(msg)
    first = results[0]
    metadata = getattr(first, "metadata", None)
    content = (getattr(first, "content", "") or "").strip()
    ocr_used = bool(getattr(metadata, "ocr_used", False)) if metadata is not None else False
    quality = getattr(metadata, "quality_score", None) if metadata is not None else None
    fmt = getattr(metadata, "output_format", output_format()) if metadata is not None else output_format()
    mime = getattr(metadata, "mime_type", None) if metadata is not None else source.mime_type

    warning = None
    if not content:
        warning = "xberg extracted no text (empty or unsupported document)."
    elif metadata is not None and getattr(metadata, "is_empty", False):
        warning = "xberg reports the document is empty."

    return XbergExtraction(
        content=content,
        filename=source.filename,
        mime_type=mime or source.mime_type,
        output_format=str(fmt),
        ocr_used=ocr_used,
        quality_score=float(quality) if quality is not None else None,
        warning=warning,
    )


async def extract_bytes(data: bytes, filename: str, mime_type: str | None = None) -> XbergExtraction:
    """Extract an in-memory document (attachment bytes) to Markdown."""
    return await _extract(_Source(input_kind="bytes", bytes=data, filename=filename, mime_type=mime_type))


async def extract_path(path: Path, mime_type: str | None = None) -> XbergExtraction:
    """Extract a file on disk (local storage backend) to Markdown."""
    path = Path(path)
    if not path.is_file():
        msg = f"File not found: {path}"
        raise XbergError(msg)
    return await _extract(_Source(input_kind="bytes", bytes=path.read_bytes(), filename=path.name, mime_type=mime_type))


async def extract_url(url: str) -> XbergExtraction:
    """Fetch and extract a public http(s) URL (SSRF-guarded)."""
    checked = assert_public_http_url(url)
    name = urlparse(checked).hostname or "url"
    return await _extract(_Source(input_kind="uri", uri=checked, filename=name))
