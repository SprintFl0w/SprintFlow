/**
 * in-call.svelte.ts — hand raise + emoji reactions (Education Edition
 * Phase 1). Both features ride IN-ROOM LiveKit transports only — they
 * live and die with the call, exactly like the doodles store:
 *
 * - HAND RAISE rides PARTICIPANT METADATA: `localParticipant.setMetadata`
 *   broadcasts `ParticipantMetadataChanged` to everyone in-room, is
 *   included in the participant objects late joiners receive, and dies
 *   with the room — NO server component. If the join token lacks
 *   `canUpdateOwnMetadata` (older deployments mint tokens without it),
 *   setMetadata rejects and we degrade to the `sf-incall` data channel
 *   (same ephemeral lifecycle, minus the late-joiner seed).
 * - REACTIONS ride the DATA CHANNEL exactly like doodles: reliable,
 *   destination everyone, topic `sf-incall`. Fire-and-forget — nothing
 *   persisted, no state beyond the burst animation.
 *
 * Svelte 5 rules honored: `$state` fields declared before any effect;
 * peer hands in a plain Record (Set mutations don't trigger); one class
 * store in a `.svelte.ts` module; the call-lifecycle wiring uses the
 * same `$effect.root` + `untrack` shape as `doodles.svelte.ts`.
 */
import { RoomEvent, type LocalParticipant, type RemoteParticipant, type Room } from "livekit-client";
import { browser } from "$app/environment";
import { untrack } from "svelte";
import { callStore } from "$lib/services/calls.svelte";

const IN_CALL_DATA_TOPIC = "sf-incall";
/** A burst lives ~2s (matches the CSS animation), then sweeps itself. */
const BURST_TTL_MS = 2_100;
const SWEEP_INTERVAL_MS = 400;

const encoder = new TextEncoder();

export interface HandState {
	/** Epoch ms when the hand went up (display/ordering only). */
	at: number;
}

export interface ReactionBurst {
	/** Stable key for the {#each}. */
	id: number;
	emoji: string;
	/** LiveKit identity of the sender. */
	from: string;
	/** Display name (best effort — for tooltips). */
	name: string;
	/** Horizontal lane 0-100% — pseudo-random per burst. */
	lane: number;
	/** Epoch ms — drives the sweep. */
	at: number;
}

interface HandMetadata {
	hand?: boolean;
	at?: number;
	// the join-token metadata (user_id/mode/avatar_url) is PRESERVED —
	// setMetadata REPLACES the whole string, so we merge.
	[key: string]: unknown;
}

function parseHandMetadata(md: string | undefined | null): HandMetadata | null {
	if (!md) return null;
	try {
		const parsed = JSON.parse(md) as HandMetadata;
		return parsed && typeof parsed === "object" ? parsed : null;
	} catch {
		return null; // token metadata (user_id/…) or garbage — no hand key
	}
}

export class InCallStore {
	/** MY hand (optimistic, then confirmed by the metadata echo event). */
	handRaised = $state(false);
	/** Peers' hands: identity → {at}. Plain Record — Set mutations don't
	 * trigger reactivity. */
	peerHands = $state<Record<string, HandState>>({});
	/** Live reaction bursts — rendered by CallDock's floating overlay and
	 * swept after BURST_TTL_MS. Nothing persisted. */
	bursts = $state<ReactionBurst[]>([]);

	private wiredRoom: Room | null = null;
	private burstSeq = 0;
	private sweepTimer: ReturnType<typeof setInterval> | null = null;

	/** Bind to the live room (same seam as doodles: `callStore.lkRoom`).
	 * Idempotent — a new call means a new Room and re-wires. */
	ensureWired(): void {
		const room = callStore.lkRoom;
		if (!room || this.wiredRoom === room) return;
		this.unwire();
		// Defensive: probe/e2e fakes may omit the emitter — an in-call
		// ephemeral must never take the call down with it.
		if (typeof room.on === "function") {
			room.on(RoomEvent.ParticipantMetadataChanged, this.handleMetadataChanged);
			room.on(RoomEvent.DataReceived, this.handleDataReceived);
			room.on(RoomEvent.ParticipantDisconnected, this.handleParticipantLeft);
		}
		this.wiredRoom = room;
		this.scanHands(room);
		if (browser && this.sweepTimer === null) {
			this.sweepTimer = setInterval(() => this.sweepBursts(), SWEEP_INTERVAL_MS);
		}
	}

	/** Detach listeners (call switch / teardown). */
	unwire(): void {
		const room = this.wiredRoom;
		if (room && typeof room.off === "function") {
			room.off(RoomEvent.ParticipantMetadataChanged, this.handleMetadataChanged);
			room.off(RoomEvent.DataReceived, this.handleDataReceived);
			room.off(RoomEvent.ParticipantDisconnected, this.handleParticipantLeft);
		}
		this.wiredRoom = null;
		if (this.sweepTimer !== null) {
			clearInterval(this.sweepTimer);
			this.sweepTimer = null;
		}
	}

	/** Raise/lower MY hand. Metadata is the primary transport; a token
	 * without `canUpdateOwnMetadata` degrades to the data channel. */
	async setHand(raised: boolean): Promise<void> {
		this.handRaised = raised; // optimistic — UI never waits on the wire
		const at = Date.now();
		const room = callStore.lkRoom;
		if (!room) return;
		try {
			// setMetadata REPLACES the whole metadata string — merge over the
			// join-token payload (user_id/mode/avatar_url must survive).
			const current = parseHandMetadata(room.localParticipant.metadata) ?? {};
			await room.localParticipant.setMetadata(JSON.stringify({ ...current, hand: raised, at }));
		} catch {
			// No canUpdateOwnMetadata grant → broadcast over the data channel
			// instead. Same ephemeral lifecycle; late joiners just don't see
			// the seed (documented deviation, fixable with a one-line token
			// grant in the backend minting).
			this.publishMessage({ kind: "hand", raised, at });
		}
	}

	/** Fire-and-forget emoji reaction: a burst for ME now + a data packet
	 * for the room. Nothing stored anywhere. */
	sendReaction(emoji: string): void {
		const room = callStore.lkRoom;
		const identity = room?.localParticipant.identity ?? "local";
		const name = this.displayNameFor(identity) ?? "someone";
		this.addBurst(emoji, identity, name);
		this.publishMessage({ kind: "reaction", emoji, from: identity, name });
	}

	private publishMessage(msg: Record<string, unknown>): void {
		this.ensureWired();
		const room = callStore.lkRoom;
		if (!room) return; // off-call — nothing to broadcast to
		try {
			void room.localParticipant
				.publishData(encoder.encode(JSON.stringify(msg)), {
					reliable: true,
					topic: IN_CALL_DATA_TOPIC,
				})
				.catch(() => {
					/* room reconnecting — fire-and-forget, never retried */
				});
		} catch {
			/* never let a reaction break a call */
		}
	}

	private handleDataReceived = (
		payload: Uint8Array,
		participant?: RemoteParticipant,
		_kind?: unknown,
		topic?: string,
	): void => {
		if (topic !== IN_CALL_DATA_TOPIC) return;
		// LiveKit does not echo to the sender — and we already bursted
		// locally in sendReaction.
		if (participant && participant.identity === callStore.lkRoom?.localParticipant.identity) return;
		let msg: Record<string, unknown>;
		try {
			msg = JSON.parse(new TextDecoder().decode(payload)) as Record<string, unknown>;
		} catch {
			return;
		}
		const from = typeof msg.from === "string" ? msg.from : participant?.identity ?? "unknown";
		if (msg.kind === "reaction" && typeof msg.emoji === "string") {
			this.addBurst(msg.emoji, from, typeof msg.name === "string" ? msg.name : "someone");
			return;
		}
		if (msg.kind === "hand") {
			const next = { ...this.peerHands };
			if (msg.raised === true) next[from] = { at: typeof msg.at === "number" ? msg.at : Date.now() };
			else delete next[from];
			this.peerHands = next;
		}
	};

	/** Metadata is the source of truth for hands — local AND remote (the
	 * room re-emits the local participant's own metadata change).
	 * ⚠️ livekit-client 1.13 emits the PREVIOUS metadata as the event
	 * payload (see `_setMetadata` → `emit(ParticipantEvent.
	 * ParticipantMetadataChanged, prevMetadata)`), so parsing the payload
	 * inverts every transition (chip appears on LOWER). Treat the event as
	 * a change signal and read `participant.metadata` — the live current
	 * value — instead; correct on every SDK version. */
	private handleMetadataChanged = (
		_payload: string | undefined,
		participant: RemoteParticipant | LocalParticipant,
	): void => {
		const parsed = parseHandMetadata(participant.metadata);
		if (!parsed || typeof parsed.hand !== "boolean") return;
		const at = typeof parsed.at === "number" ? parsed.at : Date.now();
		if (participant.isLocal) {
			this.handRaised = parsed.hand;
			return;
		}
		const identity = participant.identity;
		const next = { ...this.peerHands };
		if (parsed.hand) next[identity] = { at };
		else delete next[identity];
		this.peerHands = next;
	};

	private handleParticipantLeft = (participant: RemoteParticipant): void => {
		if (participant.identity in this.peerHands) {
			const next = { ...this.peerHands };
			delete next[participant.identity];
			this.peerHands = next;
		}
	};

	/** Seed from the participant objects the room already holds — late
	 * joiners receive every existing participant's metadata at join. */
	private scanHands(room: Room): void {
		const self = parseHandMetadata(room.localParticipant?.metadata);
		if (self && typeof self.hand === "boolean") this.handRaised = self.hand;
		const next: Record<string, HandState> = {};
		for (const p of (room.remoteParticipants ?? new Map()).values()) {
			const parsed = parseHandMetadata(p.metadata);
			if (parsed?.hand === true) next[p.identity] = { at: typeof parsed.at === "number" ? parsed.at : Date.now() };
		}
		this.peerHands = next;
	}

	private addBurst(emoji: string, from: string, name: string): void {
		this.burstSeq += 1;
		const lane = 10 + ((this.burstSeq * 37) % 81); // 10-90%, deterministic per seq
		this.bursts = [...this.bursts, { id: this.burstSeq, emoji, from, name, lane, at: Date.now() }];
	}

	private sweepBursts(): void {
		if (this.bursts.length === 0) return;
		const cutoff = Date.now() - BURST_TTL_MS;
		const alive = this.bursts.filter((b) => b.at > cutoff);
		if (alive.length !== this.bursts.length) this.bursts = alive;
	}

	private displayNameFor(identity: string): string | null {
		const p = callStore.participants.find((c) => c.identity === identity);
		return p?.name ?? null;
	}

	/** Call teardown / fresh join — everything about the LAST call dies. */
	reset(): void {
		this.handRaised = false;
		this.peerHands = {};
		this.bursts = [];
	}
}

export const inCallStore = new InCallStore();

// Probe/e2e handle (same pattern as __doodleDebug / __callStoreDebug).
if (browser) (window as unknown as { __inCallDebug?: InCallStore }).__inCallDebug = inCallStore;

if (browser) {
	// Same lifecycle seam as doodles: every `callStore.active` flip wipes
	// the ephemeral state (reactions are fire-and-forget; hands die with
	// the room) and re-wires the new room. The ONLY tracked read is
	// `callStore.active` — reset() writes must stay untracked.
	$effect.root(() => {
		$effect(() => {
			const activeNow = callStore.active;
			untrack(() => {
				inCallStore.reset();
				if (activeNow) inCallStore.ensureWired();
			});
		});
	});
}
