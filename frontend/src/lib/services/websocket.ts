import { browser } from "$app/environment";
import { getWsUrl } from "$lib/api/config";

class WebSocketService {
	private ws: WebSocket | null = null;
	private reconnectAttempts = 0;
	/** Consecutive failures before the "long outage" warning fires. */
	private maxReconnectAttempts = 5;
	private reconnectDelay = 3000;
	/** Backoff cap — retries never stop, they just slow down to this. */
	private MAX_RECONNECT_DELAY = 30000;
	/** `online`/`visibilitychange` resilience hook installed once. */
	private resilienceHooked = false;
	private eventHandlers: Map<string, Set<(data: any) => void>> = new Map();
	private connected: boolean = false;
	/** The resource path the app currently wants to be subscribed to. */
	private currentResourcePath: string | null = null;
	/** The resource path the active socket was opened with. */
	private activePath: string | null = null;
	/** The token the active socket was opened with. */
	private activeSocketToken: string | null = null;
	private reconnectTimer: number | null = null;
	private debounceTimer: number | null = null;
	private pingInterval: number | null = null;
	private lastPongTime: number | null = null;
	private PING_INTERVAL = 15000; // 15 seconds
	private PONG_TIMEOUT = 10000; // 10 seconds timeout for pong response
	// ⚠️ Liveness is judged by OUTSTANDING PINGS, never by wall-clock age of
	// the last pong (2026-12-09 disconnect-churn fix). The old check —
	// `Date.now() - lastPongTime > PING_INTERVAL + PONG_TIMEOUT` at each
	// tick — assumed the 15s timer fires on schedule. Hidden/background
	// tabs THROTTLE timers (Chrome: 1/min after 5 min; Android
	// WebView/Doze: suspended entirely), so the first tick after any stall
	// saw a 60s+ "stale" pong and CLOSED A HEALTHY SOCKET — then the next
	// throttled tick killed the fresh one too: periodic ~1-4min
	// disconnect/reconnect churn (measured: 30 sockets on one stream in
	// DevTools, every one closed by the client, backend healthy across
	// 6-min probes). Frames keep arriving while timers don't — a pong is
	// proof of life no matter how old the last tick is.
	private lastPingTime: number | null = null;
	/** True when the server answered the most recent ping (or none sent). */
	private pongSinceLastPing = true;

	/**
	 * Subscribe to `resourcePath` via the single omni WebSocket connection.
	 *
	 * The latest request always wins: rapid-fire calls (route param churn)
	 * are coalesced with a short trailing debounce and only the most recent
	 * path actually opens a socket — stale requests can never downgrade or
	 * resurrect an old connection.
	 */
	connect(resourcePath: string) {
		if (!browser) return;
		this.hookResilience();
		const token = localStorage.getItem("token");
		if (!token) {
			console.warn("No token found, cannot connect WebSocket");
			return;
		}

		// Remember the desired path immediately
		this.currentResourcePath = resourcePath;

		// Already connected (or connecting) to exactly this path → no-op
		if (
			this.ws &&
			this.activePath === resourcePath &&
			(this.ws.readyState === WebSocket.OPEN ||
				this.ws.readyState === WebSocket.CONNECTING)
		) {
			return;
		}

		// perf(2026-10-25): path change on a LIVE socket → in-band
		// re-subscription (backend re-authorizes + swaps channels on the
		// same connection). The old behavior — close + re-handshake per
		// topic navigation — opened a publish-drop window per click and
		// fired the `connected` refetch wave. A `resubscribe_failed` (or a
		// 3s ack timeout against an old backend) falls back to the
		// historical reconnect exactly as before.
		if (this.ws && this.ws.readyState === WebSocket.OPEN && this.activePath) {
			this.requestResubscribe(resourcePath);
			return;
		}

		// Coalesce rapid-fire connect() calls into a single socket
		if (this.debounceTimer) {
			clearTimeout(this.debounceTimer);
		}
		this.debounceTimer = window.setTimeout(() => {
			this.debounceTimer = null;
			this.openSocket(resourcePath);
		}, 120);
	}

	/** In-flight resubscribe state: the path we asked the server to switch
	 *  to, and the fallback timer that reverts to a reconnect on silence. */
	private wantedPath: string | null = null;
	private resubscribeTimer: number | null = null;

	private requestResubscribe(resourcePath: string) {
		this.wantedPath = resourcePath;
		const ws = this.ws;
		if (!ws || ws.readyState !== WebSocket.OPEN) return;
		try {
			ws.send(JSON.stringify({ type: "resubscribe", resource_path: resourcePath }));
		} catch {
			// socket died mid-send — the close handler reconnects
			return;
		}
		if (this.resubscribeTimer) clearTimeout(this.resubscribeTimer);
		this.resubscribeTimer = window.setTimeout(() => {
			this.resubscribeTimer = null;
			// no ack in time (old backend / dead socket) — historical path
			if (this.wantedPath && this.wantedPath !== this.activePath) {
				this.wantedPath = null;
				this.openSocket(resourcePath);
			}
		}, 3000);
	}

	private handleResubscribed(data: { resource_path?: string; channels?: string[] }) {
		if (this.resubscribeTimer) {
			clearTimeout(this.resubscribeTimer);
			this.resubscribeTimer = null;
		}
		const acked = data.resource_path ?? null;
		// a NEWER resubscribe superseded this ack — ask again for the latest
		if (this.wantedPath && acked !== this.wantedPath) {
			this.activePath = acked ?? this.activePath;
			const wanted = this.wantedPath;
			this.wantedPath = null;
			if (wanted) this.requestResubscribe(wanted);
			return;
		}
		if (acked) this.activePath = acked;
		this.wantedPath = null;
	}

	private handleResubscribeFailed() {
		if (this.resubscribeTimer) {
			clearTimeout(this.resubscribeTimer);
			this.resubscribeTimer = null;
		}
		const wanted = this.wantedPath;
		this.wantedPath = null;
		// server refused (or half-applied) — reconnect exactly as before
		if (wanted && this.activePath !== wanted) this.openSocket(wanted);
	}

	private openSocket(resourcePath: string) {
		if (!browser) return;

		const token = localStorage.getItem("token");
		if (!token) {
			console.warn("No token found, cannot connect WebSocket");
			return;
		}

		// A newer connect() superseded this one
		if (resourcePath !== this.currentResourcePath) return;

		// Already connected/connecting to exactly this path
		if (
			this.ws &&
			this.activePath === resourcePath &&
			(this.ws.readyState === WebSocket.OPEN ||
				this.ws.readyState === WebSocket.CONNECTING)
		) {
			return;
		}

		// Cancel any pending reconnect for the old path
		if (this.reconnectTimer) {
			clearTimeout(this.reconnectTimer);
			this.reconnectTimer = null;
		}

		// Close the previous socket without triggering reconnect logic
		if (this.ws) {
			console.log(
				"Switching WebSocket from",
				this.activePath,
				"to",
				resourcePath,
			);
			this.ws.onclose = null;
			this.ws.close();
			this.ws = null;
		}

		this.activePath = resourcePath;
		this.activeSocketToken = token;
		this.reconnectAttempts = 0;

		const wsUrl = `${getWsUrl(`/omni/${resourcePath}`)}?token=${token}`;

		try {
			const socket = new WebSocket(wsUrl);
			this.ws = socket;
			this.socketCreatedAt = Date.now();
			// The keepalive + watchdog loop runs from socket CREATION (not
			// onopen) so a socket that never opens still gets watched — the
			// watchdog force-closes stalled CONNECTING handshakes and heals
			// a missing socket while a subscription is wanted.
			this.startPingInterval();

			socket.onopen = () => {
				this.connected = true;
				this.reconnectAttempts = 0;
				this.lastPongTime = Date.now();
				// nothing outstanding — the fresh socket owes no pong yet
				this.lastPingTime = null;
				this.pongSinceLastPing = true;
				console.log("Omni WebSocket connected:", resourcePath);
				this.emit("connected", { resourcePath });
			};

			socket.onmessage = (event) => {
				try {
					const data = JSON.parse(event.data);
					// Handle pong responses to keepalive pings
					if (data.type === "pong") {
						this.lastPongTime = Date.now();
						this.pongSinceLastPing = true;
						return;
					}
					// In-band resubscription control frames (perf 2026-10-25):
					// the path changed without a reconnect — see connect().
					if (data.type === "resubscribed") {
						this.handleResubscribed(data);
						return;
					}
					if (data.type === "resubscribe_failed") {
						this.handleResubscribeFailed();
						return;
					}
					this.handleMessage(data);
				} catch (error) {
					console.error("Failed to parse WebSocket message:", error);
				}
			};

			socket.onerror = (error) => {
				console.error("WebSocket error:", error);
				this.emit("error", error);
			};

			socket.onclose = () => {
				// Ignore close of a socket that was replaced on purpose
				if (this.ws === socket) {
					this.ws = null;
				}
				this.connected = false;
				this.emit("disconnected", {});
				// ⚠️ Reconnect to the path the app wants NOW — never the path
				// this socket was OPENED with (2026-12 user report: "websocket
				// not reconnecting after browser idle, no DM notifications,
				// presence still online"). The in-band resubscribe keeps ONE
				// socket across topic/stream navigation, so after any
				// navigation this closure's `resourcePath` is STALE while
				// `currentResourcePath` moved ahead — the old equality check
				// (`currentResourcePath === resourcePath`) then silently
				// skipped the reconnect and the socket stayed dead until a
				// manual reload: the ping loop only acts on OPEN sockets
				// (silent once this.ws is null) and wake() only fires on tab
				// visibility / network events, so a machine sleeping with the
				// tab visible recovered nothing. Every intentional replacement
				// nulls this handler out BEFORE closing (openSocket,
				// disconnect, refreshWithCurrentToken), so ANY close reaching
				// here is unexpected → always retry while the app still wants
				// a connection. Regression harness:
				// frontend/ws-idle-reconnect-e2e.tmp.mjs
				if (this.currentResourcePath) {
					this.attemptReconnect(this.currentResourcePath);
				}
			};
		} catch (error) {
			console.error("Failed to create WebSocket:", error);
			this.emit("error", error);
		}
	}

	/**
	 * THE silent killer fix (2026-10): the old loop GAVE UP after
	 * `maxReconnectAttempts` (5 tries ≈ 45s). Every outage longer than
	 * that — laptop sleep/wake, backend restart, Wi-Fi switch — left the
	 * omni socket dead until a manual reload, and every realtime surface
	 * (notification.created, message.created, call.raid, call.active)
	 * silently stopped → "desktop notifications sometimes stop working".
	 * Retries now NEVER stop: linear backoff capped at 30s, an immediate
	 * retry on network-return/tab-visible (hookResilience), and a
	 * one-time `max_reconnect_reached` emission at the old threshold so
	 * UI surfaces can flag the degraded state.
	 */
	private attemptReconnect(resourcePath: string) {
		if (this.reconnectAttempts === this.maxReconnectAttempts) {
			// crossing the old give-up threshold — still retrying, but say so
			console.error(
				"WebSocket down for a while — keeping retrying (capped backoff). " +
					"Realtime alerts are degraded until the connection returns.",
			);
			this.emit("max_reconnect_reached", {});
		}

		if (this.reconnectTimer) {
			clearTimeout(this.reconnectTimer);
		}

		this.reconnectTimer = window.setTimeout(
			() => {
				this.reconnectTimer = null;
				this.reconnectAttempts++;
				console.log(`Reconnecting... Attempt ${this.reconnectAttempts}`);
				this.openSocket(resourcePath);
			},
			this.nextReconnectDelay(),
		);
	}

	/** Linear backoff (3s, 6s, 9s…) capped at 30s. */
	private nextReconnectDelay(): number {
		const attempt = Math.max(1, this.reconnectAttempts);
		return Math.min(this.reconnectDelay * attempt, this.MAX_RECONNECT_DELAY);
	}

	/**
	 * Wake-time resilience (2026-10): a laptop waking from sleep, the
	 * network coming back, or the tab becoming visible must produce an
	 * IMMEDIATE reconnect attempt instead of waiting out the backoff —
	 * users switch back to SprintFlow exactly then, and a dead socket
	 * silently ate every notification until the next natural retry.
	 */
	private hookResilience(): void {
		if (!browser || this.resilienceHooked) return;
		this.resilienceHooked = true;

		const wake = () => {
			if (!this.currentResourcePath) return; // intentionally disconnected
			if (
				this.ws &&
				(this.ws.readyState === WebSocket.OPEN ||
					this.ws.readyState === WebSocket.CONNECTING)
			) {
				return; // alive or already re-opening — nothing to do
			}
			// Drop the backoff timer and retry now (a fresh attempt resets
			// the failure count once the socket actually opens).
			if (this.reconnectTimer) {
				clearTimeout(this.reconnectTimer);
				this.reconnectTimer = null;
			}
			console.log("[WS] Network/tab wake — reconnecting immediately");
			this.connect(this.currentResourcePath);
		};

		// ⚡ Zombie-socket check (2026-12 team report: "switch away and back
		// → chat dead"): while hidden, the browser throttles timers — the
		// ping interval stalls, the SERVER may drop the socket, yet
		// readyState can still read OPEN, so wake() above sees "alive" and
		// does nothing. On becoming visible: send an immediate ping (a
		// zombie fails the send or times out on the pong → the interval's
		// check closes it). ⚠️ Judge by the OUTSTANDING PING, never by the
		// age of lastPongTime (2026-12-09): after hours hidden a HEALTHY
		// socket's last pong is ancient — the old age check closed it on
		// every wake. One round-trip decides: no pong within the timeout
		// → close for reconnect; pong → stay (the interval keeps pinging).
		document.addEventListener("visibilitychange", () => {
			if (document.hidden) return;
			if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return; // wake() owns this
			const ws = this.ws;
			try {
				ws.send(JSON.stringify({ type: "ping" }));
			} catch {
				// send on a dead socket throws — close so wake() reconnects
				ws.close();
				return;
			}
			this.lastPingTime = Date.now();
			this.pongSinceLastPing = false;
			window.setTimeout(() => {
				// the socket may have been replaced/closed meanwhile — only
				// judge the one we just pinged
				if (this.ws !== ws || ws.readyState !== WebSocket.OPEN) return;
				if (!this.pongSinceLastPing) {
					console.warn("[WS] Zombie socket on wake — closing for reconnect");
					ws.close();
				}
			}, this.PONG_TIMEOUT);
		});

		window.addEventListener("online", wake);
		document.addEventListener("visibilitychange", () => {
			if (!document.hidden) wake();
		});
	}

	private handleMessage(data: any) {
		if (
			data.type === "connection.established" ||
			data.type === "connected" ||
			data.type === "anon connected"
		) {
			this.emit(data.type, data);
			return;
		}

		// Handle server pings - respond with pong
		if (data.type === "ping") {
			this.sendPong();
			return;
		}

		const eventType = data?.type;

		if (!eventType) {
			console.warn("Received message without type field:", data);
			return;
		}

		// Canonical dotted event names (e.g. "topic.status_changed")
		this.emit(eventType, data);

		if (eventType === "typing") {
			this.emit("typing_indicator", data);
		}
	}

	/** A CONNECTING socket older than this is force-closed so the reconnect
	 *  loop retries — a wake with a still-associating network leaves the
	 *  handshake hanging in CONNECTING forever (wake() treats CONNECTING as
	 *  "already re-opening" and does nothing). */
	private static CONNECTING_GIVEUP_MS = 60000;
	private socketCreatedAt = 0;

	private startPingInterval() {
		// Clear any existing interval
		if (this.pingInterval) {
			clearInterval(this.pingInterval);
		}

		this.pingInterval = window.setInterval(() => {
			const ws = this.ws;
			if (ws && ws.readyState === WebSocket.OPEN) {
				// Dead only if a ping we ACTUALLY SENT is still unanswered
				// after a full pong timeout. A throttled tick with an old
				// lastPongTime means nothing — the next ping's pong (frames
				// are never throttled, only timers) proves the socket alive.
				if (
					this.lastPingTime !== null &&
					!this.pongSinceLastPing &&
					Date.now() - this.lastPingTime > this.PONG_TIMEOUT
				) {
					console.warn("Pong timeout, reconnecting WebSocket");
					ws.close();
					return;
				}

				try {
					ws.send(JSON.stringify({ type: "ping" }));
				} catch {
					// readyState raced CLOSED between the check and the send —
					// close so onconnect reconnects instead of throwing in a
					// timer callback every tick.
					ws.close();
					return;
				}
				this.lastPingTime = Date.now();
				this.pongSinceLastPing = false;
				return;
			}

			// ⚠️ Watchdog (2026-12): the loop used to act ONLY on OPEN sockets
			// and stayed silent otherwise — a dead socket whose reconnect was
			// skipped or lost (stale-path close check, a close processed while
			// the machine slept, a failed open) never healed on its own. If
			// the app still wants a connection, make sure one is on the way.
			if (!this.currentResourcePath) return; // intentionally disconnected
			if (ws && ws.readyState === WebSocket.CONNECTING) {
				if (Date.now() - this.socketCreatedAt > WebSocketService.CONNECTING_GIVEUP_MS) {
					console.warn("[WS] Handshake stalled — forcing reconnect");
					ws.close(); // onclose → attemptReconnect
				}
				return;
			}
			if ((!ws || ws.readyState === WebSocket.CLOSED) && !this.reconnectTimer && !this.debounceTimer) {
				if (!localStorage.getItem("token")) return; // logged out — nothing to heal
				console.warn("[WS] Watchdog: no live socket while subscribed — reconnecting");
				this.attemptReconnect(this.currentResourcePath);
			}
			// CLOSING: the close handler is already running — leave it be.
		}, this.PING_INTERVAL);
	}

	/**
	 * Send a typing indicator for a topic.
	 */
	sendTyping(topicId: string, streamId: string | null, isTyping: boolean) {
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(
				JSON.stringify({
					type: "typing",
					topic_id: topicId,
					stream_id: streamId,
					is_typing: isTyping,
					timestamp: new Date().toISOString(),
				}),
			);
		}
	}

	/**
	 * Send a raw JSON message over the omni socket (when open).
	 * Used by the user-presence layer for client-declared Online/Away
	 * transitions: {type: "presence", status: "online" | "away"}.
	 */
	sendRaw(payload: Record<string, unknown>) {
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify(payload));
		}
	}

	/** True while the omni socket is connected. */
	get isOpen(): boolean {
		return !!this.ws && this.ws.readyState === WebSocket.OPEN;
	}

	/**
	 * F2: presence heartbeat — "I am viewing this topic right now".
	 * Rides the existing connection (no new sockets — storm prevention rule).
	 * Server records the viewer (60s TTL) and broadcasts throttled
	 * `topic.presence.updated` events to the topic + stream channels.
	 */
	sendPresenceHeartbeat(topicId: string) {
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify({ type: "presence.heartbeat", topic_id: topicId }));
		}
	}

	disconnect() {
		// Clear timers
		if (this.pingInterval) {
			clearInterval(this.pingInterval);
			this.pingInterval = null;
		}
		if (this.debounceTimer) {
			clearTimeout(this.debounceTimer);
			this.debounceTimer = null;
		}
		if (this.reconnectTimer) {
			clearTimeout(this.reconnectTimer);
			this.reconnectTimer = null;
		}
		if (this.resubscribeTimer) {
			clearTimeout(this.resubscribeTimer);
			this.resubscribeTimer = null;
		}
		this.wantedPath = null;

		if (this.ws) {
			this.ws.onclose = null;
			this.ws.close();
			this.ws = null;
		}
		this.connected = false;
		this.currentResourcePath = null;
		this.activePath = null;
		this.activeSocketToken = null;
		this.lastPongTime = null;
		this.lastPingTime = null;
		this.pongSinceLastPing = true;
	}

	isConnected(): boolean {
		return this.connected;
	}

	getCurrentResourcePath(): string | null {
		return this.currentResourcePath;
	}

	/**
	 * Re-open the current socket with the latest token from localStorage.
	 * Called after a silent token refresh so a long-lived connection never
	 * keeps running on expired credentials (it would silently degrade to
	 * an anonymous subscription and stop receiving user events).
	 */
	refreshWithCurrentToken() {
		if (!browser) return;
		const path = this.currentResourcePath;
		if (!path) return;
		const token = localStorage.getItem("token");
		if (!token) return;
		if (this.activeSocketToken === token) return; // already current

		console.log("[WS] Token refreshed — reconnecting with fresh credentials");
		// Drop the existing socket quietly; connect() opens a fresh one
		if (this.ws) {
			this.ws.onclose = null;
			this.ws.close();
			this.ws = null;
		}
		this.connected = false;
		this.connect(path);
	}

	// ── Event subscription ────────────────────────────────────────────

	on(event: string, handler: (data: any) => void) {
		if (!this.eventHandlers.has(event)) {
			this.eventHandlers.set(event, new Set());
		}
		this.eventHandlers.get(event)!.add(handler);
	}

	off(event: string, handler: (data: any) => void) {
		this.eventHandlers.get(event)?.delete(handler);
	}

	private emit(event: string, data: any) {
		const handlers = this.eventHandlers.get(event);
		if (handlers) {
			handlers.forEach((handler) => {
				try {
					handler(data);
				} catch (err) {
					console.error(`Error in ${event} handler:`, err);
				}
			});
		}
	}

	private sendPong() {
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify({ type: "pong" }));
		}
	}
}

export const wsService = new WebSocketService();
