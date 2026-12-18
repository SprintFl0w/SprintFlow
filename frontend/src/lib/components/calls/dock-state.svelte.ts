/**
 * CallDock local state — the maximize / fullstage machine — extracted from
 * CallDock.svelte. Instantiate ONCE inside a component's init (the
 * constructor creates `$effect`s, which require a component/root context).
 *
 * CONTRACTS (see AGENTS.md — do not regress):
 * - `autoMaximized` is tracked SEPARATELY from `maximized`. The
 *   auto-maximize effect must NEVER read `maximized` in its else-branch:
 *   reading it there made every MANUAL ⤢ flip straight back
 *   (click → true → effect rerun → false). With the separate flag, manual
 *   toggles survive and auto-maximize still wins while a share is on stage.
 * - ZOOM (fullstage) is a fixed opaque overlay showing screen share ONLY;
 *   it self-closes the moment `screenTrack` drops, and Esc unwinds
 *   fullstage before the theater.
 */
import { untrack } from "svelte";
import { callStore } from "$lib/services/calls.svelte";

/**
 * Two-stage confirm guard (END MEETING, per-row oversight End): the first
 * `arm()` arms for `windowMs`, a second click `disarm()`s and the caller
 * fires. A misclick must never hang up on everyone else.
 */
export class TwoStageArm {
	armed = $state(false);
	#timer: ReturnType<typeof setTimeout> | null = null;
	#windowMs: number;
	#onExpire: () => void;

	constructor(windowMs = 3_000, onExpire: () => void = () => {}) {
		this.#windowMs = windowMs;
		this.#onExpire = onExpire;
	}

	arm(): void {
		this.armed = true;
		if (this.#timer) clearTimeout(this.#timer);
		this.#timer = setTimeout(() => {
			this.armed = false;
			this.#onExpire();
		}, this.#windowMs);
	}

	disarm(): void {
		this.armed = false;
		if (this.#timer) clearTimeout(this.#timer);
		this.#timer = null;
	}
}

export class CallDockState {
	/** Theater overlay over the content area (manual ⤢ or auto). */
	maximized = $state(false);
	/** Whether the CURRENT maximized state came from an active share. */
	autoMaximized = $state(false);
	/** ZOOM fullstage overlay (screen share only) is open. */
	fullstage = $state(false);
	/** STAGE MODE side rail (2026-10-27, RAIL-FIRST 2026-11): the theater
	 * chrome IS the slim rail on every viewport — every panel
	 * (participants · transcript · media · calls) opens as a drawer from
	 * it. Expanding swaps the rail for the full sidebar (header +
	 * DockControls). */
	sideRail = $state(true);
	/** Which rail drawer is open — ONE at a time (2026-11). */
	railPanel = $state<"none" | "participants" | "transcript" | "media" | "calls" | "thread">(
		"none",
	);
	/** The MOBILE mq (hoisted — applyMobileStageOnly runs from the root). */
	#mobileMq: MediaQueryList | null = null;

	/** MOBILE STAGE-ONLY edge response — a phone in a meeting gets the
	 * rail-maximized stage; everything else keeps the manual stage. */
	private applyMobileStageOnly(): void {
		if (!this.#mobileMq?.matches) return;
		if (!(callStore.active || callStore.connecting)) return;
		this.mobileRailAuto = true;
		this.setViewStage("theater");
	}

	/** The meeting thread DRAWER's backing flag (2026-11 user ask: the
	 * thread is a side rail panel now — never an overlay over the stage).
	 * The rail's 💬 / the chat-stage header mini toggle it together with
	 * `railPanel === "thread"`. CLOSED by default: an empty drawer is a
	 * big blank panel (2026-10-29). */
	threadOpen = $state(false);
	/** MOBILE STAGE-ONLY (2026-11): the current rail state was applied
	 * automatically (phone in a meeting) — so it can be undone when the
	 * call ends or the viewport grows back. */
	mobileRailAuto = $state(false);

	// ── MEETING VIEW STAGES (2026-10-29 user spec + the chat rung) ──────
	// chat    — the NORMAL view: the topic chat + the dock panel (the
	//           classic resting state; RESTORE lands here).
	// inline  — the meeting renders in the CHATBOX SPACE; the app rails
	//           (sidebar, docked panel) stay put.
	// rail    — every bar collapses to a rail; the meeting stage maximizes.
	// theater — the current maximized layout (dock sidebar + drawers).
	// ZOOM (a shared item fullscreen) is orthogonal and rides `fullstage`.
	viewStage = $state<"chat" | "inline" | "rail" | "theater">("chat");
	/** Meeting stage content: ALL users (grid) vs focus on the speaker. */
	meetingView = $state<"grid" | "speaker">("grid");

	/** MOBILE ALWAYS-STAGE (2026-10-29 user spec): a phone NEVER gets the
	 * inline overlay — every stage request clamps to the rail stage. */
	get isMobile(): boolean {
		return this.#mobileMq?.matches ?? false;
	}

	/** The user pressed RESTORE on a phone — the auto-stage must not
	 * fight them until the call ends or the viewport re-crosses. */
	mobileRestored = $state(false);

	/** A transient dock toast (2026-10-29): refusals and stage events
	 * the user must SEE (the error strip is easy to miss). */
	callToast = $state<string | null>(null);
	#callToastTimer: ReturnType<typeof setTimeout> | null = null;

	showCallToast(message: string, ms = 5000): void {
		this.callToast = message;
		if (this.#callToastTimer) clearTimeout(this.#callToastTimer);
		this.#callToastTimer = setTimeout(() => {
			this.callToast = null;
			this.#callToastTimer = null;
		}, ms);
	}

	/** BACK TO THE NORMAL VIEW (2026-10-29 user ask): leave the stage
	 * entirely. On a phone this bypasses the always-stage clamp ONCE and
	 * disarms the auto-stage until the next edge. */
	restoreNormalView(): void {
		if (this.isMobile) {
			this.mobileRestored = true;
			this.mobileRailAuto = false;
		}
		this.viewStage = "chat";
		this.maximized = false;
	}

	setViewStage(requested: "chat" | "inline" | "rail" | "theater"): void {
		const stage = this.isMobile ? "rail" : requested;
		this.viewStage = stage;
		// RAIL EVERYWHERE (2026-10-29 user spec): the call DOCK (the panel
		// with tiles) renders ONLY in the chat view; every other stage is
		// the rail view — the stage + the slim rail. The expanded sidebar
		// is gone; the drawers own the panels.
		if (stage === "chat") {
			this.maximized = false;
		} else {
			this.maximized = true;
		}
		if (stage === "rail" || stage === "theater") {
			this.sideRail = true;
		}
		if (stage === "rail") {
			this.railPanel = "none";
			// the thread drawer's flag resets WITH the panel (the stage
			// change closes drawers — no stale backing flags)
			this.threadOpen = false;
		}
		if (stage === "theater") this.rosterOpen = true;
	}

	/** ⤢ cycles chat → inline → rail → theater → chat. */
	cycleViewStage(): void {
		const order = ["chat", "inline", "rail", "theater"] as const;
		const next = order[(order.indexOf(this.viewStage) + 1) % order.length];
		this.setViewStage(next);
	}

	/** ⤢ UP the ladder: chat → inline → rail → theater (stops at the
	 * top — the restore button walks back down). */
	stageUp(): void {
		const order = ["chat", "inline", "rail", "theater"] as const;
		const i = order.indexOf(this.viewStage as (typeof order)[number]);
		if (i >= 0 && i < order.length - 1) this.setViewStage(order[i + 1]);
	}

	/** Esc / ⤡ walks BACK DOWN: theater → rail → inline → chat.
	 * At the BOTTOM rung (chat) there is nothing to unwind — a past bug
	 * indexed order[4] = undefined and setViewStage(undefined) flipped
	 * `maximized` on ("Esc while video call switches to Max Zoom",
	 * 2026-12-16), so the walk must stop here. */
	stageDown(): void {
		if (this.fullstage) {
			this.fullstage = false;
			return;
		}
		const order = ["theater", "rail", "inline", "chat"] as const;
		const i = order.indexOf(this.viewStage as (typeof order)[number]);
		if (i === -1 || i >= order.length - 1) return;
		this.setViewStage(order[i + 1]);
	}

	toggleMeetingView(): void {
		this.meetingView = this.meetingView === "grid" ? "speaker" : "grid";
	}

	toggleSideRail(): void {
		this.sideRail = !this.sideRail;
		if (this.sideRail) {
			// collapsing to the rail: drawers start clean
			this.railPanel = "none";
		} else {
			// expanding the full sidebar: the roster shows there in full
			this.rosterOpen = true;
		}
	}

	/** Open exactly ONE rail drawer (the rail is single-selection). */
	showRailPanel(
		name: "participants" | "transcript" | "media" | "calls" | "thread",
	): void {
		this.railPanel = this.railPanel === name ? "none" : name;
	}

	/** Participant drawer (rail) ⇄ sidebar roster — closed by default
	 * everywhere; the 👥 rail button opens it. */
	rosterOpen = $state(false);

	#prevSharing = false;

	constructor() {
		// Crossing to MOBILE closes the thread drawer (the video keeps
		// focus); the 💬 rail button brings it back. Desktop crossings
		// never force-close.
		if (typeof window !== "undefined") {
			window
				.matchMedia("(max-width: 767px)")
				.addEventListener("change", (e) => {
					if (e.matches) {
						this.threadOpen = false;
						if (this.railPanel === "thread") this.railPanel = "none";
					}
				});
		}

		// MOBILE STAGE-ONLY (2026-11 user ask): a phone in a MEETING shows
		// ONLY the stage with the rail — the theater opens by itself.
		// Applied on rising edges only (the meeting going live on a phone,
		// or the viewport crossing INTO mobile mid-meeting) so any manual
		// restore afterwards is never fought; the meeting end / a desktop
		// crossing un-does it.
		if (typeof window !== "undefined") {
			this.#mobileMq = window.matchMedia("(max-width: 767px)");
			const mq = this.#mobileMq;
			mq.addEventListener("change", () => {
				if (mq.matches) {
					this.mobileRestored = false; // a fresh crossing re-stages
					this.applyMobileStageOnly();
				} else if (this.mobileRailAuto) {
					// grew back to a desktop viewport — give the dock back
					this.setViewStage("inline");
					this.mobileRailAuto = false;
				}
			});
		}
		// ⚠️ The dock state is a MODULE-LEVEL SINGLETON now (MeetingStage +
		// the layout's inline stage share it) — $effect at import time is
		// an ORPHAN and throws; every reactive registration here runs in
		// an explicit root.
		$effect.root(() => {
			// the meeting going live (or the dock remounting mid-call) is the
			// other rising edge; the reads stay tracked, the writes are the
			// one-shot edge response (no state read here is written back)
			$effect(() => {
				const live = callStore.active || callStore.connecting;
				if (!live) {
					// The meeting is over — no drawer survives it (the old
					// overlay dropped its thread flag here; the thread must
					// never auto-reopen on the NEXT call either).
					this.threadOpen = false;
					if (this.railPanel === "thread") this.railPanel = "none";
					if (this.mobileRailAuto) {
						this.setViewStage("inline");
						this.sideRail = true; // the rail is the resting default
						this.railPanel = "none";
						this.mobileRailAuto = false;
					}
					this.mobileRestored = false;
					return;
				}
				untrack(() => this.applyMobileStageOnly());
			});
		// Auto-maximize on the RISING EDGE of a share, auto-restore on the
		// falling edge — and NEVER re-assert while the share is live.
		// ⚠️ A continuous `if (sharing) maximized = true` made minimize
		// IMPOSSIBLE: any effect re-run (a track reassign, a stroke-driven
		// refresh) slammed the theater back open over the user's ⤡ click
		// ("other user cannot minimize if initializer start drawing",
		// 2026-10-27). Minimize ALWAYS wins; only the dedicated icon
		// (or Esc) toggles — the stage is not a modal.
		$effect(() => {
			const sharing = callStore.screenTrack !== null || callStore.screenSharing;
			untrack(() => {
				if (sharing && !this.#prevSharing) {
					// rising edge: present the theater once (rail-first)
					this.setViewStage("rail");
					this.autoMaximized = true;
				} else if (!sharing && this.autoMaximized) {
					// falling edge: give the dock back
					this.setViewStage("inline");
					this.autoMaximized = false;
				}
				this.#prevSharing = sharing;
			});
		});

		// no stage to zoom — leave fullscreen the moment the share stops
		$effect(() => {
			if (!callStore.screenTrack) this.fullstage = false;
		});
		}); // $effect.root (module singleton)
	}

	toggleMaximize(): void {
		// STAGE-AWARE (2026-10-29): the header button walks the ladder —
		// up from chat/inline; from rail/theater it MINIMIZES to the chat
		// (the classic ⤡ minimize — the user's explicit ask).
		if (this.viewStage === "chat") this.setViewStage("inline");
		else if (this.viewStage === "inline") this.setViewStage("rail");
		else this.setViewStage("chat");
	}

	enterFullstage(): void {
		this.fullstage = true;
	}

	exitFullstage(): void {
		this.fullstage = false;
	}

	/** Escape unwinds fullstage first (it covers everything), then the
	 * stage ladder — but ONLY while a stage is actually up. A native
	 * <dialog> (popover/menu/modal) owns its own Esc — closing it must not
	 * ALSO drive the dock (both fired before, so Esc-to-close-a-menu while
	 * in a call threw the meeting into the maximized theater). */
	onKeydown(e: KeyboardEvent): void {
		if (e.key !== "Escape") return;
		if (this.fullstage) {
			e.preventDefault();
			this.fullstage = false;
			return;
		}
		if (typeof document !== "undefined" && document.querySelector("dialog[open]")) return;
		// `maximized` is the true stage-up flag (chat is the only rung with
		// it false); the old `viewStage !== "inline"` half dragged the CHAT
		// rung into stageDown() with an out-of-range index.
		if (this.maximized) {
			e.preventDefault();
			this.stageDown();
		}
	}
}

/**
 * Dock event bus — lets deep children (thread share-announcements, the
 * ✏️ button while someone else runs the board) request the maximized
 * theater without prop-chaining through every layer. CallDock assigns
 * the implementation on mount; the default is a no-op.
 */
export const dockBus: { maximize: () => void } = { maximize: () => {} };

/** THE singleton dock state — CallDock, MeetingStage and the dashboard
 * layout's inline stage all share ONE instance (the house `$state`
 * class pattern; a per-mount instance would fork the stage state). */
export const dock = new CallDockState();
