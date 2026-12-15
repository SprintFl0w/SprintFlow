<!--
	/dsearch — full-text search surface for messages (+ topics).

	Backed by GET /api/messages/search (Postgres websearch tsquery,
	Zulip/Discord-style operators: from: in: topic: has:) and
	GET /api/topics/search. Results deep-link into the owning topic.
-->
<script lang="ts">
	import { page } from "$app/stores";
	import { goto, replaceState } from "$app/navigation";
	import { searchApi, topicsApi, type MessageSearchItem } from "$lib/services/api";
	import { createKeyboardList } from "$lib/utils/keyboard-list.svelte";
	import { registerKeyboardSurface } from "$lib/utils/keyboard-mode.svelte";
	import Popover from "$lib/components/Popover.svelte";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import type { Topic } from "$lib/types";

	let q = $state(($page.url.searchParams.get("q") ?? "").trim());
	let input = $state(q);
	let loading = $state(false);
	let searched = $state(false);
	let error = $state("");
	let messageItems = $state<MessageSearchItem[]>([]);
	let messageTotal = $state(0);
	let topicItems = $state<Topic[]>([]);
	let offset = $state(0);
	let debounceTimer: ReturnType<typeof setTimeout> | null = null;
	let searchInputEl = $state<HTMLInputElement | null>(null);
	let opsOpen = $state(false);
	let opsIndex = $state(-1);

	const LIMIT = 25;

	// Narrow operators — shown by default on focus so discovery doesn't
	// depend on reading a hint line. Selecting one fills the query.
	// The full set the backend parser understands (search_query.py),
	// aliases included — mirrors the omnibox cheat sheet.
	const OPERATORS = [
		{ op: "from:me", hint: "Messages you sent" },
		{ op: "from:@name", hint: "Messages from a user" },
		{ op: "sender:<name>", hint: "Alias of from:" },
		{ op: "in:<stream>", hint: "Restrict to a stream by name or slug" },
		{ op: "stream:<name>", hint: "Alias of in:" },
		{ op: "project:<name>", hint: "Alias of in:" },
		{ op: "topic:<subject>", hint: "Restrict to a topic subject" },
		{ op: "mentions:me", hint: "Messages that mention you" },
		{ op: "mentions:@name", hint: "Messages mentioning a user" },
		{ op: "mention:<name>", hint: "Alias of mentions:" },
		{ op: "has:link", hint: "Messages containing links" },
		{ op: "has:file", hint: "Messages with attachments" },
		// Task-field operators
		{ op: "due:today", hint: "Tasks due today" },
		{ op: "due:soon", hint: "Due within a week" },
		{ op: "due:overdue", hint: "Past due and not done" },
		{ op: "due:none", hint: "No due date set" },
		{ op: "due:2026-09-30", hint: "Due on a date (dd/mm/yyyy works too)" },
		{ op: "status:<value>", hint: "Task status — in_progress, done, open…" },
		{ op: "priority:<value>", hint: "Task priority — urgent…trivial" },
		{ op: "progress:<value>", hint: "Task progress — started…complete" },
		{ op: "assignee:me", hint: "Tasks assigned to you" },
		{ op: "assignee:@name", hint: "Tasks assigned to a user" },
		{ op: "is:doc", hint: "Doc threads only" },
		{ op: "is:task", hint: "Task threads only" },
		{ op: "sprint:current", hint: "Topics in the active sprint" },
		{ op: "sprint:none", hint: "Topics without a sprint" },
		{ op: "sprint:<name>", hint: "Restrict to a sprint by name" },
		{ op: "tag:<name>", hint: "Tasks tagged with… (multi-tag ORs)" },
	] as const;
	const visibleOperators = $derived.by(() => {
		const needle = input.trim().toLowerCase();
		if (!needle) return OPERATORS;
		const lastToken = needle.split(/\s+/).pop() || "";
		if (lastToken.includes(":")) return [];
		return OPERATORS.filter((o) => o.op.startsWith(lastToken));
	});

	function applyOperator(op: string) {
		// Placeholder rows (status:<value>) insert just the key prefix —
		// completion for the value continues from there.
		const token = op.includes("<") ? op.split(":")[0] + ":" : op;
		const trimmed = input.replace(/\s+$/, "");
		const parts = trimmed.split(/\s+/);
		const last = parts[parts.length - 1] ?? "";
		if (trimmed && parts.length > 1 && last && !last.includes(":")) {
			parts[parts.length - 1] = token;
			input = parts.join(" ") + " ";
		} else if (trimmed && last && !last.includes(":") && parts.length === 1) {
			input = token + " ";
		} else {
			input = (trimmed ? trimmed + " " : "") + token + " ";
		}
		opsOpen = false;
		opsIndex = -1;
		searchInputEl?.focus();
	}

	// ts_headline wraps hits in << >> — escape the snippet, then turn the
	// markers into <mark> so user content can never inject HTML.
	function onSearchKeydown(e: KeyboardEvent) {
		if (!opsOpen || visibleOperators.length === 0) {
			onKeydown(e);
			return;
		}
		if (e.key === "ArrowDown") {
			e.preventDefault();
			opsIndex = Math.min(opsIndex + 1, visibleOperators.length - 1);
			return;
		}
		if (e.key === "ArrowUp") {
			e.preventDefault();
			opsIndex = Math.max(opsIndex - 1, 0);
			return;
		}
		if (e.key === "Enter" && opsIndex >= 0) {
			e.preventDefault();
			applyOperator(visibleOperators[opsIndex].op);
			return;
		}
		if (e.key === "Escape") {
			opsOpen = false;
			return;
		}
		onKeydown(e);
	}

	function renderSnippet(raw: string): string {
		const escaped = (raw ?? "")
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;");
		return escaped.replace(/&lt;&lt;/g, "<mark>").replace(/&gt;&gt;/g, "</mark>");
	}

	function fmtDate(iso: string): string {
		try {
			return new Date(iso).toLocaleString(undefined, {
				month: "short",
				day: "numeric",
				hour: "2-digit",
				minute: "2-digit",
			});
		} catch {
			return iso;
		}
	}

	// ── Quick keys: ↑/↓ or j/k over results, Enter opens ──
	type KbEntry =
		| { kind: "topic"; streamId: string; topicId: string }
		| { kind: "message"; streamId: string; topicId: string; messageId: string };
	const kbEntries = $derived.by<KbEntry[]>(() => [
		...topicItems.map((t) => ({ kind: "topic" as const, streamId: t.stream_id, topicId: t.id })),
		...messageItems.map((m) => ({ kind: "message" as const, streamId: m.stream_id, topicId: m.topic_id, messageId: m.id })),
	]);
	const kbList = createKeyboardList<KbEntry>({
		items: () => kbEntries,
		onOpen: (e) => (e.kind === "message" ? openMessage(e.streamId, e.topicId, e.messageId) : openTopic(e.streamId, e.topicId)),
		rowSelector: "[data-kb-row]",
	});
	const kbIndex = $derived(kbList.index);

	async function run(reset: boolean) {
		const query = input.trim();
		if (!query) {
			messageItems = [];
			topicItems = [];
			messageTotal = 0;
			searched = false;
			return;
		}
		loading = true;
		error = "";
		try {
			const nextOffset = reset ? 0 : offset;
			const [msgRes, topicRes] = await Promise.all([
				searchApi.messages(query, { limit: LIMIT, offset: nextOffset }),
				topicsApi.search(query).catch(() => [] as Topic[]),
			]);
			messageItems = reset ? msgRes.items : [...messageItems, ...msgRes.items];
			messageTotal = msgRes.total;
			topicItems = topicRes as Topic[];
			offset = nextOffset + msgRes.items.length;
			searched = true;
			if (q !== query) {
				q = query;
				replaceState(`?q=${encodeURIComponent(query)}`, {});
			}
		} catch (e) {
			error = e instanceof Error ? e.message : "Search failed";
		} finally {
			loading = false;
		}
	}

	function onInput() {
		if (debounceTimer) clearTimeout(debounceTimer);
		debounceTimer = setTimeout(() => run(true), 300);
	}

	function onKeydown(e: KeyboardEvent) {
		// Arrow through the results straight from the query box — the
		// standard search pattern; editing keys stay untouched.
		if (e.key === "ArrowDown") {
			e.preventDefault();
			kbList.move(1);
			return;
		}
		if (e.key === "ArrowUp") {
			e.preventDefault();
			kbList.move(-1);
			return;
		}
		if (e.key === "Enter" && kbList.index >= 0) {
			// selection lives → Enter opens it instead of resubmitting
			e.preventDefault();
			kbList.open();
			return;
		}
		if (e.key === "Enter") {
			if (debounceTimer) clearTimeout(debounceTimer);
			run(true);
		}
	}

	function openTopic(streamId: string, topicId: string) {
		goto(`/streams/${streamId}/topics/${topicId}`);
	}

	/** Message hits land ON the message — the `?message=` deep link makes
	 * ChatBox page back through history (locateDeep) and jump+flash the
	 * row instead of just opening the parent topic at its newest page
	 * (2026-11-11 "search won't jump to location"). */
	function openMessage(streamId: string, topicId: string, messageId: string) {
		goto(`/streams/${streamId}/topics/${topicId}?message=${messageId}`);
	}

	// React to palette-driven navigations to /search?q=… and run the
	// initial search once when the page opens with a query.
	let booted = false;
	$effect(() => {
		const urlQ = ($page.url.searchParams.get("q") ?? "").trim();
		if (!booted) {
			booted = true;
			if (input.trim()) void run(true);
			return;
		}
		if (urlQ && urlQ !== q) {
			input = urlQ;
			q = urlQ;
			void run(true);
		}
	});
	// Routed through the central keyboard router instead of a private
	// window listener (arrows from the query box live in onKeydown above).
	$effect(() => {
		return registerKeyboardSurface({
			id: "search",
			consume: (e) => kbList.consume(e),
		});
	});
</script>

<div class="search-page">
	<!-- App chrome (Sidebar/TopBar) is owned by the (dashboard) root layout. -->
	<div class="search-body">
	<header class="search-head">
		<h1>Search</h1>
		<div class="search-box">
			<span class="ph ph-magnifying-glass search-icon"></span>
			<input
				bind:this={searchInputEl}
				bind:value={input}
				oninput={onInput}
				onfocus={() => (opsOpen = true)}
				onblur={() => setTimeout(() => (opsOpen = false), 150)}
				onkeydown={onSearchKeydown}
				placeholder="Search messages… try from:me in:general has:link"
				autofocus
				data-testid="search-input"
			/>
			{#if opsOpen && visibleOperators.length > 0}
				<ul class="ops-dropdown" data-testid="ops-dropdown">
					{#each visibleOperators as o, i (o.op)}
						<li>
							<button
								type="button"
								class:active={opsIndex === i}
								onmousedown={(e) => e.preventDefault()}
								onclick={() => applyOperator(o.op)}
							>
								<code>{o.op}</code>
								<span class="ops-hint">{o.hint}</span>
							</button>
						</li>
					{/each}
				</ul>
			{/if}
		</div>
		<p class="search-hint">
			Operators: <code>from:me</code> <code>in:project</code> <code>due:soon</code>
			<code>due:30/09/26</code> <code>status:done</code> <code>priority:high</code>
			<code>progress:started</code> <code>assignee:me</code> <code>sprint:current</code>
			<code>is:doc</code>
			<code>has:link</code> — free text supports "quoted phrases", OR and
			-exclusions. <kbd>↑</kbd><kbd>↓</kbd> navigate · <kbd>Enter</kbd> open ·
			<kbd>Esc</kbd> clear.
		</p>
	</header>

	{#if error}
		<div class="search-error">{error}</div>
	{/if}

	{#if searched && !loading}
		<p class="result-count" data-testid="result-count">
			{messageTotal} message{messageTotal === 1 ? "" : "s"}
			{#if topicItems.length}· {topicItems.length} matching topic{topicItems.length === 1 ? "" : "s"}{/if}
		</p>
	{/if}

	{#if topicItems.length}
		<section class="result-section">
			<h2>Topics</h2>
			{#each topicItems as t, i (t.id)}
				<button
					class="topic-row"
					class:kbsel={kbIndex === i}
					data-kb-row
					data-kb-index={i}
					onclick={() => openTopic(t.stream_id, t.id)}
				>
					<span class="topic-subject">{t.subject}</span>
					<!-- Hover = full ISO datetime (date-chip contract) -->
					<span class="topic-meta" title={isoChipTitle(t.updated_at)}>{t.status} · {fmtDate(t.updated_at)}</span>
				</button>
			{/each}
		</section>
	{/if}

	{#if messageItems.length}
		<section class="result-section">
			<h2>Messages</h2>
			{#each messageItems as item, j (item.id)}
				<button
					class="message-row"
					class:kbsel={kbIndex === topicItems.length + j}
					data-kb-row
					data-kb-index={topicItems.length + j}
					onclick={() => openMessage(item.stream_id, item.topic_id, item.id)}
					data-testid="message-result"
				>
					<div class="row-context">
						<span class="row-stream">{item.stream_name}</span>
						<span class="row-sep">/</span>
						<span class="row-topic">{item.topic_subject}</span>
						<span class="row-time" title={isoChipTitle(item.created_at)}>{fmtDate(item.created_at)}</span>
					</div>
					<div class="row-body">
						<span class="row-sender">{item.sender_name ?? "unknown"}:</span>
						<!-- eslint-disable-next-line svelte/no-at-html-tags — escaped above -->
						<span class="row-snippet">{@html renderSnippet(item.snippet)}</span>
					</div>
				</button>
			{/each}
			{#if messageItems.length < messageTotal}
				<button class="load-more" onclick={() => run(false)} disabled={loading}>
					{loading ? "Loading…" : `Load more (${messageTotal - messageItems.length} remaining)`}
				</button>
			{/if}
		</section>
	{:else if searched && !loading && !topicItems.length && !messageTotal}
		<div class="empty" data-testid="search-empty">
			<span class="ph ph-magnifying-glass"></span>
			<p>No results for “{q}”</p>
			<button
				class="create-cta"
				type="button"
				onclick={() => document.dispatchEvent(new CustomEvent("sf-create-topic", { detail: { subject: q.trim() } }))}
				title="Nothing matched — start a topic with this query as the subject"
			>
				<span class="ph ph-plus"></span> Create topic “{q.trim()}”
			</button>
		</div>
	{/if}
	</div>
</div>


<style>
	/* Page root — scrolls inside the hoisted shell's content area. */
	.search-page {
		height: 100%;
		overflow-y: auto;
	}

	.search-hint kbd {
		background: var(--bg-highlight);
		padding: 1px 5px;
		border-radius: 3px;
		font-size: 9px;
		border: 1px solid var(--border-default);
	}

	.search-page {
		display: flex;
		flex: 1;
		min-height: 100vh;
	}
	.search-body {
		max-width: 760px;
		width: 100%;
		margin: 0 auto;
		padding: 24px 20px 60px;
	}
	.search-head h1 {
		font-size: 17px;
		font-weight: 600;
		color: var(--text-primary, #f0f0f3);
		margin: 0 0 12px;
	}
	.search-box {
		display: flex;
		align-items: center;
		gap: 8px;
		border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
		background: var(--bg-surface, rgba(255, 255, 255, 0.03));
		border-radius: 10px;
		padding: 9px 12px;
	}
	.search-box:focus-within {
		border-color: var(--accent, #6e56cf);
	}
	.search-icon {
		color: var(--text-tertiary, #5c5f73);
		font-size: 15px;
	}
	.search-box input {
		flex: 1;
		background: transparent;
		border: none;
		outline: none;
		color: var(--text-primary, #f0f0f3);
		font-size: 13.5px;
	}
	.search-box {
		position: relative;
	}
	.ops-dropdown {
		position: absolute;
		top: calc(100% + 6px);
		left: 0;
		right: 0;
		z-index: 30;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
		list-style: none;
		margin: 0;
		padding: 4px;
		max-height: 300px;
		overflow-y: auto;
	}
	.ops-dropdown button {
		display: flex;
		align-items: center;
		gap: 10px;
		width: 100%;
		padding: 7px 10px;
		background: transparent;
		border: none;
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		cursor: pointer;
		text-align: left;
	}
	.ops-dropdown button:hover,
	.ops-dropdown button.active {
		background: var(--bg-highlight);
	}
	.ops-dropdown code {
		color: var(--accent);
		font-weight: 600;
		flex-shrink: 0;
	}
	.ops-hint {
		color: var(--text-tertiary);
		font-size: 11px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.create-cta {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		margin-top: 14px;
		padding: 8px 14px;
		background: var(--accent-dim);
		border: 1px solid var(--accent);
		border-radius: 8px;
		color: var(--accent);
		font-size: 12px;
		font-weight: 600;
		cursor: pointer;
	}
	.create-cta:hover {
		filter: brightness(1.15);
	}

	.search-hint {
		margin: 8px 2px 0;
		font-size: 11px;
		color: var(--text-tertiary, #5c5f73);
	}
	.search-hint code {
		background: var(--bg-highlight, rgba(255, 255, 255, 0.06));
		border-radius: 4px;
		padding: 1px 5px;
		font-size: 10.5px;
	}
	.search-error {
		margin-top: 16px;
		padding: 10px 12px;
		border-radius: 8px;
		background: color-mix(in srgb, #f87171 14%, transparent);
		color: #f87171;
		font-size: 12.5px;
	}
	.result-count {
		margin: 14px 2px 6px;
		font-size: 12px;
		color: var(--text-tertiary, #5c5f73);
	}
	.result-section h2 {
		font-size: 11px;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--text-tertiary, #5c5f73);
		margin: 18px 2px 8px;
	}
	.topic-row.kbsel,
	.message-row.kbsel {
		outline: 2px solid var(--accent);
		outline-offset: 1px;
	}

	.topic-row,
	.message-row {
		display: block;
		width: 100%;
		text-align: left;
		border: 1px solid var(--border, rgba(255, 255, 255, 0.08));
		background: var(--bg-surface, rgba(255, 255, 255, 0.02));
		border-radius: 8px;
		padding: 9px 12px;
		margin-bottom: 6px;
		cursor: pointer;
		transition: border-color 120ms ease;
	}
	.topic-row:hover,
	.message-row:hover {
		border-color: var(--accent, #6e56cf);
	}
	.topic-subject {
		display: block;
		font-size: 13px;
		font-weight: 600;
		color: var(--text-primary, #f0f0f3);
	}
	.topic-meta {
		display: block;
		margin-top: 2px;
		font-size: 11px;
		color: var(--text-tertiary, #5c5f73);
	}
	.row-context {
		display: flex;
		align-items: baseline;
		gap: 5px;
		font-size: 11px;
		color: var(--text-tertiary, #5c5f73);
		margin-bottom: 4px;
	}
	.row-stream {
		color: var(--accent, #6e56cf);
		font-weight: 600;
	}
	.row-topic {
		color: var(--text-secondary, #8b8fa3);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.row-time {
		margin-left: auto;
		white-space: nowrap;
	}
	.row-body {
		font-size: 12.5px;
		color: var(--text-primary, #f0f0f3);
		line-height: 1.45;
	}
	.row-sender {
		color: var(--text-secondary, #8b8fa3);
		margin-right: 4px;
	}
	.row-snippet :global(mark) {
		background: color-mix(in srgb, var(--accent, #6e56cf) 42%, transparent);
		color: inherit;
		border-radius: 3px;
		padding: 0 1px;
	}
	.load-more {
		display: block;
		margin: 12px auto 0;
		border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
		background: transparent;
		color: var(--text-secondary, #8b8fa3);
		border-radius: 8px;
		padding: 7px 14px;
		font-size: 12px;
		cursor: pointer;
	}
	.load-more:hover {
		border-color: var(--accent, #6e56cf);
		color: var(--text-primary, #f0f0f3);
	}
	.empty {
		margin-top: 48px;
		text-align: center;
		color: var(--text-tertiary, #5c5f73);
	}
	.empty span {
		font-size: 28px;
	}

  @media (max-width: 767px) {
    .search-page { height: 100%; min-height: 0; overflow-y: auto; }
    .search-body { padding: 16px 12px; }
    .ops-hint { min-width: 0; white-space: normal; overflow: visible; overflow-wrap: anywhere; }
    .row-context { flex-wrap: wrap; }
    .row-stream, .row-topic { min-width: 0; overflow-wrap: anywhere; }
    .row-topic { white-space: normal; overflow: visible; }
    .row-time { margin-left: 0; }
    .topic-subject, .row-body { overflow-wrap: anywhere; }
  }
</style>
