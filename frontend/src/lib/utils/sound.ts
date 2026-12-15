import { derived, get, writable } from "svelte/store";
import { browser } from "$app/environment";

const SETTINGS_KEY = "sprintflow_settings";

/**
 * Settings shape — extend as preferences grow.
 *
 * `notifications_enabled` is the master switch for all audible alerts.
 * The per-type switches fine-tune which events ring; `desktop_notifications`
 * gates service-worker desktop popups (mentions/assignments).
 */
export interface UserSettings {
	notifications_enabled: boolean;
	sound_mention: boolean;
	sound_assignment: boolean;
	sound_message: boolean;
	/** General notifications (sprint started, stream added, status changes…). */
	sound_general: boolean;
	/** Direct messages — their own cue, distinct from stream messages. */
	sound_dm: boolean;
	/** In-app popup (bottom-right card) for mentions. */
	inapp_mentions: boolean;
	/** In-app popup for replies (someone >>ref-ed you). */
	inapp_replies: boolean;
	/** In-app popup for task assignments. */
	inapp_assignments: boolean;
	/** In-app popup for sprint lifecycle alerts (started/closing/closed). */
	inapp_sprint_alerts: boolean;
	/** In-app popup for new tasks landing on a sprint you follow. */
	inapp_new_tasks: boolean;
	/**
	 * Desktop (OS popup) notifications — the master switch for the OS
	 * surface. Deliberately INDEPENDENT of `notifications_enabled`: that
	 * switch governs audible alerts only; popups are their own axis
	 * (2026-10) so muting sounds can no longer silently kill popups.
	 */
	desktop_notifications: boolean;
	/** Desktop popups: new messages in subscribed streams. */
	desktop_messages: boolean;
	/** Desktop popups: direct messages. */
	desktop_dm: boolean;
	/** Desktop popups: incoming calls + raid calls. */
	desktop_calls: boolean;
	/** Show desktop popups even while the SprintFlow window is focused.
	 *  Off by default: while you are looking at the app the in-app bell +
	 *  sounds already cover it (the historical "sometimes notifications
	 *  don't fire" confusion — the idle gate was silent). */
	desktop_when_focused: boolean;
	/** Chosen cue per notification family (Zulip-style, 2026-10). "default"
	 *  keeps the family's own synthesized motif; any other value is an id
	 *  from NOTIFICATION_SOUNDS below — pick a louder one when the default
	 *  is too subtle over music/noise. */
	sound_pick_mention: string;
	sound_pick_assignment: string;
	sound_pick_message: string;
	sound_pick_dm: string;
	sound_pick_general: string;
	/** Sidebar wayfinding when a stream is opened (2026-10):
	 *  - "top": the active stream lifts to the top of the stream list and
	 *    the sidebar scrolls back to the top with it (classic jump-to-top);
	 *  - "inplace": the list keeps its order — the stream just expands where
	 *    it sits and the sidebar scrolls the active row into view instead. */
	sidebar_stream_open: "top" | "inplace";
	// ── Motion & media (2026-10) — animated avatars/uploads get noisy on
	// busy channels; these four knobs calm every animated surface down.
	/** Freeze animated avatars (gif/webp) to their first frame. */
	disable_animated_avatars: boolean;
	/** Freeze animated images in chat (static frame + play button) and
	 *  keep videos from playing until clicked. */
	disable_animated_content: boolean;
	/** After each animation loop, hold the still frame before repeating
	 *  (avatars AND chat gifs). ON by default: animated avatars play one
	 *  loop, then rest 25s before repeating. */
	animated_loop_pause: boolean;
	/** Seconds to hold still between loops (5–120). */
	animated_loop_pause_seconds: number;
}

const DEFAULT_SETTINGS: UserSettings = {
	notifications_enabled: true,
	sound_mention: true,
	sound_assignment: true,
	sound_message: true,
	sound_general: true,
	sound_dm: true,
	inapp_mentions: true,
	inapp_replies: true,
	inapp_assignments: true,
	inapp_sprint_alerts: true,
	inapp_new_tasks: false,
	desktop_notifications: true,
	desktop_messages: true,
	desktop_dm: true,
	desktop_calls: true,
	desktop_when_focused: false,
	sound_pick_mention: "default",
	sound_pick_assignment: "default",
	sound_pick_message: "default",
	sound_pick_dm: "default",
	sound_pick_general: "default",
	sidebar_stream_open: "top",
	disable_animated_avatars: false,
	disable_animated_content: false,
	animated_loop_pause: true,
	animated_loop_pause_seconds: 25,
};

// ── Notification sound catalog (2026-10) ─────────────────────────────
// Zulip-style choice: every notification family keeps its own DEFAULT
// motif (so mention ≠ assignment ≠ DM out of the box), but any family can
// be switched to a louder, more obvious cue from this catalog — the
// defaults are quiet two-note motifs that disappear under music; the
// catalog options are engineered to cut through (longer decays, more
// partials, higher gains, repeated hits). All still synthesized with the
// Web Audio API — no asset files.
// NOTE: declared BEFORE loadSettings()/settingsStore — loadSettings
// validates stored picks against this catalog at module init.

export type NotificationSoundFamily =
	| "mention"
	| "assignment"
	| "message"
	| "dm"
	| "general";

export interface SoundChoice {
	id: string;
	label: string;
	/** One-line character note shown under the picker. */
	note: string;
	/** Static motif — scheduleTone never mutates tone objects. */
	motif: ToneOptions[];
}

export const NOTIFICATION_SOUNDS: SoundChoice[] = [
	{
		id: "ding",
		label: "Ding",
		note: "One clean bright strike — impossible to mistake",
		motif: [
			{ freq: 1318, duration: 0.1, gain: 0.18, type: "triangle" },
			{ freq: 2637, duration: 0.34, gain: 0.05, type: "sine" },
		],
	},
	{
		id: "bell",
		label: "Bell",
		note: "Long two-partial ring that hangs in the air",
		motif: [
			{ freq: 880, duration: 1.0, gain: 0.16, type: "sine" },
			{ freq: 1318, duration: 0.7, gain: 0.08, type: "sine" },
			{ freq: 1760, at: 0.02, duration: 0.4, gain: 0.04, type: "sine" },
		],
	},
	{
		id: "chime",
		label: "Chime",
		note: "Soft three-note marimba rise — pleasant, still audible",
		motif: [
			{ freq: 1046, duration: 0.12, gain: 0.16, type: "sine" },
			{ freq: 1318, at: 0.13, duration: 0.12, gain: 0.16, type: "sine" },
			{ freq: 1568, at: 0.26, duration: 0.3, gain: 0.18, type: "sine" },
		],
	},
	{
		id: "double-ping",
		label: "Double ping",
		note: "Two quick bright pings — the classic messenger cue",
		motif: [
			{ freq: 987, duration: 0.1, gain: 0.17, type: "triangle" },
			{ freq: 1318, at: 0.12, duration: 0.16, gain: 0.17, type: "triangle" },
		],
	},
	{
		id: "triple-alert",
		label: "Triple alert",
		note: "Three fast urgent beeps — the loudest option",
		motif: [
			{ freq: 880, duration: 0.09, gain: 0.2, type: "square" },
			{ freq: 880, at: 0.13, duration: 0.09, gain: 0.2, type: "square" },
			{ freq: 880, at: 0.26, duration: 0.14, gain: 0.2, type: "square" },
		],
	},
	{
		id: "buzz",
		label: "Buzz",
		note: "Harsh double buzz — cuts straight through music",
		motif: [
			{ freq: 220, duration: 0.11, gain: 0.19, type: "sawtooth" },
			{ freq: 220, at: 0.15, duration: 0.18, gain: 0.19, type: "sawtooth" },
		],
	},
	{
		id: "knock",
		label: "Knock knock",
		note: "Low wooden double-knock — someone is at the door",
		motif: [
			{ freq: 392, duration: 0.08, gain: 0.2, type: "sine" },
			{ freq: 330, at: 0.12, duration: 0.12, gain: 0.2, type: "sine" },
		],
	},
];

const SOUND_PICK_KEYS = [
	"sound_pick_mention",
	"sound_pick_assignment",
	"sound_pick_message",
	"sound_pick_dm",
	"sound_pick_general",
] as const;
type SoundPickKey = (typeof SOUND_PICK_KEYS)[number];

/**
 * Load settings from localStorage, falling back to defaults.
 */
function loadSettings(): UserSettings {
	if (!browser) {
		return { ...DEFAULT_SETTINGS };
	}

	try {
		const raw = localStorage.getItem(SETTINGS_KEY);
		if (raw) {
			const merged = { ...DEFAULT_SETTINGS, ...JSON.parse(raw) };
			// enum prefs: a stale/hand-edited value falls back to the default
			if (merged.sidebar_stream_open !== "inplace") merged.sidebar_stream_open = "top";
			// sound picks: only "default" or a known catalog id survive
			for (const key of SOUND_PICK_KEYS) {
				const pick = merged[key];
				if (pick !== "default" && !NOTIFICATION_SOUNDS.some((s) => s.id === pick)) {
					merged[key] = "default";
				}
			}
			// loop-pause hold: clamp to the UI range (5–120s), default 25
			const secs = Number(merged.animated_loop_pause_seconds);
			if (!Number.isFinite(secs)) merged.animated_loop_pause_seconds = 25;
			else merged.animated_loop_pause_seconds = Math.min(120, Math.max(5, Math.round(secs)));
			return merged;
		}
	} catch {
		// Corrupt data — ignore and use defaults
	}

	return { ...DEFAULT_SETTINGS };
}

function saveSettings(settings: UserSettings) {
	if (!browser) return;
	try {
		localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
	} catch {
		// Storage full — silent fail
	}
}

/**
 * Writable store — all subscribers see the same settings.
 */
export const settingsStore = writable<UserSettings>(loadSettings());

/**
 * Convenience derived stores for the notification toggles.
 */
export const notificationsEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled,
);
export const soundMentionEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.sound_mention,
);
export const soundAssignmentEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.sound_assignment,
);
export const soundMessageEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.sound_message,
);
export const soundGeneralEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.sound_general,
);
export const soundDmEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.sound_dm,
);
/** In-app popups (bottom-right cards) for mentions & replies. */
export const soundRepliesInAppEnabled = derived(
	settingsStore,
	($s) => $s.inapp_mentions || $s.inapp_replies,
);
export const inappMentionsEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.inapp_mentions,
);
export const inappAssignmentsEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.inapp_assignments,
);
export const inappSprintAlertsEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.inapp_sprint_alerts,
);
export const inappNewTasksEnabled = derived(
	settingsStore,
	($s) => $s.notifications_enabled && $s.inapp_new_tasks,
);
export const desktopNotificationsEnabled = derived(
	settingsStore,
	($s) => $s.desktop_notifications,
);
export const desktopMessagesEnabled = derived(
	settingsStore,
	($s) => $s.desktop_notifications && $s.desktop_messages,
);
export const desktopDmsEnabled = derived(
	settingsStore,
	($s) => $s.desktop_notifications && $s.desktop_dm,
);
export const desktopCallsEnabled = derived(
	settingsStore,
	($s) => $s.desktop_notifications && $s.desktop_calls,
);
/** Show popups even while the app window is focused (bypasses the idle gate). */
export const desktopPopupsWhenFocused = derived(
	settingsStore,
	($s) => $s.desktop_when_focused,
);

/**
 * Motion & media preferences (2026-10) — consumed by UserAvatar,
 * ChatMessageBody and AnimatedImage so every animated surface calms down
 * together. Non-reactive reads: `motionPrefs()` for imperative contexts.
 */
export const animatedAvatarsDisabled = derived(settingsStore, ($s) => $s.disable_animated_avatars);
export const animatedContentDisabled = derived(settingsStore, ($s) => $s.disable_animated_content);
export const animatedLoopPause = derived(settingsStore, ($s) => $s.animated_loop_pause);
export const animatedLoopPauseSeconds = derived(settingsStore, ($s) => $s.animated_loop_pause_seconds);

export function motionPrefs() {
	const s = get(settingsStore);
	return {
		avatarsDisabled: s.disable_animated_avatars,
		contentDisabled: s.disable_animated_content,
		loopPause: s.animated_loop_pause,
		loopPauseSeconds: s.animated_loop_pause_seconds,
	};
}

/**
 * Update a subset of settings and persist to localStorage.
 */
export function updateSettings(partial: Partial<UserSettings>) {
	settingsStore.update((current) => {
		const next = { ...current, ...partial };
		saveSettings(next);
		return next;
	});
}

/** The user's chosen cue for a family — "default" or a catalog id. */
export function soundPickFor(family: NotificationSoundFamily): string {
	return get(settingsStore)[`sound_pick_${family}` as SoundPickKey] ?? "default";
}

/** Resolve a family's motif: the catalog pick when one is set, else the
 *  family's own default motif. */
function familyMotif(
	family: NotificationSoundFamily,
	fallback: ToneOptions[],
): ToneOptions[] {
	const pick = soundPickFor(family);
	if (pick !== "default") {
		const choice = NOTIFICATION_SOUNDS.find((s) => s.id === pick);
		if (choice) return choice.motif;
	}
	return fallback;
}

// ── Sound engine ─────────────────────────────────────────────────────
// Synthesized with the Web Audio API — no asset files, distinct motifs
// per event type so users can tell a mention from an assignment without
// looking. Sounds play even when the tab is hidden (that is exactly when
// they matter most); the AudioContext resumes automatically if the
// browser suspended it.

let sharedCtx: AudioContext | null = null;

function getAudioContext(): AudioContext | null {
	if (!browser) return null;
	try {
		if (!sharedCtx || sharedCtx.state === "closed") {
			const Ctor =
				window.AudioContext ||
				(window as unknown as { webkitAudioContext?: typeof AudioContext })
					.webkitAudioContext;
			if (!Ctor) return null;
			sharedCtx = new Ctor();
		}
		return sharedCtx;
	} catch {
		return null;
	}
}

interface ToneOptions {
	freq: number;
	/** Seconds from now. */
	at?: number;
	duration?: number;
	type?: OscillatorType;
	gain?: number;
}

function scheduleTone(ctx: AudioContext, opts: ToneOptions): void {
	const {
		freq,
		at = 0,
		duration = 0.15,
		type = "sine",
		gain = 0.12,
	} = opts;

	const start = ctx.currentTime + at;
	const osc = ctx.createOscillator();
	const env = ctx.createGain();

	osc.connect(env);
	env.connect(ctx.destination);

	osc.type = type;
	osc.frequency.setValueAtTime(freq, start);

	// Quick attack, smooth decay — avoids clicks between notes.
	env.gain.setValueAtTime(0.0001, start);
	env.gain.exponentialRampToValueAtTime(gain, start + 0.015);
	env.gain.exponentialRampToValueAtTime(0.0001, start + duration);

	osc.start(start);
	osc.stop(start + duration + 0.05);

	// Detach nodes once done so long sessions don't accumulate graph nodes.
	setTimeout(() => {
		try {
			osc.disconnect();
			env.disconnect();
		} catch {
			/* already torn down */
		}
	}, (at + duration + 0.2) * 1000);
}

// ── Autoplay-policy unlock ───────────────────────────────────────────
// Browsers suspend the AudioContext until the user interacts with the
// page — a sound that fires right after a tab (re)open (e.g. the
// incoming-call ring when the user returns to an ongoing call) would be
// silently swallowed. Remember the blocked cue and replay it on the
// first pointer/key interaction instead of losing it.

let pendingMotif: ToneOptions[] | null = null;
let unlockHooked = false;

/**
 * Flush a sound that was blocked by autoplay policy once the AudioContext
 * is genuinely running.
 */
function flushPendingMotif(ctx: AudioContext): void {
	if (ctx.state !== "running" || !pendingMotif) return;

	const motif = pendingMotif;
	pendingMotif = null;

	for (const tone of motif) {
		scheduleTone(ctx, tone);
	}
}

/**
 * Safari/WebKit is stricter than Chromium about Web Audio autoplay.
 *
 * Install this hook as soon as the module loads so the first normal
 * pointer/key interaction can unlock the AudioContext before SprintFlow
 * is backgrounded and needs to play a notification or call ringtone.
 */
function hookAudioUnlock(): void {
	if (!browser || unlockHooked) return;
	unlockHooked = true;

	const unlock = async () => {
		const ctx = getAudioContext();
		if (!ctx) return;

		try {
			if (ctx.state !== "running") {
				await ctx.resume();
			}
		} catch (err) {
			console.debug("[Sound] AudioContext resume blocked:", err);
			return;
		}

		flushPendingMotif(ctx);
	};

	window.addEventListener("pointerdown", unlock, { passive: true });
	window.addEventListener("touchend", unlock, { passive: true });
	window.addEventListener("keydown", unlock);

	document.addEventListener("visibilitychange", () => {
		if (document.hidden) return;

		const ctx = getAudioContext();
		if (!ctx || ctx.state === "running") return;

		void ctx
			.resume()
			.then(() => flushPendingMotif(ctx))
			.catch(() => {
				// A later user gesture can retry.
			});
	});
}

if (browser) {
	hookAudioUnlock();
}

/**
 * Play a motif of tones.
 *
 * If Safari/WebKit has suspended the AudioContext, queue the motif and try
 * to resume. If autoplay policy still blocks it, the next user interaction
 * will resume the context and replay the queued motif.
 */
async function playMotif(tones: ToneOptions[]): Promise<void> {
	try {
		if (!browser) return;

		const ctx = getAudioContext();
		if (!ctx) return;

		if (ctx.state !== "running") {
			pendingMotif = tones;

			try {
				await ctx.resume();
			} catch (err) {
				console.debug("[Sound] AudioContext resume blocked:", err);
				return;
			}

			// flushPendingMotif() performs its own runtime state check.
			// Avoid re-checking ctx.state here because TypeScript keeps the
			// pre-resume control-flow narrowing and incorrectly reports that
			// comparing it with "running" is impossible.
			flushPendingMotif(ctx);
			return;
		}

		pendingMotif = null;

		for (const tone of tones) {
			scheduleTone(ctx, tone);
		}
	} catch (err) {
		console.debug("[Sound] Audio playback unavailable:", err);
	}
}

/** Generic notification ping (status changes, misc types). A down-step
 * "blip-blop" — deliberately the inverse of the mention's up-step so the
 * two never sound alike. */
const BEEP_MOTIF: ToneOptions[] = [
	{ freq: 800, duration: 0.12, gain: 0.12 },
	{ freq: 600, at: 0.14, duration: 0.16, gain: 0.1 },
];

/** New chat message on a subscribed stream — a soft two-note "pop-pop"
 *  (short + slightly brighter than one lone blip so it is actually
 *  audible over music, but still quieter than the mention ding). */
const MESSAGE_MOTIF: ToneOptions[] = [
	{ freq: 523, duration: 0.09, gain: 0.1, type: "sine" },
	{ freq: 659, at: 0.1, duration: 0.14, gain: 0.09, type: "sine" },
];

/** Mention — bright two-note "ding-ding" that cuts through. */
const MENTION_MOTIF: ToneOptions[] = [
	{ freq: 880, duration: 0.09, gain: 0.12, type: "triangle" },
	{ freq: 1318, at: 0.11, duration: 0.16, gain: 0.12, type: "triangle" },
];

/** Task assignment — ascending three-note "ta-da" arpeggio. */
const ASSIGNMENT_MOTIF: ToneOptions[] = [
	{ freq: 523, duration: 0.1, gain: 0.11, type: "triangle" },
	{ freq: 659, at: 0.12, duration: 0.1, gain: 0.11, type: "triangle" },
	{ freq: 784, at: 0.24, duration: 0.2, gain: 0.12, type: "triangle" },
];

/** Sprint started — a quick four-note rising fanfare (distinct from the
 * assignment arpeggio: faster, brighter, ends high). */
const SPRINT_MOTIF: ToneOptions[] = [
	{ freq: 587, duration: 0.08, gain: 0.11, type: "square" },
	{ freq: 740, at: 0.09, duration: 0.08, gain: 0.1, type: "square" },
	{ freq: 880, at: 0.18, duration: 0.08, gain: 0.11, type: "square" },
	{ freq: 1175, at: 0.27, duration: 0.22, gain: 0.12, type: "triangle" },
];

/** Stream added / invited — a warm low "knock-knock" (someone brought you
 * somewhere new). */
const STREAM_ADDED_MOTIF: ToneOptions[] = [
	{ freq: 392, duration: 0.12, gain: 0.13, type: "sine" },
	{ freq: 494, at: 0.16, duration: 0.2, gain: 0.13, type: "sine" },
];

/** Direct message — a quick bright "ping-pong" (E5→B5), clearly distinct
 * from the stream message pop and the mention ding. */
const DM_MOTIF: ToneOptions[] = [
	{ freq: 659, duration: 0.09, gain: 0.12, type: "sine" },
	{ freq: 988, at: 0.1, duration: 0.14, gain: 0.12, type: "sine" },
];

/** Generic notification ping — the family default is the blip-blop; a
 * catalog pick replaces it. */
export function playBeep(): Promise<void> {
	return playMotif(familyMotif("general", BEEP_MOTIF));
}

/** New chat message on a subscribed stream. */
export function playMessageSound(): Promise<void> {
	return playMotif(familyMotif("message", MESSAGE_MOTIF));
}

/** Mention — bright two-note "ding-ding". */
export function playMentionSound(): Promise<void> {
	return playMotif(familyMotif("mention", MENTION_MOTIF));
}

/** Task assignment — "ta-da" arpeggio. */
export function playAssignmentSound(): Promise<void> {
	return playMotif(familyMotif("assignment", ASSIGNMENT_MOTIF));
}

/** Sprint started — rising fanfare (general family). */
export function playSprintSound(): Promise<void> {
	return playMotif(familyMotif("general", SPRINT_MOTIF));
}

/** Stream added / invited — warm knock-knock (general family). */
export function playStreamAddedSound(): Promise<void> {
	return playMotif(familyMotif("general", STREAM_ADDED_MOTIF));
}

/** Direct message — quick "ping-pong". */
export function playDmSound(): Promise<void> {
	return playMotif(familyMotif("dm", DM_MOTIF));
}

// ── Raid call ringtone ────────────────────────────────────────────────
// A looping classic "ring-ring" cadence — raids are urgent (someone is
// summoning the whole lobby), so unlike the one-shot motifs above the
// ring repeats until answered/dismissed. Obeys the master notification
// switch; there is deliberately no per-type mute for it.

let raidRingTimer: ReturnType<typeof setInterval> | null = null;

function ringOnce(): void {
	void playMotif([
		{ freq: 660, duration: 0.16, gain: 0.17, type: "triangle" },
		{ freq: 880, at: 0.18, duration: 0.16, gain: 0.17, type: "triangle" },
		{ freq: 660, at: 0.36, duration: 0.16, gain: 0.15, type: "triangle" },
	]);
}

/**
 * Start the looping raid ringtone. Returns a stop function.
 * Safe to call repeatedly — any previous loop is stopped first.
 */
export function startRaidRingtone(): () => void {
	stopRaidRingtone();
	if (!get(notificationsEnabled)) return stopRaidRingtone;
	ringOnce();
	raidRingTimer = setInterval(ringOnce, 2400);
	return stopRaidRingtone;
}

/** Stop the looping raid ringtone (no-op when not ringing). */
export function stopRaidRingtone(): void {
	if (raidRingTimer) {
		clearInterval(raidRingTimer);
		raidRingTimer = null;
	}
}

// ── Regular call rings ────────────────────────────────────────────────
// Outgoing: soft ringback pulse while the call connects (stops the moment
// the room answers). Incoming: a gentler double-chirp than the raid ring,
// auto-stopped by the caller store after a short window.

let outgoingTimer: ReturnType<typeof setInterval> | null = null;
let incomingTimer: ReturnType<typeof setInterval> | null = null;

function ringOutOnce(): void {
	void playMotif([
		{ freq: 440, duration: 0.22, gain: 0.1, type: "sine" },
		{ freq: 480, at: 0.26, duration: 0.22, gain: 0.1, type: "sine" },
	]);
}

function ringInOnce(): void {
	void playMotif([
		{ freq: 587, duration: 0.14, gain: 0.15, type: "triangle" },
		{ freq: 740, at: 0.18, duration: 0.2, gain: 0.15, type: "triangle" },
	]);
}

/** Outgoing ringback while connecting. Returns a stop function. */
export function startOutgoingRingtone(): () => void {
	stopOutgoingRingtone();
	if (!get(notificationsEnabled)) return stopOutgoingRingtone;
	ringOutOnce();
	outgoingTimer = setInterval(ringOutOnce, 3000);
	return stopOutgoingRingtone;
}

export function stopOutgoingRingtone(): void {
	if (outgoingTimer) {
		clearInterval(outgoingTimer);
		outgoingTimer = null;
	}
}

/** Incoming call ring (regular calls — raids use startRaidRingtone). */
export function startIncomingCallRingtone(): () => void {
	stopIncomingCallRingtone();
	if (!get(notificationsEnabled)) return stopIncomingCallRingtone;
	ringInOnce();
	incomingTimer = setInterval(ringInOnce, 2600);
	return stopIncomingCallRingtone;
}

export function stopIncomingCallRingtone(): void {
	if (incomingTimer) {
		clearInterval(incomingTimer);
		incomingTimer = null;
	}
}

/** Short two-note blip when the room answers (call established). */
export function playConnectedBlip(): Promise<void> {
	return playMotif([
		{ freq: 740, duration: 0.1, gain: 0.11, type: "sine" },
		{ freq: 988, at: 0.12, duration: 0.16, gain: 0.12, type: "sine" },
	]);
}