/**
 * LiveKit media wiring for the call store — room connection, mic/camera/
 * screen-share toggles, screen-share quality, noise suppression, remote
 * track attach and teardown. Every function takes the `CallStore`
 * instance (type-only import); the `$state` fields live in
 * ./state.svelte.ts.
 */
import {
	Room,
	RoomEvent,
	Track,
	type LocalAudioTrack,
	type RemoteParticipant,
	type RemoteTrack,
	type RemoteTrackPublication,
	type ScreenShareCaptureOptions,
	type TrackPublishOptions,
} from "livekit-client";
import {
	startOutgoingRingtone,
	stopOutgoingRingtone,
	playConnectedBlip,
} from "$lib/utils/sound";
import { nameOf, metadataAvatar } from "./state.svelte";
import { stopRecording } from "./recording";
import { requireMediaPermission } from "$lib/services/native/permissions";
import type {
	CallMode,
	CallParticipant,
	LiveCall,
	TranscriptLine,
	CallStore,
} from "./state.svelte";

const SCREEN_SHARE_CAPTURE: ScreenShareCaptureOptions = {
	// allow up to 1440p capture (smaller surfaces keep their native
	// size — browsers never upscale). Safari 17 breaks with ANY explicit
	// resolution (low-res capture bug, webkit#263017) — the library skips
	// the constraint there, so do we.
	resolution: isSafari17() ? undefined : { width: 1920, height: 1080 },
	// content hint: keep detail/text sharp instead of smoothing motion
	contentHint: "detail",
};

const SCREEN_SHARE_PUBLISH: TrackPublishOptions = {
	// ⚠️ computeVideoEncodings() reads screenShareEncoding (NOT
	// videoEncoding) for screen tracks — videoEncoding is silently
	// ignored here. 6 Mbps @ 30fps ≈ 2.5× the default bitrate, double
	// the framerate; the derived simulcast low layer becomes 720p
	// @ ~1.5 Mbps for small dock tiles.
	screenShareEncoding: { maxBitrate: 6_000_000, maxFramerate: 40 },
};

/** Safari 17 cannot take any explicit capture resolution (the library
 * guards the same way before applying its own default). */
function isSafari17(): boolean {
	if (typeof navigator === "undefined") return false;
	const ua = navigator.userAgent;
	if (!ua.includes("Safari") || ua.includes("Chrome") || ua.includes("Chromium")) return false;
	return /Version\/17\./.test(ua);
}


/**
 * Best-effort LiveKit audio unlock.
 *
 * Safari may refuse autoplay until a real user gesture has occurred. Calling
 * this is always safe: when playback is already allowed it no-ops; when Safari
 * still blocks it LiveKit will emit AudioPlaybackStatusChanged and a later
 * pointer/key gesture can retry from the app layout.
 */
async function ensureRoomAudio(room: Room, reason: string): Promise<boolean> {
	try {
		if (room.canPlaybackAudio) return true;
		await room.startAudio();
		const ok = room.canPlaybackAudio;
		if (!ok) {
			console.warn(`[calls] LiveKit audio still blocked after ${reason}`);
		}
		return ok;
	} catch (e) {
		console.warn(`[calls] LiveKit startAudio blocked during ${reason}:`, e);
		return false;
	}
}

/**
 * Keep remote audio elements present in the DOM without `display:none`.
 *
 * Safari/WebKit can be stricter with autoplay for media elements removed from
 * rendering. A 1px invisible element remains renderable while staying out of
 * the UI.
 */
function prepareRemoteAudioElement(el: HTMLMediaElement): void {
	el.autoplay = true;
	el.muted = false;
	el.volume = 1;
	el.setAttribute("playsinline", "");
	Object.assign(el.style, {
		position: "fixed",
		width: "1px",
		height: "1px",
		opacity: "0",
		pointerEvents: "none",
		left: "-9999px",
		top: "0",
	});
}

// ── AI noise suppression (DeepFilterNet3) ─────────────────────────────
// mezonai/mezon-noise-suppression (npm: deepfilternet3-noise-filter) — a
// LiveKit TrackProcessor that filters the LOCAL microphone through a
// DeepFilterNet3 WASM model before it is published. The worklet code is
// bundled; the ~24MB WASM + ONNX model load at runtime from
// `NOISE_SUPPRESSION_ASSET_URL` (self-hosted copy of cdn.mezon.ai's
// deepfilternet3 bucket — the CDN itself only sends CORS headers to
// mezon.ai, so SprintFlow serves its own under frontend/static/ns-assets).
const NOISE_SUPPRESSION_KEY = "sprintflow.ui.callsNoiseSuppression";
/** DeepFilterNet3 attenuation limit (0–100): strong cleanup without the
 * "underwater" artifacts of maxing the model out. */
const NOISE_SUPPRESSION_LEVEL = 80;
/** Override with VITE_NOISE_SUPPRESSION_CDN_URL to serve the assets from
 * another origin — the loader appends `v3/pkg/df_bg.wasm` +
 * `v3/models/DeepFilterNet3_onnx.tar.gz` to this base. */
const NOISE_SUPPRESSION_ASSET_URL: string =
	import.meta.env.VITE_NOISE_SUPPRESSION_CDN_URL || "/ns-assets";

export function persistedNoiseSuppression(): boolean {
	try {
		return typeof localStorage !== "undefined" && localStorage.getItem(NOISE_SUPPRESSION_KEY) === "1";
	} catch {
		return false;
	}
}

function persistNoiseSuppression(on: boolean): void {
	try {
		localStorage.setItem(NOISE_SUPPRESSION_KEY, on ? "1" : "0");
	} catch {
		/* private mode — session-only preference */
	}
}
export async function join(store: CallStore, session: { wsUrl: string; token: string; room: string; mode: CallMode; topicId?: string | null; streamId?: string | null; transcriptionEnabled?: boolean; transcriptionLanguage?: string; meetingMessageId?: string | null }): Promise<void> {
		// stamped BEFORE the teardown below: the leave() → disconnect await
		// is an event-loop gap where `active`/`connecting` are both false —
		// cue suppression must already be armed when it opens
		store.lastJoinAt = Date.now();
		if (store._room) await store.leave();
		// The user answered — every call notification stops for them:
		// incoming rings, raid rings and the raid banner.
		store.clearIncomingRing();
		store.dismissRaid();
		startOutgoingRingtone();
		store.connecting = true;
		store.error = "";
		store.mode = session.mode;
		store.room = session.room;
		// the user clicked to join — this call is no longer "ongoing
		// elsewhere" for them: stop the bell ring and sidebar blink.
		// ⚠️ liveCalls ONLY — the superuser all-view list KEEPS the room
		// so the dock can flag it "You're here" (markEnded would drop it).
		store.currentRoomName = session.room;
		const nextLive = { ...store.liveCalls };
		delete nextLive[session.room];
		store.liveCalls = nextLive;
		store.topicId = session.topicId ?? null;
		store.streamId = session.streamId ?? null;
		// Meeting thread anchor (2026-11 meeting overhaul): the "meeting
		// started" message id in this place's channel — the maximized
		// compose replies to it by default. Null for pre-feature calls
		// (the compose then sends plain messages). The stage's speaker
		// tracker starts fresh with the room too.
		store.meetingMessageId = session.meetingMessageId ?? null;
		store.activeSpeakerIdentity = null;
		store.resetTranscript();
		// transcription OPT-IN state from the authoritative join response
		store.transcriptionEnabled = session.transcriptionEnabled === true;
		// and the place's transcription language (dialog persistence lives
		// server-side; '' = default whisper-large-v3/English)
		store.transcriptionLanguage = session.transcriptionLanguage ?? "";
		try {
			const room = new Room({ adaptiveStream: true, dynacast: true });
			store._room = room;
			store.wireEvents(room);

			// Call join normally starts from an explicit user click. Try to unlock
			// LiveKit audio immediately while Safari still considers us inside
			// that gesture. A gestureless invite-link join may still be blocked;
			// the layout-level unlock hook retries on the next interaction.
			void ensureRoomAudio(room, "join gesture");
			// surface dead rooms / unreachable media servers instead of
			// spinning in "connecting" forever
			await Promise.race([
				room.connect(session.wsUrl, session.token),
				new Promise<never>((_, reject) =>
					setTimeout(() => reject(new Error("Could not reach the call server — try again")), 12_000),
				),
			]);

			// Chromium usually autoplays remote LiveKit audio. Safari may not,
			// even after a successful media connection, so retry after connect.
			void ensureRoomAudio(room, "room connect");

			// voice mode publishes the microphone immediately; meeting mode
			// too (camera/screen share stay opt-in toggles)
			await requireMediaPermission("microphone");
			await room.localParticipant.setMicrophoneEnabled(true);
			store.micMuted = false;
			store.cameraOn = false;
			store.screenSharing = false;
			store.startedAt = Date.now();
			store.syncParticipants();
			store.active = true;
			stopOutgoingRingtone();
			void playConnectedBlip();
			// preference ON → filter the fresh mic track (non-blocking)
			store.applyNoiseSuppressionForCall();
		} catch (e: any) {
			console.error("[calls] join failed:", e?.name, e?.message);
			store.error = e?.message || "Could not join the call";
			store.teardown();
		} finally {
			store.connecting = false;
		}
	}

	/** Leave the call and release media. */
export async function leave(store: CallStore): Promise<void> {
		const room = store._room;
		store.teardown();
		if (room) {
			try {
				await room.disconnect();
			} catch {
				/* already gone */
			}
		}
	}

export async function toggleMic(store: CallStore): Promise<void> {
		if (!store._room) return;
		// flip to the OPPOSITE of the current state (the old double inversion
		// re-enabled an enabled mic — the button could never mute)
		const mute = !store.micMuted;
		try {
			if (!mute) await requireMediaPermission("microphone");
			await store._room.localParticipant.setMicrophoneEnabled(!mute);
			store.micMuted = mute;
			store.error = "";
		} catch (error) {
			store.error = error instanceof Error ? error.message : "Could not change microphone access";
		}
	}

export async function toggleCamera(store: CallStore): Promise<void> {
		if (!store._room || store.mode !== "meeting") return;
		const enabled = !store.cameraOn;
		try {
			if (enabled) await requireMediaPermission("camera");
			await store._room.localParticipant.setCameraEnabled(enabled);
			store.cameraOn = enabled;
			store.error = "";
		} catch (error) {
			store.error = error instanceof Error ? error.message : "Could not change camera access";
		}
	}

export async function toggleScreenShare(store: CallStore): Promise<void> {
		if (!store._room || store.mode !== "meeting") return;
		// ONE PRESENTER (2026-10-29 user rule): the share WINS — any live
		// board (mine or a peer's) closes, and MY media stream stops, when
		// the screen share starts. The board owner sees the share and ends
		// theirs via the same rule.
		{
			const { doodleStore, mediaShareStore } = await import("./doodles.svelte").then((m) => ({
				doodleStore: m.doodleStore,
				mediaShareStore: undefined,
			}));
			if (doodleStore.boardLive) {
				if (doodleStore.boardOpen) await doodleStore.closeBoard();
				else doodleStore.dropRemoteBoard();
			}
		}
		{
			const { mediaShareStore } = await import("./media-share.svelte");
			if (mediaShareStore.isPresenter) await mediaShareStore.stop();
		}
		// CONCURRENT SHARE (2026-10-29): someone else is presenting — the
		// stage hand-over needs their ALLOW (a native dialog on their end).
		if (store.screenTrack && !store.screenSharing) {
			const { doodleStore } = await import("./doodles.svelte");
			const myName =
				store.participants.find(
					(p) => p.identity === store.lkRoom?.localParticipant.identity,
				)?.name ?? "A participant";
			const granted = await doodleStore.requestStagePermission(myName);
			if (!granted) {
				store.error = "Your screen share was not allowed";
				return;
			}
		}
		const enabled = !store.screenSharing;
		// optimistic: flip immediately so the dock auto-maximizes the
		// instant the user clicks share (publishing takes a beat)
		store.screenSharing = enabled;
		try {
			// high-quality publish: sharp text, 30fps (see SCREEN_SHARE_* above)
			await store._room.localParticipant.setScreenShareEnabled(
				enabled,
				SCREEN_SHARE_CAPTURE,
				SCREEN_SHARE_PUBLISH,
			);
		} catch (e) {
			store.screenSharing = !enabled;
			throw e;
		}
		if (!enabled) store.maybeClearStage();
		// ANNOUNCE (2026-10-27): the thread learns the stage changed
		{
			const { refreshStageLine } = await import("./meeting-thread.svelte");
			void refreshStageLine();
		}
	}

	// ── noise suppression control ─────────────────────────────────────────

	/**
	 * Dock toggle: flip the noise-suppression preference, persist it, and
	 * apply it to the live mic track right away. On mount failure the
	 * preference flips back so the button never claims a filter that isn't
	 * running, and the dock's error box explains why.
	 */
export async function toggleNoiseSuppression(store: CallStore): Promise<void> {
		if (store.noiseSuppressionLoading) return;
		const next = !store.noiseSuppression;
		store.noiseSuppression = next;
		store.noiseSuppressionError = "";
		persistNoiseSuppression(next);
		try {
			await store.syncNoiseSuppression();
		} catch (e: any) {
			store.noiseSuppression = !next;
			persistNoiseSuppression(!next);
			store.noiseSuppressionActive = false;
			store.error = `Noise suppression unavailable: ${e?.message ?? "failed to load"}`;
		}
	}

	/**
	 * Apply the persisted preference to a fresh call (join / transcription
	 * rejoin). Fire-and-forget on purpose: the first enable downloads the
	 * WASM + model (~24MB, cached afterwards) and must never delay the
	 * join itself — the dock toggle shows the loading state instead.
	 */
export function applyNoiseSuppressionForCall(store: CallStore): void {
		if (!store.noiseSuppression) return;
		void store.syncNoiseSuppression().catch((e: any) => {
			store.noiseSuppression = false;
			persistNoiseSuppression(false);
			store.noiseSuppressionActive = false;
			store.error = `Noise suppression unavailable: ${e?.message ?? "failed to load"}`;
		});
	}

	/**
	 * Bring the LIVE mic track in line with the preference: mount the
	 * DeepFilterNet3 processor when ON, tear it back down when OFF.
	 * Idempotent and re-entrant — concurrent runs collapse into the newest
	 * one (sequence guard), and an already-mounted processor is reused.
	 */
export async function syncNoiseSuppression(store: CallStore): Promise<void> {
		const seq = ++store.nsSeq;
		const room = store._room;
		if (!room) {
			store.noiseSuppressionActive = false;
			return; // not on a call — preference applies at the next join
		}
		const publication = room.localParticipant.getTrackPublication(Track.Source.Microphone);
		const track = publication?.track as LocalAudioTrack | undefined;
		if (!track) {
			store.noiseSuppressionActive = false;
			return; // mic not captured yet — retried from LocalTrackPublished
		}

		// ── OFF: drop the processor — LiveKit swaps the sender back to the
		// raw mic track and destroys the worklet graph (frees its AudioContext) ──
		if (!store.noiseSuppression) {
			if (track.getProcessor()) {
				try {
					await track.stopProcessor(false);
				} catch (e) {
					console.warn("[calls] noise suppression teardown failed:", e);
				}
			}
			store.nsProcessor = null;
			store.nsMountedTrack = null;
			store.noiseSuppressionActive = false;
			return;
		}

		// ── ON: mount the processor (skip when one is live on THIS track) ──
		if (track.getProcessor() && store.nsMountedTrack === track) {
			store.noiseSuppressionActive = true;
			return;
		}
		store.noiseSuppressionLoading = true;
		try {
			const { DeepFilterNoiseFilterProcessor } = await import("deepfilternet3-noise-filter");
			if (seq !== store.nsSeq) return; // superseded while downloading
			if (!DeepFilterNoiseFilterProcessor.isSupported()) {
				throw new Error("this browser has no WebAssembly audio support");
			}
			const processor = new DeepFilterNoiseFilterProcessor({
				sampleRate: 48000,
				noiseReductionLevel: NOISE_SUPPRESSION_LEVEL,
				enabled: true,
				assetConfig: { cdnUrl: NOISE_SUPPRESSION_ASSET_URL },
			});
			// LiveKit replaceTrack()s the published sender to the processor's
			// filtered output. The raw mic stays the mute/unmute target, so
			// mic control keeps working unchanged.
			await track.setProcessor(processor);
			if (seq !== store.nsSeq) {
				// a newer sync won (quick off→on) — drop this stale mount
				await processor.destroy().catch(() => {});
				return;
			}
			// A suspended context streams SILENCE (autoplay policy). The dock
			// toggle is a click, so this normally no-ops; the resume retry
			// covers the gestureless auto-join via a ?call= invite link.
			const ctx = processor.audioContext;
			if (ctx) {
				const state: string = ctx.state;
				if (state !== "running") {
					try {
						await ctx.resume();
					} catch {
						/* stays suspended until a user gesture */
					}
					if (ctx.state !== "running") {
						console.warn("[calls] noise suppression AudioContext suspended — mic may be silent until the next interaction");
					}
				}
			}
			store.nsProcessor = processor;
			store.nsMountedTrack = track;
			store.noiseSuppressionActive = true;
			store.noiseSuppressionError = "";
		} catch (e: any) {
			console.error("[calls] noise suppression failed:", e?.name, e?.message);
			store.noiseSuppressionError = e?.message || "failed to load";
			throw e; // caller reverts the preference and surfaces the reason
		} finally {
			if (seq === store.nsSeq) store.noiseSuppressionLoading = false;
		}
	}

	/** Attach a video track to an element (stage/camera tiles). */
export function attachTrack(store: CallStore, track: RemoteTrack, element: HTMLMediaElement): void {
		const id = track.sid ?? String(track);
		const existing = store.attachedElements.get(id);
		if (existing && existing !== element) {
			track.detach(existing);
		}
		track.attach(element);
		store.attachedElements.set(id, element);
	}

export function detachTrack(store: CallStore, track: RemoteTrack): void {
		const id = track.sid ?? String(track);
		const el = store.attachedElements.get(id);
		if (el) {
			track.detach(el);
			store.attachedElements.delete(id);
		}
	}

	// ── internals ─────────────────────────────────────────────────────────

export function wireEvents(store: CallStore, room: Room): void {
		room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
			if (room.canPlaybackAudio) {
				console.debug("[calls] LiveKit audio playback available");
				return;
			}

			console.warn(
				"[calls] LiveKit audio playback blocked — Safari needs a user interaction before remote audio can play",
			);

			// Best effort only. If WebKit still rejects this, the global
			// pointer/key unlock hook in +layout.svelte retries from a real
			// user gesture.
			void ensureRoomAudio(room, "AudioPlaybackStatusChanged");
		});

		room.on(RoomEvent.ParticipantConnected, () => store.syncParticipants());
		room.on(RoomEvent.ParticipantDisconnected, (participant) => {
			const next = { ...store.cameraTracks };
			delete next[participant.identity];
			store.cameraTracks = next;
			store.syncParticipants();
		});
		room.on(((RoomEvent as unknown as Record<string, string>).TrackMutedChanged ?? "trackMuted") as RoomEvent, () => store.syncParticipants());
		room.on(RoomEvent.TrackUnpublished, () => {
			store.syncParticipants();
			store.maybeClearStage();
		});
		room.on(RoomEvent.TrackSubscribed, (track: RemoteTrack, pub: RemoteTrackPublication, participant: RemoteParticipant) => {
			if (track.kind === "audio") {
				// Attach remote audio straight into the DOM. Do NOT use
				// display:none here: Safari/WebKit may refuse autoplay for a
				// non-rendered media element.
				const el = track.attach();
				prepareRemoteAudioElement(el);
				document.body.appendChild(el);
				store.attachedElements.set(track.sid ?? String(track), el);

				// LiveKit's room-level audio gate and the media element's own
				// play() promise can fail independently in Safari. Try both and
				// keep the element attached so the next gesture can recover it.
				void ensureRoomAudio(room, "remote track subscribe");
				void el.play().catch((err) => {
					console.warn("[calls] Safari remote audio play() blocked:", err);
				});
			}
			if (pub.source === Track.Source.ScreenShare || pub.source === Track.Source.ScreenShareAudio) {
				if (pub.source === Track.Source.ScreenShare) {
					store.screenTrack = track;
					store.screenSharerName = nameOf(participant);
				}
			}
			if (pub.source === Track.Source.Camera) {
				store.cameraTracks = { ...store.cameraTracks, [participant.identity]: track };
			}
			store.syncParticipants();
		});
		room.on(RoomEvent.TrackUnsubscribed, (track: RemoteTrack, _pub: RemoteTrackPublication, participant: RemoteParticipant) => {
			if ((track as unknown as { source?: Track.Source }).source === Track.Source.Camera) {
				const next = { ...store.cameraTracks };
				delete next[participant.identity];
				store.cameraTracks = next;
			}
			if (track.kind === "audio") {
				const id = track.sid ?? String(track);
				const el = store.attachedElements.get(id);
				if (el) {
					track.detach(el);
					el.remove();
					store.attachedElements.delete(id);
				}
			}
			store.maybeClearStage();
			store.syncParticipants();
		});
		room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
			const speaking = new Set(speakers.map((s) => s.identity));
			for (const p of store.participants) {
				p.isSpeaking = speaking.has(p.identity);
			}
			// Active-speaker stage (maximized view): LiveKit orders the
			// array LOUDEST-first, so the first entry wins the stage; an
			// empty array (everyone paused) keeps the LAST speaker showing.
			const loudest = speakers[0]?.identity;
			if (loudest) store.activeSpeakerIdentity = loudest;
		});
		room.on(RoomEvent.LocalTrackPublished, (publication) => {
			// ⚠️ the event's first argument is the LocalTrackPublication, not
			// the media track (LiveKit Room events signature). Storing the
			// publication broke the SHARER's own stage/camera preview with
			// "track.attach is not a function" — only publication.track has
			// attach().
			const track = (publication.track ?? publication) as unknown as RemoteTrack;
			// LOCAL publications carry `source` on the publication itself
			const source = (publication as unknown as { source?: Track.Source }).source as Track.Source;
			if (source === Track.Source.ScreenShare) {
				store.screenSharing = true;
				// put the LOCAL share on stage too — the sharer sees what
				// everyone else sees (LocalTrack.attach works like remote)
				store.screenTrack = track;
				store.screenSharerName = `${nameOf(room.localParticipant)} (you)`;
			}
			if (source === Track.Source.Camera) {
				store.cameraOn = true;
				store.cameraTracks = { ...store.cameraTracks, [room.localParticipant.identity]: track };
			}
			if (source === Track.Source.Microphone && store.noiseSuppression) {
				// LiveKit (re)published a FRESH mic track mid-call (device
				// switch, track restart, join-time publish race) — attach the
				// filter to the new track too
				store.applyNoiseSuppressionForCall();
			}
		});
		room.on(RoomEvent.LocalTrackUnpublished, (pub) => {
			if (pub.source === Track.Source.ScreenShare) {
				store.screenSharing = false;
				store.maybeClearStage();
			}
			if (pub.source === Track.Source.Camera) {
				store.cameraOn = false;
				const next = { ...store.cameraTracks };
				delete next[room.localParticipant.identity];
				store.cameraTracks = next;
			}
		});
		room.on(RoomEvent.Disconnected, () => store.teardown());
	}

export function syncParticipants(store: CallStore): void {
		const room = store._room;
		if (!room) {
			store.participants = [];
			store.cameraTracks = {};
			return;
		}
		try {
			store.syncParticipantsInner(room);
		} catch (e) {
			console.error("[calls] syncParticipants failed:", e);
		}
	}

export function syncParticipantsInner(store: CallStore, room: Room): void {
		const list: CallParticipant[] = [];
		const local = room.localParticipant;
		list.push({
			identity: local.identity,
			name: `${nameOf(local)} (you)`,
			isSpeaking: local.isSpeaking,
			micMuted: local.getTrackPublication(Track.Source.Microphone)?.isMuted ?? true,
			cameraOn: !(local.getTrackPublication(Track.Source.Camera)?.isMuted ?? true),
			sharingScreen: local.getTrackPublication(Track.Source.ScreenShare)?.isSubscribed ?? false,
			isLocal: true,
			joinedAt: local.joinedAt?.getTime() ?? Date.now(),
			avatarUrl: metadataAvatar(local.metadata),
		});
		for (const p of room.remoteParticipants.values()) {
			list.push({
				identity: p.identity,
				name: nameOf(p),
				isSpeaking: p.isSpeaking,
				micMuted: p.getTrackPublication(Track.Source.Microphone)?.isMuted ?? true,
				cameraOn: p.getTrackPublication(Track.Source.Camera)?.isSubscribed ?? false,
				sharingScreen: p.getTrackPublication(Track.Source.ScreenShare)?.isSubscribed ?? false,
				isLocal: false,
				joinedAt: p.joinedAt?.getTime() ?? 0,
				avatarUrl: metadataAvatar(p.metadata),
			});
		}
		store.participants = list;
	}

	/**
	 * Whether THIS tab belongs to the meeting caller — the earliest-joined
	 * participant of the current room (ties broken by identity). Only the
	 * caller (and superusers) see the END MEETING button. Recomputed from
	 * the participant list, so the button appears when earlier joiners
	 * leave and disappears if someone earlier is present.
	 */
export function maybeClearStage(store: CallStore): void {
		if (!store._room) return;
		const anyShare =
			store._room.localParticipant.getTrackPublication(Track.Source.ScreenShare)?.isSubscribed ||
			[...store._room.remoteParticipants.values()].some(
				(p) => p.getTrackPublication(Track.Source.ScreenShare)?.isSubscribed,
			);
		if (!anyShare) {
			console.log("[calls] maybeClearStage clearing stage");
			if (store.screenTrack) store.detachTrack(store.screenTrack);
			store.screenTrack = null;
			store.screenSharerName = "";
			// REMOVE DOODLES FROM THE (ended) SHARE — annotations belong to
			// the stage they were drawn on; broadcast the wipe so every
			// viewer's overlay clears too (2026-10-27).
			void import("./doodles.svelte").then(({ doodleStore }) => doodleStore.clearOverlay());
		}
	}

export function teardown(store: CallStore): void {
		// an active recording stops NOW (tracks die with the room) — its
		// captured chunks still upload in the background via onstop
		stopRecording(store, true);
		for (const [id, el] of store.attachedElements) {
			el.remove();
		}
		store.attachedElements.clear();
		// the processor's worklet AudioContext survives the room — close it
		// (LiveKit's disconnect path also destroys it; double-destroy is
		// guarded inside the package)
		if (store.nsProcessor) {
			const proc = store.nsProcessor;
			store.nsProcessor = null;
			void proc.destroy().catch(() => {
				/* already torn down */
			});
		}
		store.nsSeq += 1; // invalidate any in-flight sync
		store.noiseSuppressionActive = false;
		store.noiseSuppressionLoading = false;
		store._room = null;
		store.active = false;
		store.connecting = false;
		store.participants = [];
		store.activeSpeakerIdentity = null;
		store.meetingMessageId = null;
		store.screenTrack = null;
		store.screenSharerName = "";
		store.screenSharing = false;
		store.cameraOn = false;
		store.micMuted = false;
		store.startedAt = 0;
		store.currentRoomName = null;
		stopOutgoingRingtone();
		store.clearIncomingRing();
	}
