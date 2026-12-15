<!--
	CopySourceButton — "copy source" for markdown messages: copies the RAW
	markdown (`message.content`) to the clipboard, so a rendered message can
	be re-posted / edited / quoted as markdown.

	Embedded in EVERY message surface that renders markdown (topic ChatBox
	action strip, lobby feed strips, meeting thread rows, Ask Sprinty rows).
	The `.copy-source` styling is self-contained and byte-matches the
	`.msg-action` strips it sits in; an optional `class` merges for
	positioning wrappers. Renders NOTHING for a blank source
	(attachments-only rows have nothing to copy).
	Feedback: copied → ✓ (accent) for ~1.4s; failed → ✕ (danger red).
-->
<script lang="ts">
	interface Props {
		/** Raw markdown source to copy (the un-rendered message content). */
		source: string;
		/** Tooltip / accessible label (defaults to the copy-source label). */
		title?: string;
		/** Extra classes for embedding contexts (positioning wrappers). */
		class?: string;
	}

	let { source, title = "Copy source (markdown)", class: className = "" }: Props = $props();

	const FEEDBACK_MS = 1400;

	// Declared BEFORE the unmount $effect that closes over them (TDZ rule).
	let state = $state<"idle" | "done" | "failed">("idle");
	let resetTimer: ReturnType<typeof setTimeout> | null = null;

	$effect(() => () => {
		if (resetTimer) clearTimeout(resetTimer);
	});

	function flash(next: "done" | "failed") {
		state = next;
		if (resetTimer) clearTimeout(resetTimer);
		resetTimer = setTimeout(() => (state = "idle"), FEEDBACK_MS);
	}

	async function copySource() {
		flash((await writeClipboard(source)) ? "done" : "failed");
	}

	/** Async Clipboard API when available (secure contexts), else the legacy
	 *  hidden-textarea execCommand path (denied permission / odd hosts). */
	async function writeClipboard(text: string): Promise<boolean> {
		try {
			if (navigator.clipboard?.writeText) {
				await navigator.clipboard.writeText(text);
				return true;
			}
		} catch {
			/* permission rejection — fall through to the legacy path */
		}
		try {
			const ta = document.createElement("textarea");
			ta.value = text;
			ta.setAttribute("readonly", "");
			ta.style.position = "fixed";
			ta.style.opacity = "0";
			ta.style.pointerEvents = "none";
			document.body.appendChild(ta);
			ta.select();
			const ok = document.execCommand("copy");
			ta.remove();
			return ok;
		} catch {
			return false;
		}
	}
</script>

{#if source.trim()}
	<button
		type="button"
		class="copy-source {className}"
		class:done={state === "done"}
		class:failed={state === "failed"}
		title={state === "done" ? "Copied!" : state === "failed" ? "Copy failed" : title}
		aria-label={title}
		onclick={copySource}
	>
		<i class="ph {state === 'done' ? 'ph-check' : state === 'failed' ? 'ph-x' : 'ph-copy'}"></i>
	</button>
{/if}

<style>
	/* Matches the .msg-action strips (ChatMessageActions / LobbyFeed) —
	   self-contained so the button renders identically everywhere it is
	   embedded (strips, thread rows, Ask Sprinty rows). */
	.copy-source {
		background: transparent;
		border: none;
		padding: 0;
		color: var(--text-tertiary);
		width: 22px;
		height: 22px;
		display: grid;
		place-items: center;
		cursor: pointer;
		font-size: 12px;
		border-radius: 4px;
		transition: background 0.15s, color 0.15s;
	}

	.copy-source:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.copy-source.done {
		color: var(--accent);
	}

	.copy-source.failed {
		color: #f43f5e;
	}
</style>
