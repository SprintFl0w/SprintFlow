<!--
	TranscriptActions — the voice→task toolbar on a meeting-transcript doc.

	Rendered by the topic page when `topic_type === "transcript"`. Three
	actions (2026-09):

	- ✨ Summarize — LLM-summarizes the transcript NOW and posts the
	  structured summary into the thread (same machinery as the automatic
	  end-of-meeting job).
	- 🎯 Action items — extracts action items into real task topics, each
	  linked back to this transcript.
	- 📌 Convert to task — re-types the transcript doc into a `task` topic
	  so it lands on the taskboard (thread stays intact).

	Results arrive as Sprinty bot messages via `message.created`; the
	convert action flips the topic type (the page refetches and this bar
	disappears).
-->
<script lang="ts">
	import { transcriptsApi } from "$lib/services/api";

	interface Props {
		topicId: string;
		streamId: string;
		/** Fired after a successful "Convert to task" so the page refetches. */
		onConverted?: () => void;
	}

	let { topicId, streamId, onConverted }: Props = $props();

	let busy = $state<"summarize" | "actions" | "convert" | null>(null);
	let note = $state("");
	let error = $state("");

	async function run(kind: "summarize" | "actions" | "convert") {
		if (busy) return;
		busy = kind;
		note = "";
		error = "";
		try {
			if (kind === "summarize") {
				const res = await transcriptsApi.summarize(topicId);
				note =
					res.status === "empty"
						? "No transcript lines to summarize yet."
						: "Summary posted into the thread below.";
			} else if (kind === "actions") {
				const res = await transcriptsApi.actionItems(topicId);
				note =
					res.status === "empty"
						? "No transcript lines to convert yet."
						: `${res.created?.length ?? 0} action-item task(s) created — see the thread below.`;
			} else {
				await transcriptsApi.convert(topicId);
				note = "";
				onConverted?.();
			}
		} catch (e: any) {
			error = e?.message ?? "Something went wrong.";
		} finally {
			busy = null;
		}
	}
</script>

<div class="transcript-actions" data-testid="transcript-actions">
	<span class="ta-label"><i class="ph ph-microphone"></i> Meeting transcript</span>
	<div class="ta-buttons">
		<button class="ta-btn" onclick={() => run("summarize")} disabled={busy !== null}>
			<i class="ph ph-sparkle"></i>
			{busy === "summarize" ? "Summarizing…" : "Summarize"}
		</button>
		<button class="ta-btn" onclick={() => run("actions")} disabled={busy !== null}>
			<i class="ph ph-target"></i>
			{busy === "actions" ? "Creating tasks…" : "Action items → tasks"}
		</button>
		<button class="ta-btn convert" onclick={() => run("convert")} disabled={busy !== null}
			title="Re-type this transcript doc as a task — it appears on the taskboard">
			<i class="ph ph-list-checks"></i>
			{busy === "convert" ? "Converting…" : "Convert to task"}
		</button>
	</div>
	{#if note}<span class="ta-note">{note}</span>{/if}
	{#if error}<span class="ta-error">{error}</span>{/if}
</div>

<style>
	.transcript-actions {
		display: flex;
		align-items: center;
		gap: 10px;
		flex-wrap: wrap;
		margin: 0 0 8px;
		padding: 8px 12px;
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
	}

	.ta-label {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 11px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-secondary);
		white-space: nowrap;
	}

	.ta-label i {
		color: var(--accent);
		font-size: 13px;
	}

	.ta-buttons {
		display: flex;
		gap: 6px;
		flex-wrap: wrap;
	}

	.ta-btn {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		background: transparent;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		color: var(--text-secondary);
		font: inherit;
		font-size: 11px;
		padding: 4px 10px;
		cursor: pointer;
		white-space: nowrap;
		transition: color 0.15s, border-color 0.15s, background 0.15s;
	}

	.ta-btn:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 7%, transparent);
	}

	.ta-btn.convert {
		color: var(--accent);
		border-color: color-mix(in srgb, var(--accent) 45%, transparent);
	}

	.ta-btn:disabled {
		opacity: 0.55;
		cursor: default;
	}

	.ta-note {
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	.ta-error {
		font-size: 10.5px;
		color: #f87171;
	}
</style>
