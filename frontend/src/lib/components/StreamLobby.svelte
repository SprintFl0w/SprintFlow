<script lang="ts">
	/**
	 * StreamLobby — F7: the stream's bird's-eye activity feed (default view).
	 *
	 * One reverse-chronological feed of every child-topic activity: messages,
	 * status flips, field changes, sprint moves. History comes from
	 * GET /api/streams/{id}/activity; live updates ride the layout's existing
	 * `stream/{id}` omni subscription (never calls wsService.connect — storm
	 * prevention rule) and are reconciled by refetching the feed head so REST
	 * stays the source of truth.
	 *
	 * Phase-3 modularization: this shell owns only the orchestration — the
	 * LobbyState lifecycle (load / head-refresh / read-state / WS
	 * reconciliation), the ImageCropModal above the shared `lobby.files`
	 * attachment pipeline, and the shared ChatBox-parity view-model
	 * (feedMessages/shortIdMaps/editedLocally/replyTargets) consumed by both
	 * children. Sending + slash/target logic lives in LobbyComposer; the
	 * keyboard router + message interactions live in LobbyFeed.
	 */
	import { onDestroy } from "svelte";
	import { goto } from "$app/navigation";
	import { streamsApi, topicsApi } from "$lib/services/api";
	import { wsService } from "$lib/services/websocket";
	import type {
		Message,
		Topic,
		TopicParticipantsInfo,
	} from "$lib/types";
	import {
		collectFeedTopics,
		currentUserId,
		newSinceVisitOf,
		type FeedMessage,
	} from "$lib/components/lobby/lobby-helpers";
	import { LobbyState } from "$lib/components/lobby/lobby-state.svelte";
	import { createTypingHandler } from "$lib/components/chat/chat-typing";
	import { createComposerReserve } from "$lib/components/chat/composer-reserve";
	import LobbyFeed from "./lobby/LobbyFeed.svelte";
	import LobbyComposer from "./lobby/LobbyComposer.svelte";
	import LobbyToolbar from "./lobby/LobbyToolbar.svelte";
	import LobbyNarrowBanner from "./lobby/LobbyNarrowBanner.svelte";
	import LobbyRail from "./lobby/LobbyRail.svelte";
	import ImageCropModal from "$lib/components/ImageCropModal.svelte";
	import { stableShortIdMaps, type ShortIdMaps } from "$lib/utils/chat-refs";
	import { composerMode } from "$lib/stores/composer-mode";
	import { LobbyCalls } from "$lib/components/lobby/lobby-calls.svelte";
	import type { Stream } from "$lib/types";

	interface Props {
		streamId: string;
		/** Stream display name — the composer placeholder's breadcrumb. */
		streamName?: string;
		/** Topics already loaded by the parent — powers the narrow dropdown + composer picker. */
		topics?: Topic[];
		/** Stream-level rollup from the parent (totalTopics / in-progress / done). */
		stats?: { total: number; inProgress: number; done: number };
		/** Per-topic participants + message counts (parent refreshes on WS activity). */
		participantsInfo?: Record<string, TopicParticipantsInfo>;
		/** The stream row — powers the classroom lecturer check (owner_id). */
		stream?: Stream | null;
	}

	let {
		streamId,
		streamName = "",
		topics = [],
		stats,
		participantsInfo = {},
		stream = null,
	}: Props = $props();

	// ── LiveKit lobby calls + raid (state machine in lobby-calls.svelte.ts) ──
	// streamId syncs via the effect below so the handlers always see the
	// current route param (the original closures read the reactive prop).
	const calls = new LobbyCalls();
	$effect(() => {
		calls.streamId = streamId;
	});

	// ── Feed / lobby.filters / narrowing / live / composer state ──────────────
	// State fields + the feed lifecycle (load / paginate / head-refresh /
	// pending merge / delete) live in lobby-state.svelte.ts. The instance
	// is created here, BEFORE any $effect reads it (Svelte 5 runs effects
	// inline during init — TDZ otherwise). The bottom-pin (scrollToBottom)
	// is injected by LobbyFeed, which owns the feed element it scrolls.
	const lobby = new LobbyState();

	// ATT-015: leaving the lobby with files still staged must not leave their
	// rows and bytes behind — abort in flight, purge the caller's own unclaimed
	// rows. Rows a send already claimed are protected (LobbyComposer.sendFromComposer).
	onDestroy(() => lobby.discardDraft());

	// The staging owner id rides with every upload (LobbyState reads it at
	// upload time), so a stream switch can never strand files on a stale id.
	$effect(() => {
		lobby.streamId = streamId;
	});

	// ── Shared ChatBox-parity message view-model ────────────────────────
	// Consumed by BOTH children: LobbyFeed (rows, selection, keyboard) and
	// LobbyComposer (↑-select-newest, reply refs/banner). Kept here so
	// neither child duplicates the derivation; replyTargets binds down to
	// both (set by feed reply actions, consumed on send/cancel).
	let editedLocally: Record<string, boolean> = $state({});
	/** MULTIPLE REPLIES (2026-10-28): staged targets — one >>ref line
	 * each on send; the banner lists them with per-chip ✕. */
	let replyTargets = $state<FeedMessage[]>([]);
	// LobbyFeed's exported selection — the composer's ↑ lands here.
	let feedApi: {
		selectMessage(id: string | null): void;
		unreadSummary(): { count: number; firstId: string };
		jumpToFirstUnread(): void;
	} | null = $state(null);
	/** Reactive unread count — drives the toolbar pill. Re-read on items. */
	let unreadCount = $derived.by(() => {
		if (!feedApi) return 0;
		return newSinceVisitOf(lobby.items, lobby.lastSeenAt).count;
	});
	// Surface root — carries --sf-composer-h for the feed's bottom reserve.
	let lobbyEl = $state<HTMLElement | null>(null);

	/** Message-shaped view of the feed's chat rows (short-ids, refs, nav).
	 *  OLDEST FIRST — the same array order as ChatBox's `messages`: the
	 *  feed renders oldest→newest, so ↑/↓ navigation, gg/G and the
	 *  composer's ↑-to-newest all index it in visual order. (The `items`
	 *  store stays newest-first; only this view flips, like feedGroups.)
	 *  A newest-first array here made navigateSelection walk the feed in
	 *  REVERSE (↓ = visually up) and landed the composer's ↑ on the oldest
	 *  message instead of the newest. */
	const feedMessages = $derived(
		[...lobby.items]
			.reverse()
			// ⚠️ NO `&& i.content` here: it dropped attachment-ONLY messages from
			// the navigable view — itemFor() then missed them and the lobby
			// reply button (and r-key, ↑-to-newest, >>ref resolution, edit,
			// delete) silently no-oped on exactly those rows. The >> picker
			// filters empty-content rows itself (buildReplyCandidates).
			.filter((i) => i.type === "message.created")
			.map(
				(i): FeedMessage => ({
					id: i.id,
					content: i.content ?? "",
					topic_id: i.topic_id,
					sender_id: i.actor?.id ?? "",
					sender_type: i.actor?.is_bot ? "bot" : "user",
					is_first_message: i.is_first_message ?? false,
					is_edited: editedLocally[i.id] === true,
					attachments: i.attachments ?? undefined,
					created_at: i.created_at,
					updated_at: i.created_at,
					sender: i.actor
						? {
								id: i.actor.id,
								email: i.actor.email ?? "",
								name: i.actor.name ?? "",
								username: i.actor.username ?? null,
								is_bot: i.actor.is_bot ?? false,
							}
						: undefined,
					activity: i,
				}),
			),
	);

	const shortIdMaps: ShortIdMaps = $derived.by(() =>
		stableShortIdMaps(feedMessages.map((m) => m.id)),
	);

	// Distinct topics seen in the feed — fallback for the narrow dropdown.
	const feedTopics = $derived(collectFeedTopics(lobby.items));

	// ── F7 v2: per-user read-state ("new since your last visit") ────────
	// lobby.lastSeenAt/lobby.markReadTimer live in LobbyState.
	$effect(() => {
		if (!streamId) return;
		lobby.lastSeenAt = null;
		streamsApi
			.getLobbyRead(streamId)
			.then((r) => (lobby.lastSeenAt = r.last_seen_at))
			.catch(() => {});
		// Mark read after a short dwell so a drive-by visit doesn't clear it.
		lobby.markReadTimer = setTimeout(() => {
			streamsApi.markLobbyRead(streamId);
			// ALSO advance the lobby topic's chat read-state: the lobby feed
			// high-water mark never touches topic_read_state, so lobby
			// messages stayed "unread" forever in every read-state surface.
			if (lobby.lobbyTopic?.id) void topicsApi.markRead(lobby.lobbyTopic.id);
		}, 2500);
		return () => {
			if (lobby.markReadTimer) clearTimeout(lobby.markReadTimer);
		};
	});

	// ── Loading (loadFeed/loadMore live in LobbyState) ──────────────────

	// Reload when stream, lobby.filters, or narrowing change.
	$effect(() => {
		// read all reactive deps
		void streamId;
		void lobby.typesParam;
		void lobby.narrowTopicId;
		void lobby.filters.transcripts;
		lobby.loadFeed(streamId, lobby.typesParam);
		// F7 v3: resolve the stream's (lobby) global-chat topic — the
		// composer's default target when no topic is chosen. The response
		// carries the caller's `lobby_can_post` (read-only lobby switch),
		// which drives the composer's disabled state.
		let cancelled = false;
		streamsApi.getLobbyTopic(streamId).then((t) => {
			if (!cancelled) lobby.lobbyTopic = t;
		});
		// The read-only switch flipped elsewhere: ONE coalesced refetch
		// re-arms (or re-opens) the composer without a reload.
		const onStreamUpdated = (data: { stream_id?: string }) => {
			if (cancelled || data?.stream_id !== streamId) return;
			streamsApi.getLobbyTopic(streamId).then((t) => {
				if (!cancelled) lobby.lobbyTopic = t;
			});
		};
		wsService.on("stream.updated", onStreamUpdated);
		return () => {
			cancelled = true;
			wsService.off("stream.updated", onStreamUpdated);
		};
	});

	// ── Live updates: WS events → debounced head refetch (REST is truth) ──
	// lobby.refreshTimer/lobby.headRefreshing + refreshHead/scheduleHeadRefresh live in LobbyState.

	// Local, instant removal for deleted messages (authoritative refetch follows):
	// handleDeleted also lives in LobbyState.
	$effect(() => {
		if (!streamId) return;
		const onMessageCreated = (d: any) => {
			if (d.stream_id !== streamId) return;
			// the agent's reply landed — stop the typing animation (the same
			// composer-target gate the typing pill uses; ChatBox parity)
			if (d.sender_type === "bot" && (!d.topic_id || d.topic_id === lobby.composerTarget)) {
				lobby.typing.onBotReply();
			}
			lobby.scheduleHeadRefresh(streamId, lobby.typesParam);
		};
		const onStatus = (d: { stream_id?: string }) => {
			if (d.stream_id === streamId) lobby.scheduleHeadRefresh(streamId, lobby.typesParam);
		};
		const onDeleted = (d: { stream_id?: string; message_id?: string }) => {
			if (d.stream_id === streamId) lobby.handleDeleted(d);
		};
		// message.moved (2026-10-30) rides the stream channels for non-DMs:
		// moved OUT → drop the row locally (LobbyState.handleMoved);
		// moved IN → the debounced head refresh picks it up.
		const onMoved = (d: { from_stream_id?: string; to_stream_id?: string; message_id?: string }) => {
			if (d.from_stream_id === streamId) lobby.handleMoved(d);
			else if (d.to_stream_id === streamId) lobby.scheduleHeadRefresh(streamId, lobby.typesParam);
		};
		// edits land in the feed on the next head refetch (message rows are
		// live-joined server-side) — refresh so edited content shows
		const onEdited = (d: { stream_id?: string }) => {
			if (d.stream_id === streamId) lobby.scheduleHeadRefresh(streamId, lobby.typesParam);
		};
		// Typing — the SAME handler the topic/DM ChatBox uses, pointed at the
		// composer's current target: humans get a 5s-silence name entry,
		// Sprinty drives the paw pill + the stop-typing failsafe refetch.
		const typingHandler = createTypingHandler({
			typing: lobby.typing,
			topicId: () => lobby.composerTarget,
			currentUserId,
			messages: () => feedMessages as unknown as Message[],
			shouldFollow: () => lobby.atBottom,
			scrollToBottom: () => lobby.scrollToBottom(),
			reload: () => lobby.scheduleHeadRefresh(streamId, lobby.typesParam),
		});
		wsService.on("message.created", onMessageCreated);
		wsService.on("message.edited", onEdited);
		wsService.on("message.deleted", onDeleted);
		wsService.on("message.moved", onMoved);
		wsService.on("topic.status_changed", onStatus);
		wsService.on("topic.updated", onStatus);
		wsService.on("topic.created", onStatus);
		wsService.on("typing_indicator", typingHandler);
		// Reconnect-gap repair (2026-11): publishes landing while the socket
		// was down never replay — one debounced head refetch heals the feed
		// instead of waiting for the next unrelated event.
		const sid = streamId;
		let gapTimer: number | null = null;
		const onReconnected = () => {
			if (gapTimer) clearTimeout(gapTimer);
			gapTimer = window.setTimeout(() => {
				gapTimer = null;
				lobby.scheduleHeadRefresh(sid, lobby.typesParam);
			}, 400);
		};
		wsService.on("connected", onReconnected);
		return () => {
			if (gapTimer) clearTimeout(gapTimer);
			wsService.off("connected", onReconnected);
			wsService.off("message.created", onMessageCreated);
			wsService.off("message.edited", onEdited);
			wsService.off("message.deleted", onDeleted);
			wsService.off("message.moved", onMoved);
			wsService.off("topic.status_changed", onStatus);
			wsService.off("topic.updated", onStatus);
			wsService.off("topic.created", onStatus);
			wsService.off("typing_indicator", typingHandler);
			// typing teardown (ChatBox destroy parity)
			if (lobby.typing.sprintyTypingTimer) clearTimeout(lobby.typing.sprintyTypingTimer);
			for (const entry of Object.values(lobby.typing.typingUsers)) clearTimeout(entry.timer);
			lobby.typing.typingUsers = {};
			lobby.typing.sprintyTyping = false;
			lobby.typing.sprintyStage = "";
			if (lobby.refreshTimer) clearTimeout(lobby.refreshTimer);
		};
	});

	// Typing broadcast: while the composer has a draft, announce typing for
	// its target topic — throttled to one event per 1.5s of activity
	// (ChatBox parity; stopping is left to each viewer's 5s silence timeout).
	// No cleanup: like ChatBox, the pending timer just expires harmlessly.
	let typingEmitTimer: ReturnType<typeof setTimeout> | null = null;
	$effect(() => {
		if (lobby.composerText.trim() && lobby.composerTarget && streamId) {
			if (!typingEmitTimer) {
				wsService.sendTyping(lobby.composerTarget, streamId, true);
				typingEmitTimer = setTimeout(() => (typingEmitTimer = null), 1500);
			}
		}
	});

	// Per composer target (ChatBox per-topic parity): drop stale typing
	// entries when the target changes, and arm the Sprinty background-run
	// watcher so the paw pill survives long runs even where the worker
	// couldn't broadcast (dev memory-channels mode).
	$effect(() => {
		const target = lobby.composerTarget; // tracked — re-armed per target
		lobby.typing.typingUsers = {};
		if (!target) return;
		return lobby.typing.runWatchers(target, {
			shouldFollow: () => lobby.atBottom,
			scrollToBottom: () => lobby.scrollToBottom(),
			reload: () => lobby.scheduleHeadRefresh(streamId, lobby.typesParam),
		});
	});

	// ── Composer reserve sync (ChatBox parity) ───────────────────────────
	// The floating composer is bottom-anchored; a fixed pad in `.feed` let
	// the typing pill / reply banner / staged chips grow it over the
	// newest rows. Publish its real height as --sf-composer-h on the
	// surface root and follow the growth while parked at the bottom.
	$effect(() => {
		if (!lobbyEl) return;
		return createComposerReserve(
			() => lobbyEl,
			() => lobby.atBottom,
			() => lobby.scrollToBottom(),
		);
	});

	// ── F4: document attachments in the lobby composer ──────────────────
	// The pipeline is the shared AttachmentManager on LobbyState (`lobby.files`)
	// — the 📎 picker, the Ctrl+V/Cmd+V paste and the desktop drop all hand it
	// plain File[], and this shell renders the ONE ImageCropModal for it. The
	// feed's `x` quick-key clicks the composer's hidden input through onAttach.
	let fileInputRef: HTMLInputElement | null = $state(null);
	// lobby.stagedAttachments / lobby.files live in LobbyState.

	/** Stage picked/pasted/dropped files onto the pending lobby message. */
	function stageFiles(files: File[]): void {
		void lobby.files.stageFiles(files);
	}

	// removeStagedAttachment lives in LobbyComposer.svelte.

	function openTopic(topicId: string) {
		goto(`/streams/${streamId}/topics/${topicId}`);
	}
</script>

<div class="lobby" class:compact={$composerMode === "compact"} bind:this={lobbyEl}>
	<div class="lobby-center">
		<!-- Filter chips + narrow + call actions + live toggle (LobbyToolbar);
		     the compact unread pill rides the SAME row (right cluster) -->
		<div class="lobby-toolbar-row">
			<LobbyToolbar {lobby} {calls} {topics} {feedTopics} />
			{#if unreadCount > 0}
				<button
					class="toolbar-unread-pill"
					onclick={() => feedApi?.jumpToFirstUnread()}
					title="Jump to the first unread item"
				>
					<span class="ph ph-circle-fill"></span>
					{unreadCount} new
				</button>
			{/if}
		</div>

		<!-- Narrowed banner (LobbyNarrowBanner) -->
		<LobbyNarrowBanner {lobby} {topics} {feedTopics} onOpenTopic={openTopic} />

		<!-- Feed + pill: pill anchors to the feed body, above the composer.
		     LobbyFeed owns the keyboard router + message interactions. -->
		<LobbyFeed
			{lobby}
			{streamId}
			{topics}
			{feedTopics}
			{feedMessages}
			{shortIdMaps}
			bind:editedLocally
			bind:replyTargets
			bind:this={feedApi}
			onOpenTopic={openTopic}
			onAttach={() => fileInputRef?.click()}
		/>

		<!-- F7 v2 composer — same look as the topic-view chat composer;
			     the lobby addition is the topic-target picker on the toolbar row.
			     LobbyComposer owns sending + slash/target logic. -->
		<LobbyComposer
			{lobby}
			{streamId}
			{streamName}
			{topics}
			{feedTopics}
			{feedMessages}
			{shortIdMaps}
			uploadingFiles={lobby.files.uploading}
			bind:fileInputRef
			bind:replyTargets
			onRemoveReply={(id) => (replyTargets = replyTargets.filter((t) => t.id !== id))}
			onSelectMessage={(id) => feedApi?.selectMessage(id)}
			onFiles={stageFiles}
		/>

	</div>

	<!-- All-Seeing Eye rail (LobbyRail) -->
	<LobbyRail {streamId} {lobby} {topics} {stats} {participantsInfo} {feedTopics} />
</div>

<style>
	.lobby {
		flex: 1;
		display: flex;
		min-height: 0;
	}
	.lobby-center {
		flex: 1;
		display: flex;
		flex-direction: column;
		min-width: 0;
		position: relative;
	}
	.lobby-toolbar-row {
		display: flex;
		align-items: center;
		gap: 8px;
	}
	.lobby-toolbar-row :global(.lobby-toolbar) {
		flex: 1;
		min-width: 0;
	}
	.toolbar-unread-pill {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		margin-right: 16px;
		padding: 4px 10px;
		border-radius: 999px;
		border: 1px solid var(--border-subtle);
		background: var(--bg-surface);
		color: var(--text-secondary);
		font-size: 10.5px;
		cursor: pointer;
		white-space: nowrap;
		transition: color 0.15s, border-color 0.15s;
	}
	.toolbar-unread-pill:hover {
		color: var(--text-primary);
		border-color: var(--text-tertiary);
	}
	.toolbar-unread-pill .ph {
		font-size: 7px;
		color: var(--accent, #34d399);
	}

</style>

{#if lobby.files.pendingCrop}
	<!-- ONE crop editor for the whole lobby — picked/pasted/dropped images all
	     pass through it, exactly like the topic chat composer -->
	<ImageCropModal
		file={lobby.files.pendingCrop}
		title="Edit image before sending"
		shape="rect"
		maxSize={2048}
		confirmLabel="Crop & attach"
		secondaryLabel="Attach original"
		busy={lobby.files.uploading}
		onconfirm={(cropped) => lobby.files.acceptCrop(cropped)}
		onuseoriginal={(original) => lobby.files.useOriginal(original)}
		oncancel={() => lobby.files.cancelCrop()}
	/>
{/if}
