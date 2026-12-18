<!--
	Ask Sprinty — the dashboard hero.

	A clean composer wired to the user's Sprinty assistant DM: every message
	posted in that thread dispatches the agentic bot automatically (DMs with
	Sprinty need no @mention — see the messages controller), and the reply
	streams back over the omni socket's topic channel.

	Visual contract: the conversation body is EXPANDED by default (2026-12
	user ask) — the full thread renders in a bounded scroller on load;
	collapsing tucks it behind the slim last-reply strip (2-line clamp).
	The composer is one bordered field with the send action inside it. The
	resolved DM topic id is handed to the parent (dashboard page) so the
	omni path can subscribe `topic/{id}`.
-->
<script lang="ts">
	import { goto } from "$app/navigation";
	import { dashboardApi, dmsApi, messagesApi } from "$lib/services/api";
	import { wsService } from "$lib/services/websocket";
	import { watchSprintyRuns, sprintyStageLabel, stopSprintyRun, resendSprintyRun, type SprintyRun } from "$lib/services/sprinty-runs";
	import { renderMarkdown } from "$lib/utils/markdown";
	import { mermaidEnhance } from "$lib/utils/mermaid-action";
	import { matchSlashCommands, completeSlashCommand, type ChatCommand } from "$lib/utils/chat-commands";
	import SlashCommandSuggestions from "$lib/components/SlashCommandSuggestions.svelte";
	import CopySourceButton from "$lib/components/CopySourceButton.svelte";
	import type { Message } from "$lib/types";

	interface Props {
		onTopicResolved?: (topicId: string, streamId: string) => void;
	}

	let { onTopicResolved }: Props = $props();

	let sprintyTopicId = $state<string | null>(null);
	let dmStreamId = $state<string | null>(null);
	let thread = $state<Message[]>([]);
	let draft = $state("");
	let sending = $state(false);
	let sprintyTyping = $state(false);
	let sprintyStage = $state("");
	// Flow control (2026-12): the live run id + the last terminal run.
	let sprintyRunId = $state<string | null>(null);
	let sprintyStopping = $state(false);
	let sprintyLastRun = $state<SprintyRun | null>(null);
	let error = $state("");
	let ready = $state(false);
	let composerEl: HTMLDivElement | null = $state(null);
	// Expanded by default (2026-12 user ask): the thread body shows on load
	// instead of the collapsed last-reply strip.
	let expanded = $state(true);
	let threadEl: HTMLDivElement | null = $state(null);
	let safetyTimer: ReturnType<typeof setTimeout> | null = null;
	// bump to force a history refetch (safety net when a realtime frame
	// lands in a subscribe window and is dropped)
	let refetchNonce = $state(0);

	const SUGGESTIONS = ["What's overdue?", "Summarize my sprint", "Who's blocked?"];

	$effect(() => {
		void boot();
		return () => {
			if (safetyTimer) clearTimeout(safetyTimer);
		};
	});

	async function boot() {
		try {
			const bots = await dashboardApi.bots();
			const sprinty =
				bots.find((b) => (b.name ?? "").toLowerCase().includes("sprinty")) ?? bots[0];
			const sprintyUserId = sprinty?.user_id ?? sprinty?.id;
			if (!sprintyUserId) {
				error = "Sprinty is not configured on this server yet.";
				return;
			}
			const dm = await dmsApi.open(sprintyUserId);
			sprintyTopicId = dm.topic_id;
			dmStreamId = dm.stream_id;
			onTopicResolved?.(dm.topic_id, dm.stream_id);
			ready = true;
			await loadThread();
		} catch (e: any) {
			console.error("AskSprinty boot failed:", e);
			// a 403 here is the DM policy (org or Sprinty's team switch) —
			// say why instead of a generic failure
			error = e?.message || "Could not open the Sprinty thread.";
		}
	}

	async function loadThread() {
		if (!sprintyTopicId) return;
		try {
			const page = await messagesApi.getByTopic(sprintyTopicId, 30);
			// The backend returns the newest page NEWEST-FIRST; chat order is
			// oldest at top → newest at bottom. Sort ascending BEFORE slicing
			// so `.slice(-12)` keeps the 12 newest in the right order.
			thread = page.items
				.filter((m) => !m.is_deleted)
				.sort(
					(a, b) =>
						new Date(a.created_at).getTime() - new Date(b.created_at).getTime(),
				)
				.slice(-12);
		} catch (e) {
			console.error("AskSprinty history failed:", e);
		}
	}

	function upsertMessage(msg: Message) {
		if (!msg?.id) return;
		const next = thread.filter((m) => m.id !== msg.id);
		next.push(msg);
		// newest last, bounded
		thread = next.slice(-30);
	}

	// Realtime: replies + typing ride the topic channel the dashboard
	// omni path subscribes once the DM is resolved.
	$effect(() => {
		const onCreated = (data: any) => {
			if (!sprintyTopicId || data.topic_id !== sprintyTopicId) return;
			const payload = data.message;
			if (payload?.id) {
				upsertMessage(payload as Message);
			}
			if (data.sender_type === "bot") {
				sprintyTyping = false;
				sprintyStage = "";
				if (safetyTimer) {
					clearTimeout(safetyTimer);
					safetyTimer = null;
				}
			}
		};
		const onTyping = (data: any) => {
			if (!sprintyTopicId || data.topic_id !== sprintyTopicId) return;
			if (data.sender_type !== "bot") return;
			sprintyTyping = !!data.is_typing;
			if (!sprintyTyping) sprintyStage = "";
		};
		wsService.on("message.created", onCreated);
		wsService.on("typing_indicator", onTyping);
		return () => {
			wsService.off("message.created", onCreated);
			wsService.off("typing_indicator", onTyping);
		};
	});

	// Background-run watcher: keeps the typing note alive across long
	// uncapped agent runs, shows the live stage, refetches on completion.
	$effect(() => {
		const id = sprintyTopicId; // tracked — armed once the DM resolves
		if (!id) return;
		return watchSprintyRuns(
			() => id,
			{
				onActive: (run) => {
					sprintyLastRun = null;
					sprintyRunId = run.job_id;
					sprintyStopping = run.status === "stopping";
					sprintyTyping = true;
					sprintyStage = sprintyStageLabel(run);
				},
				onProgress: (run) => {
					sprintyRunId = run.job_id;
					sprintyStopping = run.status === "stopping";
					sprintyTyping = true;
					sprintyStage = sprintyStageLabel(run);
				},
				onFinished: (run) => {
					sprintyRunId = null;
					sprintyStopping = false;
					sprintyTyping = false;
					sprintyStage = "";
					sprintyLastRun = run;
					if (run.status === "failed" && run.error) {
						error = `Sprinty run failed: ${run.error}`;
					}
					void loadThread();
				},
			}
		);
	});

	// keep the expanded thread pinned to the newest exchange
	$effect(() => {
		void thread.length;
		void sprintyTyping;
		if (expanded && threadEl) threadEl.scrollTop = threadEl.scrollHeight;
	});

	async function send(text?: string) {
		const body = (text ?? draft).trim();
		if (!body || !sprintyTopicId || sending) return;
		sending = true;
		error = "";
		draft = "";
		// reset the hero composer to its rest height after a send
		if (composerEl) {
			const ta = composerEl.querySelector("textarea");
			if (ta) ta.style.height = "";
		}
		try {
			const mine = await messagesApi.create(sprintyTopicId, body);
			upsertMessage(mine);
			// a fresh question collapses the old answer again
			expanded = false;
			// failsafe: if the reply's realtime frame was dropped (subscribe
			// window), refetch the thread once after a generous delay
			if (safetyTimer) clearTimeout(safetyTimer);
			safetyTimer = setTimeout(
				() => {
					if (sprintyTyping || !sprintyTopicId) return;
					const last = thread[thread.length - 1];
					if (last && last.sender_type === "bot") return;
					refetchNonce++;
				},
				12_000,
			);
		} catch (e: any) {
			error = e?.message ?? "Failed to send";
			draft = body;
		} finally {
			sending = false;
		}
	}

	$effect(() => {
		if (refetchNonce > 0) void loadThread();
	});

	// ── Flow control (2026-12): stop the current run / resend the last one ──
	async function stopRun() {
		if (!sprintyTopicId) return;
		sprintyStopping = true;
		sprintyStage = "stopping";
		const jobId = sprintyRunId;
		sprintyRunId = null;
		sprintyTyping = false;
		sprintyStage = "";
		await stopSprintyRun(sprintyTopicId, jobId);
	}

	async function resendRun() {
		if (!sprintyTopicId) return;
		const jobId = sprintyLastRun?.job_id ?? null;
		sprintyLastRun = null;
		error = "";
		sprintyTyping = true;
		sprintyStage = "warming up";
		await resendSprintyRun(sprintyTopicId, jobId);
	}

	function onKeydown(e: KeyboardEvent) {
		// /schedule autocomplete (the one slash family that runs in DMs):
		// ↑↓ navigate, Tab/Enter-on-highlight completes, Esc closes.
		if (slashMatches.length > 0) {
			if (e.key === "ArrowDown" || e.key === "ArrowUp") {
				e.preventDefault();
				const delta = e.key === "ArrowDown" ? 1 : -1;
				const max = slashMatches.length - 1;
				slashIndex = slashIndex === -1 ? (delta === 1 ? 0 : max) : Math.min(max, Math.max(0, slashIndex + delta));
				return;
			}
			if (e.key === "Tab") {
				e.preventDefault();
				const pick = slashMatches[slashIndex === -1 ? 0 : slashIndex];
				if (pick) draft = completeSlashCommand(pick);
				slashIndex = -1;
				return;
			}
			if (e.key === "Enter" && slashIndex >= 0) {
				e.preventDefault();
				const pick = slashMatches[slashIndex];
				if (pick) draft = completeSlashCommand(pick);
				slashIndex = -1;
				return;
			}
			if (e.key === "Escape") {
				slashIndex = -1;
				return;
			}
		}
		if (e.key === "Enter" && !e.shiftKey) {
			e.preventDefault();
			void send();
		}
	}

	// Scheduling is the one slash family the Sprinty DM executes
	// deterministically (MessageService.create) — surface just those
	// (plus /help) so the ask box doesn't advertise task commands that
	// don't apply to a conversation.
	const slashMatches = $derived.by(() => {
		const matches = matchSlashCommands(draft, 8);
		return matches.filter((cmd) => cmd.group === "scheduling" || cmd.name === "/help");
	});
	let slashIndex = $state(-1);
	$effect(() => {
		// a draft change invalidates any keyboard highlight
		void draft;
		slashIndex = -1;
	});

	function pickSlash(cmd: ChatCommand) {
		draft = completeSlashCommand(cmd);
		slashIndex = -1;
	}

	/* HERO COMPOSER (2026-12-18): the input starts tall and grows with the
	   draft up to a cap — an ask box that stays one row tall reads as an
	   afterthought, not the hero. min-height in CSS owns the floor; this
	   only ever RAISES the box (and resets to it on send, below). */
	function autoGrow(el: HTMLTextAreaElement) {
		el.style.height = "auto";
		el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
		if (composerEl) composerEl.dataset.grown = el.scrollHeight > 74 ? "1" : "0";
	}

	const lastAnswer = $derived.by(() => {
		for (let i = thread.length - 1; i >= 0; i--) {
			if (thread[i].sender_type === "bot") return thread[i];
		}
		return null;
	});

	function fmtWhen(iso?: string): string {
		if (!iso) return "";
		const d = new Date(iso);
		const diff = Date.now() - d.getTime();
		if (diff < 60_000) return "just now";
		if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}m ago`;
		if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)}h ago`;
		return d.toLocaleDateString([], { month: "short", day: "numeric" });
	}

	// Optimistic append + realtime echo + refetches can momentarily double
	// a row — the keyed each must never see a duplicate id.
	const visible = $derived.by(() => {
		const seen = new Set<string>();
		const out: Message[] = [];
		for (const m of thread) {
			if (!m?.id || seen.has(m.id)) continue;
			seen.add(m.id);
			out.push(m);
		}
		return out;
	});

	/** Strip markdown to a plain preview line for the collapsed strip. */
	function plainPreview(msg: Message, lines = 2): string {
		const text = (msg.content ?? "")
			.replace(/```[\s\S]*?```/g, " [code] ")
			.replace(/`([^`]+)`/g, "$1")
			.replace(/\*\*([^*]+)\*\*/g, "$1")
			.replace(/\*([^*]+)\*/g, "$1")
			.replace(/^#{1,6}\s+/gm, "")
			.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
			// markdown tables read as pipe soup — separators become dots
			.replace(/\s*\|\s*/g, " · ")
			.replace(/\s+/g, " ")
			.trim();
		const words = text.split(" ");
		const clipped: string[] = [];
		let count = 0;
		for (const w of words) {
			count += w.length + 1;
			if (count > 160) break;
			clipped.push(w);
		}
		void lines;
		return clipped.length < words.length ? `${clipped.join(" ")}…` : text;
	}
</script>

<section class="ask-sprinty" aria-label="Ask Sprinty">
	<div class="head">
		<span class="paw"><i class="ph ph-paw-print"></i></span>
		<div class="who">
			<h2>Ask Sprinty</h2>
			<p>Searches, status and sprints across your projects — data changes stay admin-only.</p>
		</div>
		{#if sprintyTopicId}
			<button
				class="ghost-btn"
				onclick={() => goto(`/streams/${dmStreamId}/topics/${sprintyTopicId}`)}
				title="Open the full conversation"
			>
				Thread <i class="ph ph-arrow-up-right"></i>
			</button>
		{/if}
	</div>

	{#if error}
		<p class="error">{error}</p>
	{:else}
		{#if lastAnswer && !expanded}
			<button class="last-answer" onclick={() => (expanded = true)} title="Show the conversation">
				<i class="ph ph-chat-circle-dots"></i>
				<span class="la-text">
					<span class="la-meta">Last reply · {fmtWhen(lastAnswer.created_at)}</span>
					<span class="la-preview">{plainPreview(lastAnswer)}</span>
				</span>
				<i class="ph ph-caret-down chev"></i>
			</button>
		{/if}

		{#if expanded}
			<div class="thread" bind:this={threadEl}>
				<div class="thread-head">
					<span>{visible.length} message{visible.length === 1 ? "" : "s"}</span>
					<button class="collapse" onclick={() => (expanded = false)}>
						Collapse <i class="ph ph-caret-up"></i>
					</button>
				</div>
				{#each visible as m (m.id)}
					<div class="msg" class:bot={m.sender_type === "bot"}>
						{#if m.sender_type === "bot"}
							<i class="ph ph-paw-print msg-ico"></i>
						{/if}
						<div class="body md-gfm" use:mermaidEnhance>
							{@html renderMarkdown(m.content)}
						</div>
						<span class="msg-copy">
							<!-- Copy source: the RAW markdown (m.content) to the clipboard -->
							<CopySourceButton source={m.content} />
						</span>
					</div>
				{/each}
				{#if sprintyTyping}
					<p class="typing">
						🐾 Sprinty is typing{sprintyStage ? ` · ${sprintyStage}` : ""}<span class="dots"><i></i><i></i><i></i></span>
						<button class="stop-btn" onclick={() => void stopRun()} disabled={sprintyStopping} title="Stop Sprinty">
							<i class="ph ph-stop-circle"></i> Stop
						</button>
					</p>
				{/if}
			</div>
		{:else if sprintyTyping}
			<p class="typing">
				🐾 Sprinty is typing{sprintyStage ? ` · ${sprintyStage}` : ""}<span class="dots"><i></i><i></i><i></i></span>
				<button class="stop-btn" onclick={() => void stopRun()} disabled={sprintyStopping} title="Stop Sprinty">
					<i class="ph ph-stop-circle"></i> Stop
				</button>
			</p>
		{/if}

		{#if sprintyLastRun && (sprintyLastRun.status === "stopped" || sprintyLastRun.status === "failed")}
			<p class="resend-row">
				<span>{sprintyLastRun.status === "stopped" ? "Sprinty was stopped before answering." : "Sprinty couldn't finish that request."}</span>
				<button class="resend-btn" onclick={() => void resendRun()}>
					<i class="ph ph-arrow-clockwise"></i> Resend
				</button>
			</p>
		{/if}

		<div class="composer-wrap">
			{#if slashMatches.length > 0}
				<div class="slash-pop">
					<SlashCommandSuggestions
						suggestions={slashMatches}
						selectedIndex={slashIndex}
						onPick={pickSlash}
						onClose={() => (slashIndex = -1)}
					/>
				</div>
			{/if}
			<div class="composer" bind:this={composerEl}>
				<!-- Breadcrumb names the destination: the Sprinty DM lives under
			     the hidden DM host stream — "Direct Messages › Sprinty". -->
				<textarea
					rows="1"
					placeholder="Direct Messages › Sprinty — ask anything… (/schedule to send later)"
					bind:value={draft}
					onkeydown={onKeydown}
					oninput={(e) => autoGrow(e.currentTarget)}
					disabled={!ready || sending}
				></textarea>
				<button
					class="send"
					onclick={() => send()}
					disabled={!ready || sending || !draft.trim()}
					aria-label="Send to Sprinty"
					title="Send — Enter"
				>
					<i class="ph ph-paper-plane-tilt"></i>
				</button>
			</div>
		</div>

		<div class="chips">
			{#each SUGGESTIONS as s}
				<button class="chip" onclick={() => send(s)} disabled={!ready || sending}>{s}</button>
			{/each}
		</div>
	{/if}
</section>

<style>
	.ask-sprinty {
		/* HERO (2026-12-18): the dashboard's primary surface — larger
		   padding, accent inset bar (the dashboard's visual language), a
		   faint accent wash, bigger type. Was a flat 14px card. */
		background:
			linear-gradient(color-mix(in srgb, var(--accent) 4%, transparent), color-mix(in srgb, var(--accent) 4%, transparent)),
			var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		box-shadow: inset 3px 0 0 var(--accent);
		padding: 20px 22px 16px;
		display: flex;
		flex-direction: column;
		gap: 14px;
	}

	.head {
		display: flex;
		align-items: center;
		gap: 14px;
	}

	.paw {
		width: 44px;
		height: 44px;
		border-radius: 8px;
		background: var(--accent-dim, rgba(110, 86, 207, 0.12));
		border: 1px solid var(--border-subtle);
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 22px;
		color: var(--accent);
		flex-shrink: 0;
	}

	.who {
		flex: 1;
		min-width: 0;
	}

	.who h2 {
		margin: 0;
		font-size: 17px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-primary);
		letter-spacing: -0.01em;
	}

	.who p {
		margin: 3px 0 0;
		font-size: 12px;
		color: var(--text-tertiary);
	}

	.ghost-btn {
		background: transparent;
		border: 1px solid var(--border-subtle);
		color: var(--text-secondary);
		border-radius: 4px;
		padding: 5px 10px;
		font-size: 11px;
		cursor: pointer;
		display: inline-flex;
		align-items: center;
		gap: 5px;
		white-space: nowrap;
		transition: color 0.15s, border-color 0.15s;
	}

	.ghost-btn:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	/* collapsed last-reply strip */
	.last-answer {
		display: flex;
		align-items: center;
		gap: 10px;
		width: 100%;
		text-align: left;
		background: var(--bg-deep);
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		padding: 8px 12px;
		cursor: pointer;
		font: inherit;
		color: var(--text-secondary);
		transition: border-color 0.15s;
	}

	.last-answer:hover {
		border-color: var(--border-default);
	}

	.last-answer > i {
		color: var(--accent);
		font-size: 14px;
		flex-shrink: 0;
	}

	.la-text {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 1px;
	}

	.la-meta {
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.la-preview {
		font-size: 12px;
		color: var(--text-secondary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.chev {
		color: var(--text-tertiary);
		font-size: 12px;
		flex-shrink: 0;
	}

	/* expanded thread */
	.thread {
		max-height: 300px;
		overflow-y: auto;
		display: flex;
		flex-direction: column;
		gap: 10px;
		background: var(--bg-deep);
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		/* NO top padding — the sticky head owns the top edge; with padding
		   + the old `top: -12px` offset the head floated half-outside the
		   scrollport and painted UNDER the first row (the "12 MESSAGES"
		   collision, 2026-12-18). */
		padding: 0 14px 10px;
	}

	.thread-head {
		display: flex;
		justify-content: space-between;
		align-items: center;
		font-size: 10px;
		color: var(--text-tertiary);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		/* sticks INSIDE the scrollport (top: 0) — always fully visible, its
		   own background covering rows that scroll beneath it. */
		position: sticky;
		top: 0;
		background: var(--bg-deep);
		padding: 10px 0 6px;
	}

	.collapse {
		background: none;
		border: none;
		padding: 0;
		font: inherit;
		font-size: 10px;
		letter-spacing: 0.05em;
		text-transform: uppercase;
		color: var(--text-tertiary);
		cursor: pointer;
		display: inline-flex;
		align-items: center;
		gap: 3px;
	}

	.collapse:hover {
		color: var(--text-primary);
	}

	.msg {
		position: relative; /* anchors the hover Copy-source button */
		display: flex;
		gap: 9px;
		font-size: 12px;
	}

	/* Copy source (raw markdown) — hover-revealed at the row's top-right */
	.msg-copy {
		position: absolute;
		top: 0;
		right: 0;
		display: inline-flex;
		opacity: 0;
		transition: opacity 0.15s;
	}
	.msg:hover .msg-copy,
	.msg .msg-copy:focus-within {
		opacity: 1;
	}
	@media (hover: none) and (pointer: coarse) {
		.msg { padding-bottom: 28px; }
		.msg-copy { top: auto; bottom: 0; opacity: 1; }
	}

	.msg .msg-ico {
		color: var(--accent);
		font-size: 13px;
		margin-top: 2px;
		flex-shrink: 0;
	}

	.msg.bot .body {
		flex: 1;
		min-width: 0;
		border-left: 2px solid var(--accent-dim, rgba(110, 86, 207, 0.25));
		padding-left: 10px;
		color: var(--text-secondary);
	}

	.msg.bot {
		flex-direction: row;
	}

	.msg:not(.bot) {
		justify-content: flex-end;
	}

	.msg:not(.bot) .body {
		max-width: 85%;
		background: var(--bg-highlight);
		border-radius: 4px;
		padding: 6px 10px;
		color: var(--text-primary);
	}

	.body :global(p) {
		margin: 0 0 6px;
	}

	.body :global(p:last-child) {
		margin-bottom: 0;
	}

	.body :global(pre) {
		overflow-x: auto;
		font-size: 11px;
	}

	.body :global(ul:not(.task-list)),
	.body :global(ol) {
		margin: 0 0 6px;
		padding-left: 18px;
	}

	.typing {
		margin: 0;
		font-size: 11px;
		color: var(--text-tertiary);
		display: flex;
		align-items: center;
		gap: 8px;
	}

	/* Flow control (2026-12): stop + resend controls */
	.stop-btn {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		padding: 1px 8px;
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		background: transparent;
		color: var(--text-secondary);
		font-size: 10px;
		cursor: pointer;
	}
	.stop-btn i { font-size: 11px; }
	.stop-btn:hover:not(:disabled) {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}
	.stop-btn:disabled { opacity: 0.5; cursor: default; }

	.resend-row {
		margin: 4px 0 0;
		font-size: 11px;
		color: var(--text-tertiary);
		display: flex;
		align-items: center;
		gap: 8px;
	}
	.resend-btn {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		padding: 2px 9px;
		border: none;
		border-radius: 999px;
		background: var(--accent);
		color: var(--text-on-accent, #fff);
		font-size: 10px;
		cursor: pointer;
	}
	.resend-btn i { font-size: 11px; }
	.resend-btn:hover { filter: brightness(1.08); }

	.dots i {
		display: inline-block;
		width: 3px;
		height: 3px;
		margin-left: 3px;
		border-radius: 50%;
		background: currentColor;
		animation: blink 1.2s infinite;
	}

	.dots i:nth-child(2) { animation-delay: 0.2s; }
	.dots i:nth-child(3) { animation-delay: 0.4s; }

	@keyframes blink {
		0%, 60%, 100% { opacity: 0.25; }
		30% { opacity: 1; }
	}

	/* composer: one bordered field, send inside */
	.composer-wrap {
		position: relative;
	}

	/* the "/" autocomplete floats above the composer pill */
	.slash-pop {
		position: absolute;
		bottom: calc(100% + 6px);
		left: 0;
		right: 0;
		z-index: 30;
	}

	.composer {
		display: flex;
		align-items: flex-end;
		gap: 10px;
		background: var(--bg-deep);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 10px 10px 10px 14px;
		transition: border-color 0.15s;
	}

	.composer:focus-within {
		border-color: var(--accent);
	}

	.composer textarea {
		flex: 1;
		resize: none;
		background: transparent;
		border: none;
		color: var(--text-primary);
		padding: 4px 0;
		font: inherit;
		/* HERO SIZE (2026-12-18): starts ~3 rows tall, grows with the draft
		   (autoGrow, cap 200px) instead of a single cramped line. */
		font-size: 13.5px;
		line-height: 1.55;
		min-height: 74px;
		max-height: 200px;
	}

	.composer textarea::placeholder {
		color: var(--text-tertiary);
	}

	.composer textarea:focus {
		outline: none;
	}

	.composer textarea:disabled {
		opacity: 0.5;
	}

	.send {
		width: 36px;
		height: 36px;
		border-radius: 6px;
		border: none;
		background: var(--accent);
		color: var(--text-inverse, #fff);
		font-size: 17px;
		cursor: pointer;
		display: flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		transition: background 0.15s, opacity 0.15s;
	}

	.send:hover:not(:disabled) {
		background: var(--accent-hover, var(--accent));
	}

	.send:disabled {
		opacity: 0.35;
		cursor: default;
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.chip {
		background: transparent;
		border: 1px solid var(--border-subtle);
		color: var(--text-tertiary);
		border-radius: 999px;
		padding: 3px 11px;
		font-size: 11px;
		cursor: pointer;
		transition: color 0.15s, border-color 0.15s;
	}

	.chip:hover:not(:disabled) {
		color: var(--text-secondary);
		border-color: var(--border-default);
	}

	.chip:disabled {
		opacity: 0.5;
		cursor: default;
	}

	.error {
		margin: 0;
		color: var(--status-blocked);
		font-size: 11px;
	}

	/* NARROW DASHBOARD (2026-12-18): sidebar/panels open on a medium screen
	   — tighten the hero chrome by the container's REAL width. */
	@container dashhome (max-width: 760px) {
		.ask-sprinty {
			padding: 16px 14px 14px;
			gap: 12px;
		}
		.paw {
			width: 38px;
			height: 38px;
			font-size: 19px;
		}
		.who h2 {
			font-size: 15px;
		}
		.thread {
			max-height: 240px;
		}
	}
</style>
