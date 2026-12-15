/**
 * Doodles — multiplayer whiteboard + screen-share annotation engine.
 *
 * ONE engine behind two surfaces: `doodleStore.strokes` is painted by
 * DoodleCanvas (the standalone DoodleBoard whiteboard and the
 * DoodleOverlay annotation layer over the call stage both bind it).
 * Multiplayer rides the LiveKit data channel of the CURRENT call
 * (`callStore.lkRoom`, topic `sf-doodle`, reliable) — see
 * ./doodle-protocol.ts for the wire format.
 *
 * LiveKit does NOT echo a data packet back to its sender (the
 * `DataReceived` callback receives `RemoteParticipant?` only), so every
 * local mutation is echoed locally: input methods apply to `strokes`
 * first, then fire-and-forget publish. An inbound packet whose
 * `participant.identity` matches the local identity is dropped
 * defensively (in case a server ever does echo).
 *
 * Strokes are ephemeral: the whole store resets when `callStore.active`
 * flips (call teardown / new call) — doodles never outlive the call.
 */

import { RoomEvent, type RemoteParticipant, type Room } from "livekit-client";
import { browser } from "$app/environment";
import { untrack } from "svelte";
import { dock } from "../../components/calls/dock-state.svelte";
import { callStore } from "$lib/services/calls.svelte";
import {
	DOODLE_CURSOR_TOPIC,
	DOODLE_DATA_TOPIC,
	DOODLE_DRAWING_HINT_TTL_MS,
	DOODLE_IMAGE_MAX_CHARS,
	DOODLE_MAX_STROKES,
	DOODLE_SNAPSHOT_CHUNK,
	type DoodleFill,
	type DoodleMessage,
	type DoodlePoint,
	type DoodleStroke,
	type DoodleTool,
	bgColorMessage,
	clearMessage,
	decodeDoodleMessage,
	encodeDoodleMessage,
	imageInsertMessages,
	newStrokeId,
	restyleMessage,
	strokeBeginMessage,
	strokeEndMessage,
	strokePointsMessage,
	strokeUpdateMessage,
	undoMessage,
} from "./doodle-protocol";

/** LAZY media-share handle — a static import would cycle (media-share
 * dynamically imports this module); media-share.svelte registers itself
 * on load, so this resolves once the call UI is mounted. */
let mediaShareLazy: { mediaShareStore: import("./media-share.svelte").MediaShareStore } | null = null;
export function getMediaShareStore(): import("./media-share.svelte").MediaShareStore | null {
	return mediaShareLazy?.mediaShareStore ?? null;
}

/** Registered by media-share.svelte on import (breaks the cycle). */
export function registerMediaShareStore(mod: { mediaShareStore: import("./media-share.svelte").MediaShareStore }): void {
	mediaShareLazy = mod;
}

const encoder = new TextEncoder();

// ── BOARD IS DATA-ONLY (2026-10-27): no video track at all — every
//    client renders the same stroke objects locally (crisper, themed,
//    zero stage-track conflicts). Draw commands ride the sf-doodle
//    reliable channel; pointer cursors ride the unreliable one; late
//    joiners get a chunked snapshot from the owner. ───────────────────
/** Cursor publish throttle (ms) — ~20Hz is plenty for a pointer. */
const CURSOR_SEND_INTERVAL_MS = 50;
/** A remote cursor older than this stops rendering. */
const CURSOR_TTL_MS = 2_500;

export class DoodleStore {
	/** All strokes in painter's order (erasers erase what precedes them). */
	strokes = $state<DoodleStroke[]>([]);
	/** Active tool — pen | highlighter | eraser | shapes | smooth | text |
	 * connectors | select. */
	tool = $state<DoodleTool>("pen");
	/** Current color (CSS color; the toolbar seeds `var(--accent)` too). */
	color = $state("#38bdf8");
	/** Stroke width in CSS px (toolbar slider). */
	width = $state(3);
	/** Fill mode applied to NEW closed shapes (rect/rrect/ellipse). */
	fill = $state<DoodleFill>("none");
	/** SELECT tool: locally-selected stroke id (selection is personal,
	 * never broadcast — everyone keeps their own). */
	selectedId = $state<string | null>(null);
	/** Screen-share annotation mode (DoodleOverlay interactivity). */
	overlayEnabled = $state(false);
	/** Standalone whiteboard (DoodleBoard) visibility — a STAGE takeover
	 * published to the room, not a local-only dialog. */
	boardOpen = $state(false);
	/** Board open/publish refusal (surfaced next to the dock error). */
	boardError = $state("");
	/** LiveKit identity of the board CONTROLLER (the opener). Only they
	 * see the close control — the stage-race guard (2026-10-27). */
	boardOwner = $state<string | null>(null);
	/** A board is running (mine or remote) — drives the ✏️ glow + guards. */
	boardRemoteOpen = $state(false);
	/** Remote pointer cursors (identity → last position + timestamp) —
	 * rendered as name-tagged dots on every doodle surface. */
	remoteCursors = $state<Record<string, { x: number; y: number; at: number }>>({});
	/** Reassembly buffer for an incoming board snapshot. */
	private snapshotBuf: { total: number; parts: Map<number, string> } | null = null;
	/** WHITEBOARD PAPER (2026-10-31): the board's background color —
	 * "auto" = theme default. Broadcast via `doodle.bg`; the OVERLAY
	 * never paints it (it must stay transparent over video). */
	bgColor = $state<string>("auto");
	/** Placed by the toolbar's file picker, CONSUMED by a canvas $effect
	 *  (the surface knows its own aspect — placement math lives there). */
	pendingImage = $state<{ src: string; w: number; h: number } | null>(null);
	/** Reassembly buffers for incoming inserted images (id → meta+parts). */
	private imageBufs = new Map<
		string,
		{ total: number; parts: Map<number, string>; x: number; y: number; w: number; h: number; at: number }
	>();

	/** CONCURRENT SHARE (2026-10-29): a peer asking the live presenter
	 * to hand over the stage — the dialog renders from this. */
	stageRequest = $state<{ name: string; from: string } | null>(null);
	#stageRequestResolve: ((granted: boolean) => void) | null = null;
	/** Last cursor publish (throttle) + last snapshot send (anti-spam). */
	private lastCursorSent = 0;
	private lastSnapshotAt = 0;
	/** identity → epoch ms of their last stroke packet ("✏️ n drawing"). */
	remoteDrawing = $state<Record<string, number>>({});

	/** Bumped on EVERY content change — DoodleCanvas renders from it. */
	revision = $state(0);
	/**
	 * Bumped when strokes END (or are removed): the canvas re-strokes
	 * completed strokes as a single path so highlighter alpha stays
	 * uniform (incremental segments would double-composite the joints).
	 */
	structureEpoch = $state(0);

	/** The Room instance whose listeners are currently attached. */
	private wiredRoom: Room | null = null;
	private pruneTimer: ReturnType<typeof setInterval> | null = null;
	private handleParticipantJoined = () => {
		// let their subscriptions settle, then push the full board
		if (this.boardOpen && this.boardOwner === this.localIdentity) {
			window.setTimeout(() => this.sendSnapshot(), 1_500);
		}
	};

	// ── identity ─────────────────────────────────────────────────────────

	/** This client's LiveKit identity ("local" off-call). */
	/** A board is live for ANYONE (drives the theater + the glow). */
	get boardLive(): boolean {
		return this.boardOpen || this.boardRemoteOpen;
	}

	/** Late joiner: ask the room for the current board. */
	requestSyncPublic(): void {
		this.requestSync();
	}

	/** CONCURRENT SHARE (2026-10-29): ask the live presenter to hand
	 * over the stage. Resolves true on grant, false on deny/timeout. */
	requestStagePermission(myName: string): Promise<boolean> {
		const room = callStore.lkRoom;
		if (!room) return Promise.resolve(false);
		this.publish({ v: 1, kind: "doodle.stage-request", name: myName.slice(0, 80) });
		return new Promise<boolean>((resolve) => {
			this.#stageRequestResolve = resolve;
			// no answer in 25s = denied (the presenter may be away)
			setTimeout(() => {
				if (this.#stageRequestResolve === resolve) {
					this.#stageRequestResolve = null;
					dock.showCallToast("No answer — the presenter may be away");
					resolve(false);
				}
			}, 25_000);
		});
	}

/** The presenter's Allow/Deny (public — the dock's dialog calls it). */
	answerStageRequest(granted: boolean, to: string): void {
		this.publish({
			v: 1,
			kind: granted ? "doodle.stage-grant" : "doodle.stage-deny",
			to,
		});
		this.stageRequest = null;
		if (granted) {
			// the presenter hands over: their own share stops first
			void import("./media").then((m) => m.toggleScreenShare(callStore));
		}
	}

	/** ONE PRESENTER (2026-10-29): the LOCAL display of a PEER's board is
	 * dropped (their copy keeps running — the stage is mine now). */
	dropRemoteBoard(): void {
		if (this.boardOpen) return; // mine — closeBoard is the path
		this.boardRemoteOpen = false;
		this.boardOwner = null;
	}

	/** Human name of whoever opened the board (viewer status line). */
	get boardOwnerName(): string | null {
		if (!this.boardOwner) return null;
		if (this.boardOwner === this.localIdentity) return null; // it's me
		return (
			callStore.participants.find((p) => p.identity === this.boardOwner)?.name ??
			this.boardOwner
		);
	}

	/** Whether THIS tab may close the running board (opener only). */
	get canControlBoard(): boolean {
		return this.boardOpen && (this.boardOwner === null || this.boardOwner === this.localIdentity);
	}

	get localIdentity(): string {
		return callStore.lkRoom?.localParticipant.identity ?? "local";
	}

	/** How many peers have drawn within the hint TTL. */
	get drawingCount(): number {
		const cutoff = Date.now() - DOODLE_DRAWING_HINT_TTL_MS;
		let n = 0;
		for (const at of Object.values(this.remoteDrawing)) {
			if (at > cutoff) n += 1;
		}
		return n;
	}

	// ── wiring ───────────────────────────────────────────────────────────

	/**
	 * Attach the doodle listeners to the CURRENT call's room. Idempotent
	 * per Room instance — call it on mount and before every publish; a
	 * new Room (new call) is wired automatically.
	 */
	ensureWired(): void {
		const room = callStore.lkRoom;
		if (!room || this.wiredRoom === room) return;
		this.unwire();
		// Defensive: probe/e2e fakes may omit the emitter — a doodle must
		// never take the call down with it.
		if (typeof room.on === "function") {
			room.on(RoomEvent.DataReceived, this.handleDataReceived);
			room.on(RoomEvent.ParticipantDisconnected, this.handleParticipantLeft);
			// DATA-ONLY board: a late joiner gets the full snapshot from
			// the owner after their subscriptions settle.
			room.on(RoomEvent.ParticipantConnected, this.handleParticipantJoined);
		}
		this.wiredRoom = room;
		if (browser && this.pruneTimer === null) {
			this.pruneTimer = setInterval(() => {
				this.pruneDrawingHints();
				this.pruneCursors();
				this.pruneImageBufs();
			}, 1_000);
		}
	}

	/** Detach listeners (call switch / teardown). */
	unwire(): void {
		const room = this.wiredRoom;
		if (room && typeof room.off === "function") {
			room.off(RoomEvent.DataReceived, this.handleDataReceived);
			room.off(RoomEvent.ParticipantDisconnected, this.handleParticipantLeft);
			room.off(RoomEvent.ParticipantConnected, this.handleParticipantJoined);
		}
		this.wiredRoom = null;
		if (this.pruneTimer !== null) {
			clearInterval(this.pruneTimer);
			this.pruneTimer = null;
		}
	}

	private handleDataReceived = (
		payload: Uint8Array,
		participant?: RemoteParticipant,
		_kind?: unknown,
		topic?: string,
	): void => {
		if (topic !== DOODLE_DATA_TOPIC) return;
		// LiveKit does not echo to the sender — but if a future server
		// does, our packets are already applied via local echo.
		if (participant && participant.identity === this.localIdentity) return;
		const msg = decodeDoodleMessage(payload);
		if (!msg) return;
		this.applyMessage(msg, participant?.identity ?? "unknown");
	};

	private handleParticipantLeft = (participant: RemoteParticipant): void => {
		if (participant.identity in this.remoteDrawing) {
			const next = { ...this.remoteDrawing };
			delete next[participant.identity];
			this.remoteDrawing = next;
		}
	};

	private pruneDrawingHints(): void {
		const cutoff = Date.now() - DOODLE_DRAWING_HINT_TTL_MS;
		let changed = false;
		const next: Record<string, number> = {};
		for (const [id, at] of Object.entries(this.remoteDrawing)) {
			if (at > cutoff) next[id] = at;
			else changed = true;
		}
		if (changed) this.remoteDrawing = next;
	}

	// ── publish + local echo ─────────────────────────────────────────────

	private publish(msg: DoodleMessage): void {
		this.ensureWired();
		const room = callStore.lkRoom;
		if (!room) return; // off-call — local-only doodling (e.g. dev)
		try {
			void room.localParticipant
				.publishData(encoder.encode(encodeDoodleMessage(msg)), {
					reliable: true,
					topic: DOODLE_DATA_TOPIC,
				})
				.catch(() => {
					/* room reconnecting — strokes stay local until it recovers */
				});
		} catch {
			/* never let a doodle break a call */
		}
	}

	/** POINTER CURSORS ride the UNRELIABLE channel (loss is fine — the
	 * next mousemove replaces it) at ~20Hz. */
	publishCursor(x: number, y: number): void {
		const now = Date.now();
		if (now - this.lastCursorSent < CURSOR_SEND_INTERVAL_MS) return;
		this.lastCursorSent = now;
		const msg: DoodleMessage = { v: 1, kind: "doodle.cursor", x, y };
		const room = callStore.lkRoom;
		if (!room) return;
		try {
			void room.localParticipant
				.publishData(encoder.encode(encodeDoodleMessage(msg)), {
					reliable: false,
					topic: DOODLE_CURSOR_TOPIC,
				})
				.catch(() => {});
		} catch {
			/* cursors are best-effort */
		}
	}

	/** Prune stale remote cursors (same cadence as the drawing hints). */
	private pruneCursors(): void {
		const cutoff = Date.now() - CURSOR_TTL_MS;
		let changed = false;
		const next: Record<string, { x: number; y: number; at: number }> = {};
		for (const [id, cur] of Object.entries(this.remoteCursors)) {
			if (cur.at > cutoff) next[id] = cur;
			else changed = true;
		}
		if (changed) this.remoteCursors = next;
	}

	/** Drop half-assembled image payloads older than 30s (sender died). */
	private pruneImageBufs(): void {
		const cutoff = Date.now() - 30_000;
		for (const [id, buf] of this.imageBufs) if (buf.at < cutoff) this.imageBufs.delete(id);
	}

	/** Send the FULL stroke set to a late joiner — chunked snapshot parts
	 * over the reliable channel (the owner is the only responder). */
	private sendSnapshot(): void {
		const now = Date.now();
		if (now - this.lastSnapshotAt < 2_000) return; // anti-spam
		this.lastSnapshotAt = now;
		// v2 payload: strokes + paper color (receivers accept the bare-array
		// pre-bg form too — see the snapshot case in applyMessage).
		const json = JSON.stringify({ strokes: doodleStore.strokes, bgColor: this.bgColor });
		const total = Math.max(1, Math.ceil(json.length / DOODLE_SNAPSHOT_CHUNK));
		for (let seq = 1; seq <= total; seq += 1) {
			const part: DoodleMessage = {
				v: 1,
				kind: "doodle.snapshot",
				seq,
				total,
				data: json.slice((seq - 1) * DOODLE_SNAPSHOT_CHUNK, seq * DOODLE_SNAPSHOT_CHUNK),
			};
			this.publish(part);
		}
	}

	/** Ask the room for the current board (late joiner). */
	private requestSync(): void {
		this.publish({ v: 1, kind: "doodle.sync-request" });
	}

	/**
	 * Apply a decoded protocol message (from the wire, or locally echoed).
	 * `author` is the LiveKit identity of the sender — the wire payloads
	 * don't carry it (DataReceived provides the RemoteParticipant).
	 */
	applyMessage(msg: DoodleMessage, author: string): void {
		switch (msg.kind) {
			case "doodle.stroke.begin": {
				this.strokes.push({
					id: msg.id,
					author,
					color: msg.color,
					width: msg.width,
					tool: msg.tool,
					points: [[msg.x, msg.y]],
					done: false,
					fill: msg.fill,
				});
				this.evictOldest();
				if (author !== this.localIdentity) {
					this.remoteDrawing = { ...this.remoteDrawing, [author]: Date.now() };
				}
				break;
			}
			case "doodle.stroke.points": {
				const stroke = this.findById(msg.id);
				if (!stroke) return;
				stroke.points.push(...msg.points);
				if (author !== this.localIdentity) {
					this.remoteDrawing = { ...this.remoteDrawing, [author]: Date.now() };
				}
				break;
			}
			case "doodle.stroke.end": {
				const stroke = this.findById(msg.id);
				if (!stroke) return;
				stroke.done = true;
				// connector endpoint snaps resolved on the author's release
				if (msg.anchorA) stroke.anchorA = msg.anchorA;
				if (msg.anchorB) stroke.anchorB = msg.anchorB;
				this.structureEpoch += 1;
				break;
			}
			case "doodle.stroke.update": {
				// SELECT-move: REPLACE the whole point set (last packet wins)
				const moved = this.findById(msg.id);
				if (!moved) return;
				moved.points = msg.points;
				this.structureEpoch += 1;
				break;
			}
			case "doodle.undo": {
				const index = this.strokes.findIndex((s) => s.id === msg.id);
				if (index === -1) return;
				this.strokes.splice(index, 1);
				this.structureEpoch += 1;
				break;
			}
			case "doodle.text": {
				// label a text-bearing shape (or a free-text stroke)
				const target = this.strokes.find((s) => s.id === msg.id);
				if (!target) return;
				target.text = msg.text;
				// ⚠️ MUST bump structureEpoch, not just revision: text changes
				// no point counts, so the incremental renderer would never
				// repaint and the label appeared only after the NEXT stroke
				// (the "text appears after clicking with a draw tool" bug).
				this.structureEpoch += 1;
				break;
			}
			case "doodle.restyle": {
				// SELECT-tool recolor — a render-visible change to ONE stroke.
				const target = this.strokes.find((st) => st.id === msg.id);
				if (!target) return;
				target.color = msg.color;
				this.structureEpoch += 1;
				break;
			}
			case "doodle.image.begin": {
				// INSERTED IMAGE header — hold the geometry until every chunk
				// lands, then assemble the stroke (see the chunk case).
				this.imageBufs.set(msg.id, {
					total: msg.total,
					parts: new Map(),
					x: msg.x,
					y: msg.y,
					w: msg.w,
					h: msg.h,
					at: Date.now(),
				});
				break;
			}
			case "doodle.image.chunk": {
				const buf = this.imageBufs.get(msg.id);
				if (!buf) break;
				buf.parts.set(msg.seq, msg.data);
				if (buf.parts.size < buf.total) break;
				this.imageBufs.delete(msg.id);
				const src = Array.from({ length: buf.total }, (_, i) => buf.parts.get(i + 1) ?? "").join("");
				if (src.length > DOODLE_IMAGE_MAX_CHARS || !src.startsWith("data:image/")) break;
				this.strokes.push({
					id: msg.id,
					author,
					color: "#ffffff",
					width: 2,
					tool: "image",
					points: [[buf.x, buf.y], [buf.x + buf.w, buf.y + buf.h]] as DoodlePoint[],
					done: true,
					src,
				});
				this.evictOldest();
				this.structureEpoch += 1;
				break;
			}
			case "doodle.bg": {
				// paper color — "auto" rides the same wire form
				this.bgColor = msg.color;
				break;
			}
			case "doodle.cursor": {
				// high-frequency, loss-tolerant — NO revision bump (the DOM
				// cursor overlay reads the record reactively)
				this.remoteCursors = {
					...this.remoteCursors,
					[author]: { x: msg.x, y: msg.y, at: Date.now() },
				};
				break;
			}
			case "doodle.sync-request": {
				// a late joiner asks — ONLY the owner answers (anti-storm)
				if (this.boardOpen && this.boardOwner === this.localIdentity) {
					this.sendSnapshot();
				}
				break;
			}
			case "doodle.snapshot": {
				if (author === this.localIdentity) break;
				let buf = this.snapshotBuf;
				if (!buf || buf.total !== msg.total) {
					buf = { total: msg.total, parts: new Map() };
					this.snapshotBuf = buf;
				}
				buf.parts.set(msg.seq, msg.data);
				if (buf.parts.size === buf.total) {
					try {
						const ordered = Array.from({ length: buf.total }, (_, i) => buf.parts.get(i + 1) ?? "").join("");
						const parsed = JSON.parse(ordered) as unknown;
						// v2 (2026-10-31): `{ strokes, bgColor }` — a bare ARRAY is a pre-bg
						// peer's payload (deploy rollover): strokes only, bg stays "auto".
						const strokes = Array.isArray(parsed)
							? (parsed as DoodleStroke[])
							: Array.isArray((parsed as { strokes?: unknown })?.strokes)
								? ((parsed as { strokes: DoodleStroke[] }).strokes)
								: null;
						const bg = parsed !== null && !Array.isArray(parsed) && typeof (parsed as { bgColor?: unknown }).bgColor === "string"
							? (parsed as { bgColor: string }).bgColor
							: null;
						if (strokes && strokes.every((s) => s && typeof s.id === "string" && Array.isArray(s.points))) {
							this.strokes = strokes;
							if (bg) this.bgColor = bg;
							this.structureEpoch += 1;
						}
					} catch {
						/* corrupt chunk set — a re-request heals it */
					}
					this.snapshotBuf = null;
				}
				break;
			}
			case "doodle.stage-request": {
				// only the LIVE presenter answers — everyone else ignores
				if (!callStore.screenSharing) break;
				this.stageRequest = { name: msg.name, from: author };
				this.revision += 1;
				break;
			}
			case "doodle.stage-grant": {
				if (msg.to !== this.localIdentity) break;
				dock.showCallToast("Granted — starting your screen share");
				const r = this.#stageRequestResolve;
				this.#stageRequestResolve = null;
				r?.(true);
				break;
			}
			case "doodle.stage-deny": {
				if (msg.to !== this.localIdentity) break;
				dock.showCallToast("Your screen share request was denied");
				const r = this.#stageRequestResolve;
				this.#stageRequestResolve = null;
				r?.(false);
				break;
			}
			case "doodle.board": {
				// stage control: a peer opened/closed the whiteboard
				if (author === this.localIdentity) break; // own echo
				// A live screen share or MEDIA STREAM owns the stage — a
				// board CANNOT hijack it (the presenter's annotations or
				// stream would die with the stage swap). The opener's
				// client refuses anyway; this guards the race.
				const myId = callStore.lkRoom?.localParticipant.identity;
				const mediaPeer = getMediaShareStore()?.viewerState?.presenterIdentity;
				if (
					callStore.screenTrack ||
					getMediaShareStore()?.isPresenter ||
					(mediaPeer && myId && mediaPeer !== myId)
				) {
					break;
				}
				if (msg.open) {
					// defer to the first starter: if mine is somehow open
					// too, drop MY track and keep theirs (single stage).
					if (this.boardOpen && this.boardOwner === this.localIdentity) {
									this.boardOpen = false;
					}
					this.boardRemoteOpen = true;
					this.boardOwner = author;
				} else {
					this.boardRemoteOpen = false;
					this.boardOwner = null;
				}
				break;
			}
			case "doodle.clear": {
				this.strokes = [];
				this.structureEpoch += 1;
				break;
			}
		}
		this.revision += 1;
	}

	private findById(id: string): DoodleStroke | undefined {
		// recent strokes are most likely touched — search from the end
		for (let i = this.strokes.length - 1; i >= 0; i -= 1) {
			if (this.strokes[i].id === id) return this.strokes[i];
		}
		return undefined;
	}

	private evictOldest(): void {
		const overflow = this.strokes.length - DOODLE_MAX_STROKES;
		if (overflow > 0) this.strokes.splice(0, overflow);
	}

	// ── input API (DoodleCanvas) ─────────────────────────────────────────

	/**
	 * Start a stroke at NORMALIZED (x, y) — 0..1 relative to the canvas
	 * box so every client scales to its own surface. Publishes
	 * `stroke.begin` and echoes locally; returns the stroke id to feed
	 * the point batches. The current fill mode rides along for shapes.
	 */
	beginStroke(x: number, y: number): string {
		const id = newStrokeId();
		const msg = strokeBeginMessage(id, this.color, this.width, this.tool, x, y, this.fill);
		this.publish(msg);
		this.applyMessage(msg, this.localIdentity);
		return id;
	}

	/** Append a batch of NORMALIZED points (~every animation frame). */
	strokePoints(id: string, points: DoodlePoint[]): void {
		if (points.length === 0) return;
		const msg = strokePointsMessage(id, points);
		this.publish(msg);
		this.applyMessage(msg, this.localIdentity);
	}

	/** Finish a stroke — publishes `stroke.end` (triggers a clean restroke).
	 * CONNECTORS pass the shapes their ends snapped to (stroke ids). */
	endStroke(id: string, anchorA?: string, anchorB?: string): void {
		const msg = strokeEndMessage(id, anchorA, anchorB);
		this.publish(msg);
		this.applyMessage(msg, this.localIdentity);
	}

	/** SELECT-move: REPLACE a stroke's points (published + local echo). */
	updateStrokePoints(id: string, points: DoodlePoint[]): void {
		const msg = strokeUpdateMessage(id, points);
		this.publish(msg);
		this.applyMessage(msg, this.localIdentity);
	}

	/** Remove ANY stroke by id (select+Delete; undo is the same wire
	 * payload scoped to the caller's last stroke). */
	deleteStroke(id: string): void {
		if (!this.findById(id)) return;
		const msg = undoMessage(id);
		this.publish(msg);
		this.applyMessage(msg, this.localIdentity);
	}

	/** Remove THIS user's last stroke and broadcast the undo. */
	undo(): void {
		const me = this.localIdentity;
		for (let i = this.strokes.length - 1; i >= 0; i -= 1) {
			if (this.strokes[i].author === me) {
				const msg = undoMessage(this.strokes[i].id);
				this.publish(msg);
				this.applyMessage(msg, this.localIdentity);
				return;
			}
		}
	}

	/** Attach a LABEL to a text-bearing shape (arrow-text / rect-text) —
	 * the author answers a native prompt when the drag ends. */
	setStrokeText(id: string, text: string): void {
		const clean = text.trim().slice(0, 240);
		if (!clean) return;
		const msg: DoodleMessage = { v: 1, kind: "doodle.text", id, text: clean };
		this.publish(msg);
		this.applyMessage(msg, this.localIdentity);
	}

	/**
	 * INSERT AN IMAGE (2026-10-31): publish the chunked payload, then
	 * echo the finished stroke locally — peers reassemble from chunks.
	 */
	insertImage(src: string, points: DoodlePoint[]): void {
		const id = newStrokeId();
		const [x, y] = points[0];
		const [x2, y2] = points[points.length - 1];
		for (const msg of imageInsertMessages(id, src, x, y, x2 - x, y2 - y)) this.publish(msg);
		this.strokes.push({
			id,
			author: this.localIdentity,
			color: "#ffffff",
			width: 2,
			tool: "image",
			points: [[x, y], [x2, y2]] as DoodlePoint[],
			done: true,
			src,
		});
		this.evictOldest();
		this.structureEpoch += 1;
		this.revision += 1;
	}

	/** Whiteboard paper color (board surface only) — broadcast + echo. */
	setBgColor(color: string): void {
		this.publish(bgColorMessage(color));
		this.bgColor = color;
		this.revision += 1;
	}

	/** SELECT-tool recolor of the selected stroke (publish + echo). */
	setColorOfSelected(color: string): void {
		if (!this.selectedId) return;
		this.publish(restyleMessage(this.selectedId, color));
		this.applyMessage(restyleMessage(this.selectedId, color), this.localIdentity);
	}

	/** Remove EVERY stroke (toolbar asks for confirmation first). */
	clearAll(): void {
		const msg = clearMessage();
		this.publish(msg);
		this.applyMessage(msg, this.localIdentity);
	}

	/** REMOVE DOODLES FROM THE STAGE (2026-10-27): broadcast a wipe and
	 * clear locally — called when the screen share ends so annotations
	 * don't linger on the next share. */
	clearOverlay(): void {
		if (this.strokes.length === 0) return;
		this.clearAll();
	}

	// ── lifecycle ────────────────────────────────────────────────────────

	/** Wipe everything — call teardown / new call (see the $effect.root). */
	reset(): void {
		untrack(() => {
			this.strokes = [];
			this.remoteDrawing = {};
			this.overlayEnabled = false;
			this.boardOpen = false;
			this.boardError = "";
			this.boardOwner = null;
			this.boardRemoteOpen = false;
			this.selectedId = null;
			this.fill = "none";
			this.bgColor = "auto";
			this.imageBufs.clear();
			this.unwire();
			this.revision += 1;
			this.structureEpoch += 1;
		});
	}

	// ── board = published stage content ───────────────────────────────

	/** Open the whiteboard AS the stage: a hidden 1920×1080 canvas is
	 * painted with the stroke set and PUBLISHED (ScreenShare source, name
	 * sf-board) so every participant sees it exactly where the video
	 * shows — and anyone can draw via the data channel (all strokes land
	 * on this canvas). Refuses while a screen share / media stream owns
	 * the stage. */
	async openBoard(): Promise<void> {
		const room = callStore.lkRoom;
		if (!callStore.active || !room) {
			this.boardError = "Join a call first — the whiteboard rides the call room";
			return;
		}
		// STAGE RACE GUARD: only one controller — someone already runs it.
		if (this.boardRemoteOpen && this.boardOwner !== this.localIdentity) {
			this.boardError = "The whiteboard is already running — check the stage";
			return;
		}
		// MODE AGNOSTIC (2026-10-28): the DATA-ONLY board publishes no
		// track — it works in voice calls and meetings alike (the old
		// meeting-only guard blocked every lobby call).
		// SELF screen share (2026-10-29 user rule): annotation is ALREADY
		// built into the share (✏️) — opening the board is refused with a
		// TOAST, never a silent stage swap.
		if (callStore.screenSharing) {
			const selfMsg = "Stop screen sharing first — ✏️ already annotates your share";
			dock.showCallToast(selfMsg);
			this.boardError = selfMsg;
			return;
		}
		// A REMOTE presenter owns the stage: annotations ride their share,
		// and a board would kill them — refuse with a clear reason.
		if (callStore.screenTrack && !callStore.screenSharing) {
			const remoteMsg = `${callStore.screenSharerName || "Someone"} is presenting — use ✏️ to annotate their screen`;
			dock.showCallToast(remoteMsg);
			this.boardError = remoteMsg;
			return;
		}
		{
			const { mediaShareStore } = await import("./media-share.svelte");
			const peer = mediaShareStore.viewerState?.presenterIdentity;
			const myId = callStore.lkRoom?.localParticipant.identity;
			if (peer && myId && peer !== myId) {
				this.boardError = `${mediaShareStore.viewerState?.name || "Someone"} is streaming media — the stage is theirs`;
				return;
			}
		}
		{
			const { mediaShareStore } = await import("./media-share.svelte");
			if (mediaShareStore.isPresenter) {
				await mediaShareStore.stop();
			}
		}
		this.boardError = "";
		// DATA-ONLY: no capture, no track — everyone renders the objects
		// locally (this.openBoard keeps the stage-slot guards above).
		this.boardOpen = true;
		this.boardOwner = this.localIdentity;
		this.boardRemoteOpen = true;
		// tell the room WHO controls it (nobody else gets a close button)
		this.publishBoardState(true);
		void import("./meeting-thread.svelte").then(({ refreshStageLine }) => refreshStageLine());
	}

	/** Tell the room the board opened/closed (stage-control broadcast). */
	private publishBoardState(open: boolean): void {
		this.publish({ v: 1, kind: "doodle.board", open });
	}

	/** Close the whiteboard and take its track off the stage.
	 * ONLY the controller may end it (the stage-race rule). */
	async closeBoard(): Promise<void> {
		if (this.boardOpen && !this.canControlBoard) return;
		this.boardOpen = false;
		this.boardError = "";
		if (this.boardOwner === this.localIdentity) {
			this.publishBoardState(false);
			void import("./meeting-thread.svelte").then(({ refreshStageLine }) => refreshStageLine());
		}
		this.boardOwner = null;
		this.boardRemoteOpen = false;
	}

	async toggleBoard(): Promise<void> {
		if (this.boardOpen) await this.closeBoard();
		else await this.openBoard();
	}

}

export const doodleStore = new DoodleStore();

// Probe/e2e handle (same pattern as __callStoreDebug).
if (browser) (window as unknown as { __doodleDebug?: DoodleStore }).__doodleDebug = doodleStore;

if (browser) {
	// Subscribe to the call lifecycle: every `active` flip (teardown OR a
	// fresh join) wipes the board — doodles are ephemeral per call. A
	// module-level root keeps this alive outside any component.
	$effect.root(() => {
		// DRAW TOGETHER (2026-10-27): while a board is live EVERYONE's
		// overlay is armed — a viewer draws on the stage video straight
		// away, no dock-button hunting. A manual disarm sticks until the
		// board state itself changes (the write is untracked).
		$effect(() => {
			const live = doodleStore.boardOpen || doodleStore.boardRemoteOpen;
			untrack(() => {
				doodleStore.overlayEnabled = live;
			});
		});
	});

$effect.root(() => {
		$effect(() => {
			// ⚠️ THE ONLY tracked read is `callStore.active`. reset() itself
			// WRITES revision/structureEpoch via `+=` — a read-modify-write
			// that would silently add them as dependencies and re-wipe the
			// board on the FIRST stroke (the "annotate does nothing" bug,
			// 2026-10-26) — so the wipe + rewire are UNTRACKED.
			const activeNow = callStore.active;
			untrack(() => {
				doodleStore.reset();
				if (activeNow) doodleStore.ensureWired();
			});
		});
	});

	$effect.root(() => {
		// DATA-ONLY board: a late joiner sees the open broadcast but has an
		// empty stroke set → ask the owner for a snapshot. Re-fires when
		// the set changes; the snapshot landing makes `need` false.
		$effect(() => {
			const need =
				doodleStore.boardRemoteOpen &&
				!doodleStore.boardOpen &&
				doodleStore.strokes.length === 0;
			if (!need) return;
			const t = window.setTimeout(() => doodleStore.requestSyncPublic(), 600);
			return () => window.clearTimeout(t);
		});
	});
}
