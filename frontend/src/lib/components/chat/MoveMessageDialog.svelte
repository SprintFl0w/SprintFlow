<!--
	MoveMessageDialog.svelte — move a message to another stream/topic.

	Native <dialog> via Modal (top layer, OPAQUE panel — user mandate).
	Stream Select → topic Select, both fed by the COALESCED sources
	(streamsApi.getAll / topicsApi.getAll with includeSimple — no raw
	fetches, rides the shared in-flight + TTL caches). The message's
	current topic is excluded everywhere; Confirm calls
	messagesApi.moveMessage (POST /messages/{id}/move, snake_case body)
	and reports the updated message through `onmoved` — the ChatBox then
	drops it locally (its own WS event may race; local removal wins).

	Usage (ChatBox):
		{#if movingMessage}
			<MoveMessageDialog
				message={movingMessage}
				{topicId}
				{streamId}
				onmoved={handleMoved}
				onclose={() => (movingMessage = null)}
			/>
		{/if}
-->
<script lang="ts">
	import Modal from "$lib/components/Modal.svelte";
	import Select from "$lib/components/Select.svelte";
	import { messagesApi, streamsApi, topicsApi } from "$lib/services/api";
	import type { Message, Stream, Topic } from "$lib/types";

	interface Props {
		message: Message;
		/** The topic the message currently lives in — never a valid target. */
		currentTopicId: string;
		/** Seed for the stream picker (the message's own stream). */
		currentStreamId?: string | null;
		/** Called with the server's updated MessageResponse after a move. */
		onmoved?: (message: Message) => void;
		onclose: () => void;
	}

	let { message, currentTopicId, currentStreamId = null, onmoved, onclose }: Props = $props();

	let streams = $state<Stream[]>([]);
	let topics = $state<Topic[]>([]);
	// svelte-ignore state_referenced_locally -- deliberate initial-value seed:
	// the dialog mounts fresh for each move ({#if movingMessage}), so the
	// picker opens on the message's own stream and never needs to track it.
	let streamId = $state<string>(currentStreamId ?? "");
	let topicId = $state("");
	let loadingStreams = $state(false);
	let loadingTopics = $state(false);
	let moving = $state(false);
	let error = $state("");

	// Streams — the coalesced streamsApi.getAll (shared in-flight + TTL with
	// the sidebar; not a new boot request).
	$effect(() => {
		let cancelled = false;
		loadingStreams = true;
		streamsApi
			.getAll()
			.then((list) => {
				if (!cancelled) streams = list;
			})
			.catch(() => {
				if (!cancelled) error = "Could not load streams.";
			})
			.finally(() => {
				if (!cancelled) loadingStreams = false;
			});
		return () => {
			cancelled = true;
		};
	});

	// Topics of the picked stream — the coalesced topicsApi.getAll. A stream
	// switch resets the topic pick (a stale topic id could be invalid).
	$effect(() => {
		const sid = streamId;
		if (!sid) {
			topics = [];
			return;
		}
		let cancelled = false;
		loadingTopics = true;
		topicId = "";
		topicsApi
			.getAll(sid, { includeSimple: true })
			.then((list) => {
				if (!cancelled) topics = list;
			})
			.catch(() => {
				if (!cancelled) error = "Could not load topics.";
			})
			.finally(() => {
				if (!cancelled) loadingTopics = false;
			});
		return () => {
			cancelled = true;
		};
	});

	const TYPE_ICONS: Record<string, string> = {
		task: "📝",
		doc: "📄",
		transcript: "🎙",
		simple: "💬",
	};

	const streamOptions = $derived(
		streams.map((s) => ({ value: s.id, label: s.name, icon: s.icon ?? undefined })),
	);
	const topicOptions = $derived(
		topics
			.filter((t) => t.id !== currentTopicId) // the current topic is never a target
			.map((t) => ({
				value: t.id,
				label: t.subject || `${t.id.slice(0, 8)}…`,
				icon: TYPE_ICONS[t.topic_type ?? "task"] ?? "📝",
			})),
	);

	async function confirm() {
		if (!topicId || moving) return;
		moving = true;
		error = "";
		try {
			const updated = await messagesApi.moveMessage(message.id, topicId);
			onmoved?.(updated);
			onclose();
		} catch (e) {
			error = e instanceof Error ? e.message : "Move failed — try again.";
		} finally {
			moving = false;
		}
	}
</script>

<Modal onclose={() => (moving ? null : onclose())}>
	<div class="move-panel">
		<header class="move-head">
			<i class="ph ph-export" aria-hidden="true"></i>
			<h2>Move message</h2>
		</header>

		<p class="move-context">
			Moving “{(message.content || "").slice(0, 80)}{(message.content ?? "").length > 80 ? "…" : ""}”
		</p>

		<div class="move-field">
			<label for="move-stream">Stream</label>
			<Select
				id="move-stream"
				searchable
				fullWidth
				bind:value={streamId}
				options={streamOptions}
				placeholder={loadingStreams ? "Loading streams…" : "Pick a stream"}
				emptyText="No streams found"
			/>
		</div>

		<div class="move-field">
			<label for="move-topic">Topic</label>
			<Select
				id="move-topic"
				searchable
				fullWidth
				bind:value={topicId}
				options={topicOptions}
				disabled={!streamId || loadingTopics}
				placeholder={
					!streamId
						? "Pick a stream first"
						: loadingTopics
							? "Loading topics…"
							: "Pick a topic"
				}
				emptyText="No topics in this stream"
			/>
		</div>

		{#if error}
			<p class="move-error" role="alert">{error}</p>
		{/if}

		<footer class="move-foot">
			<button class="move-btn ghost" disabled={moving} onclick={onclose}>Cancel</button>
			<button class="move-btn primary" disabled={!topicId || moving} onclick={() => void confirm()}>
				{moving ? "Moving…" : "Move message"}
			</button>
		</footer>
	</div>
</Modal>

<style>
	/* OPAQUE popup rule (2026-10, user mandate) — --popover-tint carries an
	   alpha-1 base layer in every theme. */
	.move-panel {
		display: flex;
		flex-direction: column;
		gap: 12px;
		width: min(460px, calc(100vw - 32px));
		max-height: calc(100dvh - 48px);
		padding: 14px 16px 12px;
		border: 1px solid var(--border-default);
		border-radius: 12px;
		background: var(--popover-tint, var(--bg-surface));
		box-shadow: var(--shadow-lg, 0 24px 64px rgba(0, 0, 0, 0.45));
		overflow: auto;
	}

	.move-head {
		display: flex;
		align-items: center;
		gap: 8px;
		color: var(--text-primary);
	}
	.move-head .ph {
		font-size: 15px;
		color: var(--accent);
	}
	.move-head h2 {
		font-size: 13px;
		font-weight: 600;
		margin: 0;
	}

	.move-context {
		font-size: 11px;
		color: var(--text-tertiary);
		margin: 0;
		overflow: hidden;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
	}

	.move-field {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.move-field label {
		font-size: 10px;
		font-weight: 600;
		letter-spacing: 0.06em;
		text-transform: uppercase;
		color: var(--text-tertiary);
	}

	.move-error {
		font-size: 11px;
		color: var(--danger, #e5484d);
		margin: 0;
	}

	.move-foot {
		display: flex;
		justify-content: flex-end;
		gap: 8px;
		margin-top: 2px;
	}
	.move-btn {
		height: 30px;
		padding: 0 14px;
		font-size: 11.5px;
		font-family: inherit;
		font-weight: 600;
		border-radius: 7px;
		border: 1px solid var(--border-default);
		cursor: pointer;
		transition: background 0.15s, border-color 0.15s;
	}
	.move-btn.ghost {
		background: transparent;
		color: var(--text-secondary);
	}
	.move-btn.ghost:hover:not(:disabled) {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}
	.move-btn.primary {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
	}
	.move-btn.primary:hover:not(:disabled) {
		filter: brightness(1.1);
	}
	.move-btn:disabled {
		opacity: 0.55;
		cursor: not-allowed;
	}
	@media (max-width: 767px) {
		.move-context, .move-error { overflow-wrap: anywhere; }
		.move-foot { flex-wrap: wrap; }
		.move-btn { min-height: var(--tap-min, 40px); height: auto; }
	}
</style>
