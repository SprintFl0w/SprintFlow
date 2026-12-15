"""audio.cpp STT adapter — recorded-meeting + non-live transcription.

`audio.cpp <https://github.com/0xShug0/audio.cpp>`_ is a pure-C++ ggml
inference framework with an OpenAI-style server. This module adapts its
``POST /v1/audio/transcriptions`` contract (multipart ``model``/``file``/
``language``, **16 kHz mono WAV only** — it does not transcode) into the
voice pipeline.

Two model ids are expected in the server config (deploy/audiocpp/):

- ``whisper-large-v3`` — general purpose (openai/whisper-large-v3 converted
  through the crisperwhisper family — same encoder-decoder architecture),
- ``burmese`` — BuzzASR/burmese (a Whisper large-v3 fine-tune, language
  ``my``, MIT).

Language → model mapping lives HERE so the recording job and the
sf-transcriber worker (which reads ``stt_model`` from the state endpoint)
agree by construction. Note the crisperwhisper family has NO auto-detect:
an empty language means English, not "detect".
"""

from __future__ import annotations

import io
import logging
from typing import Any

logger = logging.getLogger(__name__)

#: audio.cpp model id serving the general-purpose Whisper checkpoint.
WHISPER_MODEL_ID = "whisper-large-v3"
#: audio.cpp model id serving the BuzzASR/burmese Whisper fine-tune.
BURMESE_MODEL_ID = "burmese"
#: Whisper code for Burmese — the language the burmese model was trained on.
BURMESE_CODE = "my"

#: Request timeout for a transcription call. A 1h meeting WAV on a CPU
#: server can take minutes; the SAQ job has no request to answer.
TRANSCRIBE_TIMEOUT_S = 3600.0


def audiocpp_base_url() -> str:
    """Configured audio.cpp base URL ('' = not configured)."""
    from app.lib.settings import get_settings

    return (get_settings().app.AUDIOCPP_STT_URL or "").rstrip("/")


def audiocpp_configured() -> bool:
    return bool(audiocpp_base_url())


def model_for_language(language: str) -> str:
    """audio.cpp model id for a Whisper language code.

    Burmese goes to the BuzzASR/burmese fine-tune (it is a large-v3
    fine-tune tuned on FLEURS `my` and markedly better at it than the
    general checkpoint); everything else — including unknown codes —
    stays on whisper-large-v3.
    """
    return BURMESE_MODEL_ID if (language or "").strip().lower() == BURMESE_CODE else WHISPER_MODEL_ID


def _api_key() -> str:
    from app.lib.settings import get_settings

    return get_settings().app.AUDIOCPP_STT_KEY or ""


def parse_transcription(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize an audio.cpp transcription response.

    The plain route answers ``{"text": ..., "timing": {...}}``; the
    ``/details`` route may add ``segments``/``speaker_turns`` with SAMPLE
    offsets. Returns ``{"text": str, "segments": [{"text", "start", "end"}]}``
    — segments present only when the server produced them, seconds derived
    from the reported ``sample_rate`` (16000 default).
    """
    text = str(data.get("text") or "").strip()
    sample_rate = int(data.get("sample_rate") or 16000) or 16000
    segments: list[dict[str, Any]] = []
    for seg in data.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        seg_text = str(seg.get("text") or "").strip()
        if not seg_text:
            continue
        # /details reports SAMPLE offsets (divide by sample_rate); tolerate
        # the seconds form ("start"/"end") pass-through as-is.
        if "start_sample" in seg or "end_sample" in seg:
            start = (seg.get("start_sample") or 0) / sample_rate
            end = (seg.get("end_sample") or 0) / sample_rate
        else:
            start = seg.get("start") or 0
            end = seg.get("end") or 0
        segments.append({"text": seg_text, "start": start, "end": end})
    return {"text": text, "segments": segments}


async def transcribe_wav(
    wav: bytes,
    *,
    language: str = "",
    filename: str = "meeting.wav",
) -> dict[str, Any]:
    """Transcribe 16 kHz mono WAV bytes through audio.cpp.

    Sends multipart ``model`` + ``file`` (+ ``language`` when given — the
    crisperwhisper family is explicit-language). Returns
    :func:`parse_transcription` output. Raises RuntimeError with the
    server's status/body on any failure so the caller can surface it.
    """
    import httpx

    base = audiocpp_base_url()
    if not base:
        msg = "AUDIOCPP_STT_URL is not configured"
        raise RuntimeError(msg)
    model = model_for_language(language)
    data: dict[str, str] = {"model": model}
    if language:
        data["language"] = language.strip().lower()
    headers = {}
    key = _api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        async with httpx.AsyncClient(timeout=TRANSCRIBE_TIMEOUT_S) as client:
            resp = await client.post(
                f"{base}/v1/audio/transcriptions",
                data=data,
                files={"file": (filename, io.BytesIO(wav), "audio/wav")},
                headers=headers,
            )
    except httpx.HTTPError as exc:
        msg = f"audio.cpp unreachable at {base}: {exc}"
        raise RuntimeError(msg) from exc
    if resp.status_code != 200:
        msg = f"audio.cpp transcription failed ({resp.status_code}): {resp.text[:300]}"
        raise RuntimeError(msg)
    try:
        payload = resp.json()
    except ValueError as exc:
        msg = f"audio.cpp returned non-JSON: {resp.text[:300]}"
        raise RuntimeError(msg) from exc
    return parse_transcription(payload if isinstance(payload, dict) else {})
