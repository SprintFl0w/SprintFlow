<!--
	CallThreadDrawer — the meeting thread as a RAIL DRAWER (2026-11 user
	ask: "make threads not an overlay but side toggle"). The exact
	CallThreadPanel + CallThreadCompose pair the old stage overlay
	(`.mv-thread-ov`) hosted, now mounted inside CallDock's
	`.rail-panel` column: it SQUEEZES the stage instead of floating over
	it — opened from the rail's 💬 or the chat-stage header mini, closed
	by either ✕ (the panel header's or the drawer's floating one).

	Drawer-scoped state (moved here from CallMaximizedView): the
	coalesced thread load (the dock loads ONCE per live meeting for the
	stage's floating peek bar — the drawer's mount REFRESHES it), the
	composer's destination topic, and the ArrowUp flash id. Auto-open on
	the first message is GONE — a side drawer must never yank itself
	open over a screen share; the toggles own it now.
-->
<script lang="ts">
	import { callStore } from "$lib/services/calls.svelte";
	import { meetingThread } from "$lib/services/calls/meeting-thread.svelte";
	import { topicsApi } from "$lib/services/api";
	import { shortIdOf } from "$lib/utils/chat-refs";
	import type { Topic } from "$lib/types";
	import CallThreadPanel from "./CallThreadPanel.svelte";
	import CallThreadCompose from "./CallThreadCompose.svelte";

	interface Props {
		/** A share announcement pill was clicked — open the theater. */
		onShareClick?: () => void;
		/** The panel header ✕ — closes the whole drawer (CallDock owns it). */
		onCollapse?: () => void;
	}

	let { onShareClick, onCollapse }: Props = $props();

	// NEW-ROW FLASH (ArrowUp select): the compose writes it, the panel
	// highlights the row — one bindable threaded through this parent.
	let flashId = $state<string | null>(null);

	// Load/refresh the meeting topic's thread while the drawer is open.
	// Reads ONLY callStore primitives (no gate getters) — the async
	// continuation writes meetingThread state, which this effect never
	// reads (no flood loop).
	$effect(() => {
		const tid = callStore.topicId;
		const on = callStore.active || callStore.connecting;
		if (tid && on) void meetingThread.load(tid);
	});

	// The meeting place's identity — the composer's destination breadcrumb
	// ("Stream › Topic"). ONE read per drawer mount; the mount IS the
	// visible gate (no fetch for users who never expand the thread).
	let meetingTopic = $state<Topic | null>(null);
	$effect(() => {
		const tid = callStore.topicId;
		if (!tid) {
			meetingTopic = null;
			return;
		}
		let cancelled = false;
		void topicsApi
			.getById(tid)
			.then((t) => {
				if (!cancelled) meetingTopic = t;
			})
			.catch(() => {});
		return () => {
			cancelled = true;
		};
	});

	// The meeting is over — drop the thread state (the next call reloads;
	// replies are keyed to the meeting message id, so a re-call's older
	// thread drops out on its own).
	$effect(() => {
		if (!callStore.active && !callStore.connecting) {
			meetingThread.reset();
		}
	});

	/* Short-id maps + thread content (both track meetingThread.messages +
	   callStore.meetingMessageId; stableShortIdMaps keeps the maps object
	   identity stable so renderMessageHtml memoization holds). */
	const maps = $derived(meetingThread.maps());
	const thread = $derived(meetingThread.threadMessages());
	const hero = $derived(meetingThread.lastMine());
	const rootShortId = $derived(
		callStore.meetingMessageId ? shortIdOf(maps, callStore.meetingMessageId) : null,
	);
</script>

<div class="thread-drawer">
	<CallThreadPanel
		messages={thread}
		{maps}
		{hero}
		loading={meetingThread.loading}
		{rootShortId}
		error={meetingThread.error}
		{onShareClick}
		{flashId}
		{onCollapse}
	/>
	<!-- FULL COMPOSER (2026-11 user ask): every feature of the normal
	     compose box — attachments, schedule send, mentions, slash
	     commands, reply banner, drafts, typing pills — bound to the
	     meeting place. -->
	<div class="drawer-compose">
		<CallThreadCompose
			streamId={callStore.streamId}
			topicId={callStore.topicId}
			topic={meetingTopic}
			{maps}
			bind:flashId={flashId}
		/>
	</div>
</div>

<style>
	.thread-drawer {
		flex: 1;
		min-height: 0;
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 6px;
	}

	.drawer-compose {
		flex-shrink: 0;
	}

	/* The SharedComposer overlay is an ABSOLUTE floating pill over the
	   chat feed; inside the drawer it must sit IN FLOW under the message
	   list (the drawer owns the scroll — the composer never covers its
	   rows). The same reset the old stage overlay ran. */
	.drawer-compose :global(.composer-overlay) {
		position: relative;
		inset: auto;
		padding: 0;
		z-index: auto;
	}
</style>
