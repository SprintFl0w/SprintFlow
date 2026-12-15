# Parakeet STT — optional transcription backend (deploy/voice/)

The voice worker (`deploy/voice/`) transcribes call recordings through an
OpenAI Whisper-compatible API backed by NVIDIA Parakeet TDT 0.6B (ONNX).

## Bring your own ASR server

Any Whisper-compatible endpoint works:

| Piece | Where |
|---|---|
| `parakeet` release binary | `/usr/local/bin/parakeet` (`-port 5092 -workers 2`) |
| int8 models (652MB encoder, VAD, vocab) | `/opt/parakeet/models` |
| API key | `/opt/parakeet/parakeet.env` (chmod 600), Bearer auth on `/v1/*` |
| systemd unit | `parakeet.service` (`Restart=always`) |

## SprintFlow config

```
PARAKEET_STT_URL=http://your-asr-host:5092   # backend/.env (consumed by the sf-transcriber worker)
PARAKEET_STT_KEY=...                         # worker env
TRANSCRIBE_AGENT_NAME=sf-transcriber         # both sides — CallService dispatch claim + worker registration
```

With `TRANSCRIBE_AGENT_NAME` set, every call join token carries the agent
dispatch → the sf-transcriber worker (`deploy/voice/`) is spawned into every
call room automatically; `deploy/voice/README.md` covers the worker side.

## Alternative ASR server: transcribe-server (ggml)


[`transcribe-server/`](../transcribe-server/) is an open-source, OpenAI
Whisper-compatible STT server on [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp)
(ggml GGUF models — canary-qwen-2.5b, parakeet variants, streaming + diarizing
families). Litestar + granian (the same server as SprintFlow's backend),
Docker/compose ready, REST (`/v1/audio/transcriptions`, same contract) +
realtime WebSocket (`/v1/realtime`).

Because the ingestion contract is identical, the sf-transcriber worker needs
**zero code changes** — an engine swap is an env flip:

```bash
PARAKEET_STT_URL=http://127.0.0.1:5093   # transcribe-server in the same LXC (docker compose)
# PARAKEET_STT_KEY=<server's TRANSCRIBE_SERVER_API_KEY, if it sets one>
```

Shipping one with the parakeet server untouched is the intended A/B path: run
both, flip the URL per meeting, compare transcripts.

## audio.cpp — whisper-large-v3 + Burmese (2026-10-19)

[`deploy/audiocpp/`](../deploy/audiocpp/) is the SECOND engine, deployed
alongside (not instead of) parakeet: **audio.cpp** (0xShug0) serving
`whisper-large-v3` (general purpose) + the **BuzzASR/burmese** fine-tune
(`language=my`). It powers meeting-RECORDING transcription (the dock's ⏺
button → ffmpeg 16 kHz mono WAV → `/v1/audio/transcriptions`) and — when
`AUDIOCPP_STT_URL` is set — per-room live languages via the state endpoint's
`stt_model`. Parakeet stays the default live path; see
deploy/audiocpp/README.md for the deploy + verify-then-ship gate.
