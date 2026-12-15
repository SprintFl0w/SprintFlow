# LiveKit — Voice Calls & Meetings (optional integration)

SprintFlow's WebRTC media server is **LiveKit**, self-hosted by you. The app
never carries media itself — it mints signed join tokens, advertises live
rooms and relays webhooks. **Calls are entirely optional**: with no env
configured, `GET /api/calls/config` returns `{enabled: false}` and every call
button hides (the **Raid Call** ring keeps working — it is pure SprintFlow).

## Bring your own LiveKit

Any LiveKit server works (self-hosted `livekit/livekit-server` or LiveKit
Cloud). Requirements:

| Piece | Detail |
|-------|--------|
| Signaling | wss:// URL fronted by TLS (caddy/nginx in front of :7880, `flush_interval -1` for websocket-safe streaming) |
| RTC | TCP 7881 fallback + a UDP media range (pick one ABOVE the host's ephemeral range — e.g. 61000–61200 — or `bind: address already in use` strikes at random) |
| API key | a key/secret pair in the server config; the same secret goes to the app |

## Wiring SprintFlow

Backend env (restart to apply):

```bash
LIVEKIT_URL=wss://livekit.example.com   # what BROWSERS dial
LIVEKIT_API_KEY=<key from livekit.yaml>
LIVEKIT_API_SECRET=<secret from livekit.yaml>
```

`LIVEKIT_API_URL` is unset → the server API (RoomService twirp) derives from
`LIVEKIT_URL` (ws→https).

Webhooks: point the server's webhook config at
`https://<your-app>/api/calls/webhook` (Bearer JWT signed with the API
secret; the backend verifies it — an optional `Bearer ` prefix is stripped).

## Notes

- Rooms are ephemeral (`sf-topic-*` / `sf-stream-*` namespaced by UUID so
  multiple app instances can share one LiveKit); nothing to back up.
- Screen share publishes with `screenShareEncoding` (maxBitrate 6 Mbps,
  30 fps) and `contentHint: "detail"`.
- Recording + transcription: browser-side composite is uploaded to
  `/api/transcripts/recordings`; an external worker (see `deploy/voice/`)
  handles transcription. Without the worker configured, recording uploads
  still succeed but produce no transcript.
- TURN is deliberately not enabled by default; add `turn.enabled` in
  `livekit.yaml` + TLS on 5349 if symmetric-NAT clients show up.
