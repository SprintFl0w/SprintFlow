<!--
	TopBarOmnibox.svelte — the omnibox command bar + suggestions dropdown
	of the TopBar (slash commands, Zulip-style operator completion, merged
	live search, inline due-date picker).

	State lives in `OmniState` (./topbar-state.svelte.ts), pure helpers in
	./topbar-omni.ts. Modal-opening commands (/create-*) are delegated to
	TopBar via callbacks so the dialogs stay mounted there.

	KEYBOARD CONTRACT (do not change): `/` focuses the box
	(OMNI_FOCUS_EVENT), typing opens the dropdown (cheat sheet on empty,
	command rows on `/…`, operator rows/completion on `key:` prefixes,
	debounced live search on free text), ArrowUp/ArrowDown move the
	selection, Enter activates the selected row (or runs the raw command /
	search when nothing is selected), Escape closes, Cmd/Ctrl+K opens the
	command palette (handled in TopBar).
-->
<script lang="ts">
	import { tick } from "svelte";
	import { browser } from "$app/environment";
	import { goto } from "$app/navigation";
	import Popover from "$lib/components/Popover.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import { OMNI_FOCUS_EVENT } from "$lib/utils/keyboard-mode.svelte";
	import { topicsApi } from "$lib/services/api";
	import { streamIsSimple } from "$lib/services/stream-options";
	import type { Topic } from "$lib/types";
	import { OmniState } from "./topbar-state.svelte";
	import {
		type Suggestion,
		commandRows,
		operatorRows,
		operatorContext,
		operatorPrefix,
		canonicalOpKey,
		normToken,
		humanize,
		insertTokenIntoQuery,
		parseCreateTopicArgs,
		parseCreateStreamArgs,
		STATUS_VALUES,
		STATUS_ALIASES,
		PRIORITY_VALUES,
		PRIORITY_ALIASES,
		PROGRESS_VALUES,
		PROGRESS_ALIASES,
		DUE_QUICK,
		createTopicViaApi,
		createStreamViaApi,
		fetchStreamSuggestionRows,
		fetchTopicSuggestionRows,
		postHelpIntoTopic,
		fetchOmniSearchRows,
		queryHasStreamOperator,
		ensurePeople,
		ensureStreams,
		ensureSprints,
		type OmniScope,
	} from "./topbar-omni";

	interface Props {
		selectedStream?: string | null;
		selectedTopic?: string | null;
		/** Open the create-topic dialog; a preFill argument prefills it (omitted = leave the current prefill). */
		onCreateTopic?: (preFill?: any) => void;
		onCreateStream?: () => void;
		onCreateUser?: () => void;
		onCreateTeam?: () => void;
	}

	let {
		selectedStream = null,
		selectedTopic = null,
		onCreateTopic = () => {},
		onCreateStream = () => {},
		onCreateUser = () => {},
		onCreateTeam = () => {},
	}: Props = $props();

	const omni = new OmniState();

const SEARCH_DEBOUNCE_MS = 300;

// ── Context scope (2026-10): search defaults to the place you ARE ──────
// Stream page → that stream, topic page → that topic. Dashboard/admin (no
// route context) keep the everything-search. The chip in the bar opts out
// for the session; navigating resets it.
let scopeOff = $state(false);
const availableScope = $derived.by<OmniScope | null>(() => {
	if (selectedTopic) {
		return {
			topicId: selectedTopic,
			streamId: selectedStream ?? undefined,
			label: "this topic",
		};
	}
	if (selectedStream) return { streamId: selectedStream, label: "this stream" };
	return null;
});
const effectiveScope = $derived(scopeOff ? null : availableScope);
$effect(() => {
	// route context changed → the manual opt-out no longer applies
	void selectedStream;
	void selectedTopic;
	scopeOff = false;
});

async function executeCommand(cmd: string, suggestion?: Suggestion) {
	if (suggestion?.type === "hint") return; // informational rows are not clickable
	omni.isOpen = false;
	omni.loading = true;
	omni.error = "";

	try {
		const [command, ...args] = cmd.split(" ");
		const argString = args.join(" ").trim();

		if (command === "/create-topic") {
			if (argString) {
				const parsed = parseCreateTopicArgs(argString);
				if (parsed.valid) {
					await createTopicDirectly(parsed.data);
				} else {
					onCreateTopic({ subject: argString });
				}
			} else {
				onCreateTopic();
			}
		} else if (command === "/create-stream") {
			if (argString) {
				const parsed = parseCreateStreamArgs(argString);
				if (parsed.valid) {
					await createStreamDirectly(parsed.data);
				} else {
					onCreateStream();
				}
			} else {
				onCreateStream();
			}
		} else if (command === "/create-user") {
			onCreateUser();
		} else if (command === "/create-team") {
			onCreateTeam();
		} else if (command === "/list-streams") {
			await listStreamsAsSuggestions();
		} else if (command === "/list-topics") {
			await listTopicsAsSuggestions(argString);
		} else if (command === "/help") {
			showHelp();
		} else if (command === "/goto") {
			if (argString) goto(argString);
		} else if (command === "/search") {
			// Merged search: run the full-text query right here in the
			// omnibox dropdown — no separate results page.
			omni.commandInput = argString;
			omni.isOpen = true;
			if (argString) {
				omni.suggestions = [];
				void runOmniSearch(argString);
			} else {
				omni.suggestions = operatorRows("");
				omni.selectedIndex = -1;
			}
		}
	} catch (e: any) {
		omni.error = e.message || "Command failed";
	} finally {
		omni.loading = false;
	}
}

async function createTopicDirectly(data: any) {
	// Stream Options (2026-11): a simple-mode target stream refuses plain
	// task creation server-side — post the 💬 simple chat topic instead
	// (no priority; simple topics carry no task semantics). The mode rides
	// the coalesced getById cache; this fires on user action only.
	if (data?.stream_id && (await streamIsSimple(String(data.stream_id)))) {
		const { priority: _dropped, ...rest } = data;
		data = { ...rest, topic_type: "simple" };
	}
	const topic = await createTopicViaApi(data);
	goto(`/streams/${topic.stream_id}/topics/${topic.id}`);
}

async function createStreamDirectly(data: any) {
	const stream = await createStreamViaApi(data);
	goto(`/streams/${stream.id}`);
}

/** `/list-streams` — show every stream as a navigable suggestion row. */
async function listStreamsAsSuggestions() {
	await openSuggestions(await fetchStreamSuggestionRows());
}

/**
 * Assign the rows and open the dropdown AFTER the queued
 * `commandInput = ""` effect has flushed — that effect clears the
 * suggestion list and would otherwise win the race against hint paths
 * that resolve synchronously.
 */
async function openSuggestions(rows: Suggestion[]) {
	omni.loading = false;
	await tick();
	omni.suggestions = rows;
	omni.isOpen = true;
	omni.selectedIndex = rows.length ? 0 : -1;
}

/**
 * `/list-topics [stream-name]` — list a stream's topics as navigable rows.
 * Without an argument uses the stream selected in the sidebar.
 */
async function listTopicsAsSuggestions(streamArg: string) {
	await openSuggestions(await fetchTopicSuggestionRows(streamArg, selectedStream || ""));
}

async function showHelp() {
	// "/help" posts the full command reference INTO the open topic (backend
	// executes it as a channel command, visible to everyone). Without an
	// open topic there is no channel to post into — say so instead.
	if (!selectedTopic) {
		omni.error = "Open a topic first — /help posts the command reference into that channel.";
		omni.isOpen = true;
		return;
	}
	try {
		await postHelpIntoTopic(selectedTopic);
	} catch (err) {
		console.error("[Omnibar] /help failed:", err);
		omni.error = "Could not post /help into the topic.";
		omni.isOpen = true;
	}
}

// The due-date picker's month follows the completion state; state lives on
// `omni` (declared above — no TDZ).
$effect(() => {
	if (omni.activeOpKey === "due") {
		if (!omni.pickerMonth) {
			const n = new Date();
			omni.pickerMonth = { y: n.getFullYear(), m: n.getMonth() };
		}
	} else {
		omni.pickerMonth = null;
	}
});

function shiftMonth(delta: number) {
	if (!omni.pickerMonth) return;
	const d = new Date(omni.pickerMonth.y, omni.pickerMonth.m + delta, 1);
	omni.pickerMonth = { y: d.getFullYear(), m: d.getMonth() };
}

/** Completion rows for a half-typed operator value — people (with
 * avatars) for mentions:/from:/sender:/assignee:, streams for
 * in:/stream:/project:, topics for topic:, canonical values for
 * status:/priority:/progress:, quick dates + calendar for due:.
 * Inserted tokens keep the key the user typed. */
async function buildOperatorCompletion(ctx: { key: string; value: string }) {
	const seq = ++omni.seq;
	const typedKey = ctx.key; // spelling the user typed — preserved on insert
	const key = canonicalOpKey(ctx.key);
	const value = ctx.value.trim().replace(/^"(.*)"$/, "$1"); // strip completed quotes
	const quoted = (v: string) => (/\s/.test(v) ? `"${v}"` : v);

	if (key === "from" || key === "mentions" || key === "assignee") {
		const people = await ensurePeople();
		if (seq !== omni.seq) return;
		const needle = value.replace(/^@/, "").toLowerCase();
		const seenIds = new Set<string>();
		const matches = (people ?? [])
			.filter((u) => {
				if (seenIds.has(u.id)) return false; // one row per person
				seenIds.add(u.id);
				return (
					!needle ||
					u.name.toLowerCase().includes(needle) ||
					u.email.toLowerCase().includes(needle)
				);
			})
			.slice(0, 8);
		const rows: Suggestion[] = [
			{
				name: `${typedKey}:me`,
				description:
					key === "from" ? "Messages you sent"
					: key === "mentions" ? "Messages that mention you"
					: "Tasks assigned to you",
				type: "operator",
				op: `${typedKey}:me`,
				group: "People",
			},
			...matches.map((u) => ({
				name: u.name,
				description: u.email,
				type: "user",
				id: u.id,
				avatar_url: u.avatar_url,
				op: `${typedKey}:${quoted(u.name)}`,
				group: "People",
			})),
		];
		omni.suggestions = rows;
		omni.selectedIndex = -1;
	} else if (key === "in") {
		const streams = await ensureStreams();
		if (seq !== omni.seq) return;
		const needle = value.toLowerCase();
		const matches = (streams ?? [])
			.filter((s: any) => !needle || (s.name || "").toLowerCase().includes(needle) || (s.slug || "").toLowerCase().includes(needle))
			.slice(0, 8);
		omni.suggestions = matches.map((s: any) => ({
			name: s.name,
			description: s.description || "Stream",
			type: "operator",
			icon: s.icon || "📁",
			op: `${typedKey}:${quoted(s.name)}`,
			group: "Streams",
		}));
		omni.selectedIndex = -1;
	} else if (key === "topic") {
		if (!value) {
			omni.suggestions = [
				{ name: `${typedKey}:<subject>`, description: "Type a topic subject", type: "operator", op: `${typedKey}:`, group: "Topics" },
			];
			omni.selectedIndex = -1;
			return;
		}
		const topics = (await topicsApi.search(value, 8).catch(() => [] as Topic[])) as Topic[];
		if (seq !== omni.seq) return;
		omni.suggestions = topics.map((t) => ({
			name: t.subject,
			description: "Complete the topic filter",
			type: "operator",
			op: `${typedKey}:${quoted(t.subject)}`,
			group: "Topics",
		}));
		omni.selectedIndex = -1;
	} else if (key === "has") {
		const n = value.toLowerCase();
		omni.suggestions = (["link", "file"] as const)
			.filter((h) => !n || h.startsWith(n))
			.map((h) => ({
				name: `has:${h}`,
				description: h === "link" ? "Messages containing links" : "Messages with attachments",
				type: "operator",
				op: `has:${h}`,
				group: "Filters",
			}));
		omni.selectedIndex = -1;
	} else if (key === "status" || key === "priority" || key === "progress") {
		const vocab =
			key === "status"
				? [...STATUS_VOCAB.status]
				: key === "priority"
					? [...STATUS_VOCAB.priority]
					: [...STATUS_VOCAB.progress];
		const n = normToken(value);
		const matches = vocab.filter((v) => !n || v.startsWith(n));
		omni.suggestions = (matches.length ? matches : vocab).map((v) => ({
			name: `${typedKey}:${v}`,
			description: `${humanize(v)} — ${key} filter`,
			type: "operator",
			op: `${typedKey}:${v}`,
			group: humanize(key).replace(/^\w/, (c) => c.toUpperCase()),
		}));
		omni.selectedIndex = -1;
	} else if (key === "due") {
		const n = normToken(value);
		const hints: Record<string, string> = {
			today: "Due today",
			tomorrow: "Due tomorrow",
			soon: "Due within a week",
			overdue: "Past due and not done",
			none: "No due date set",
		};
		const quick = DUE_QUICK_VOCAB.filter((v) => !n || v.startsWith(n));
		omni.suggestions = quick.map((v) => ({
			name: `due:${v}`,
			description: hints[v] ?? "Due-date filter",
			type: "operator",
			op: `due:${v}`,
			group: "Due date",
		}));
		if (!quick.length) {
			omni.suggestions = [{ name: `due:${value}`, description: "Due on that date", type: "operator", op: `due:${value}`, group: "Due date" }];
		}
		// The calendar renders below the rows while activeOpKey === "due".
		if (!omni.pickerMonth) {
			const now = new Date();
			omni.pickerMonth = { y: now.getFullYear(), m: now.getMonth() };
		}
		omni.selectedIndex = -1;
	} else if (key === "is") {
		const n = value.toLowerCase();
		omni.suggestions = (["task", "doc"] as const)
			.filter((v) => !n || v.startsWith(n))
			.map((v) => ({
				name: `is:${v}`,
				description: v === "task" ? "Task threads only" : "Doc threads only",
				type: "operator",
				op: `is:${v}`,
				group: "Thread type",
			}));
		omni.selectedIndex = -1;
	} else if (key === "sprint") {
		const n = normToken(value);
		const quick = (["current", "active", "none", "any"] as const).filter(
			(v) => !n || v.startsWith(n),
		);
		const hints: Record<string, string> = {
			current: "Topics in the active sprint",
			active: "Alias of current",
			none: "Topics without a sprint",
			any: "Topics with any sprint",
		};
		const rows: Suggestion[] = quick.map((v) => ({
			name: `${typedKey}:${v}`,
			description: hints[v] ?? "Sprint filter",
			type: "operator",
			op: `${typedKey}:${v}`,
			group: "Sprints",
		}));
		const sprints = (await ensureSprints()) ?? [];
		if (seq !== omni.seq) return;
		const needle = value.toLowerCase();
		rows.push(
			...sprints
				.filter((s) => !needle || s.name.toLowerCase().includes(needle))
				.slice(0, 8)
				.map((s) => ({
					name: s.name,
					description: `${s.stream ? s.stream + " · " : ""}${humanize(s.status || "sprint")} sprint`,
					type: "operator",
					op: `${typedKey}:${quoted(s.name)}`,
					group: "Sprints",
				})),
		);
		omni.suggestions = rows;
		omni.selectedIndex = -1;
	}
}

// Vocabularies from the pure module (canonical values + aliases,
// mirrored from the backend Topic model).
const STATUS_VOCAB = {
	status: [...STATUS_VALUES, ...STATUS_ALIASES],
	priority: [...PRIORITY_VALUES, ...PRIORITY_ALIASES],
	progress: [...PROGRESS_VALUES, ...PROGRESS_ALIASES],
};
const DUE_QUICK_VOCAB = DUE_QUICK;

/** Live merged search: messages (+ topics + streams) in the dropdown.
 * Data fan-out + row shaping live in `fetchOmniSearchRows` (topbar-omni);
 * this wrapper owns the seq guard and the dropdown state transitions.
 * The contextual scope (this stream / this topic) rides along — with an
 * explicit "search everything" escape row on top when scoped. */
async function runOmniSearch(query: string) {
	const seq = ++omni.seq;
	omni.loading = true;
	omni.error = "";
	try {
		const { rows, hit } = await fetchOmniSearchRows(query, effectiveScope);
		if (seq !== omni.seq) return;
		const out = availableScope
			? [
					{
						name: scopeOff ? "Search in this place" : "Search everything instead",
						description: scopeOff
							? `Back to ${availableScope.label}`
							: "Leave the contextual scope for this search",
						type: "scope-toggle",
						group: "Search scope",
					} as Suggestion,
					...rows,
				]
			: rows;
		if (hit || availableScope) {
			omni.suggestions = out;
			omni.selectedIndex = hit ? 1 : 0; // first hit pre-highlighted — Enter opens it
		} else {
			omni.suggestions = [{
				name: `No results for “${query}”`,
				description: "Try filters — from: mentions: due: status: priority:",
				type: "hint",
				group: "Results",
			}];
			omni.selectedIndex = -1;
		}
		omni.isOpen = true;
	} catch (e) {
		if (seq === omni.seq) omni.error = e instanceof Error ? e.message : "Search failed";
	} finally {
		if (seq === omni.seq) omni.loading = false;
		omni.searchTimeout = null;
	}
}

/** Rebuild the dropdown for the current input — the single input handler. */
function refreshOmni() {
	if (omni.searchTimeout) {
		clearTimeout(omni.searchTimeout);
		omni.searchTimeout = null;
	}
	omni.activeOpKey = ""; // cleared unless an operator completion is showing
	const trimmed = omni.commandInput.trim();
	if (trimmed.startsWith("/")) {
		omni.suggestions = commandRows(trimmed);
		omni.selectedIndex = -1;
		omni.isOpen = true;
		return;
	}
	if (!trimmed) {
		// Discovery: the operator cheat sheet while the box is empty.
		omni.suggestions = operatorRows("");
		omni.selectedIndex = -1;
		omni.isOpen = true;
		return;
	}
	const ctx = operatorContext(trimmed);
	if (ctx) {
		// Completing an operator's value — mentions:/from: list people,
		// in: lists streams, topic: lists matching topics, status:/
		// priority:/progress: their values, due: quick dates + calendar.
		omni.isOpen = true;
		omni.activeOpKey = canonicalOpKey(ctx.key);
		omni.suggestions = [{ name: "…", description: "Loading suggestions", type: "hint", group: "Suggestions" }];
		omni.selectedIndex = -1;
		void buildOperatorCompletion(ctx);
		return;
	}
	const prefix = operatorPrefix(trimmed);
	if (prefix !== null) {
		omni.isOpen = true;
		omni.suggestions = operatorRows(prefix);
		omni.selectedIndex = -1;
		return;
	}
	// Free text → debounced live search, results in the dropdown.
	omni.isOpen = true;
	omni.selectedIndex = -1;
	const q = trimmed;
	// Immediate feedback: never leave stale rows (e.g. the cheat sheet
	// from focus) on screen while the debounced search is in flight —
	// only results from a previous query are worth keeping.
	const showingResults = omni.suggestions.some(
		(s) => s.type === "message" || s.type === "topic" || s.type === "stream",
	);
	if (!showingResults) {
		omni.suggestions = [{ name: `Searching “${q}”…`, description: "", type: "hint", group: "Search" }];
	}
	omni.searchTimeout = window.setTimeout(() => void runOmniSearch(q), SEARCH_DEBOUNCE_MS);
}

/** Insert an operator token, replacing the half-typed filter token. */
function insertToken(token: string) {
	omni.commandInput = insertTokenIntoQuery(omni.commandInput, token);
	omni.selectedIndex = -1;
	refreshOmni();
	omni.omniInputEl?.focus();
}

function closeOmni() {
	omni.isOpen = false;
	omni.suggestions = [];
	omni.selectedIndex = -1;
	omni.commandInput = "";
	if (omni.searchTimeout) {
		clearTimeout(omni.searchTimeout);
		omni.searchTimeout = null;
	}
}

// Keyboard router: `/` (normal mode) focuses the omnibar.
$effect(() => {
	if (!browser) return;
	const handler = () => omni.omniInputEl?.focus();
	document.addEventListener(OMNI_FOCUS_EVENT, handler);
	return () => document.removeEventListener(OMNI_FOCUS_EVENT, handler);
});

/** Focus handler: open the discovery cheat sheet on an empty box, and
 * re-evaluate typed text only when the dropdown is NOT already showing
 * rows — the modeless Popover refocuses the input when it opens, and a
 * naive refresh there would clobber async rows (/list-streams etc.).
 * The guard checks what is RENDERED (isOpen && rows), not isOpen alone:
 * a Popover-initiated close (outside click) used to leave isOpen stuck
 * true with no dropdown, which bricked focus/arrows/Enter forever. */
function onOmniFocus() {
	if (omni.isOpen && omni.suggestions.length > 0) return;
	if (omni.commandInput.trim()) {
		refreshOmni();
		return;
	}
	omni.suggestions = operatorRows("");
	omni.selectedIndex = -1;
	omni.isOpen = true;
}

function clearOmni() {
	closeOmni();
	// blur so the focus handler does not instantly re-open the sheet
	omni.omniInputEl?.blur();
}

/** Activate a highlighted/clicked dropdown row. */
function activateRow(row: Suggestion) {
	switch (row.type) {
		case "operator":
		case "user":
			if (row.op) insertToken(row.op);
			break;
		case "scope-toggle":
			scopeOff = !scopeOff;
			// re-run the current query under the new scope
			if (omni.commandInput.trim()) void runOmniSearch(omni.commandInput.trim());
			break;
		case "stream":
			closeOmni();
			if (row.stream_id) goto(`/streams/${row.stream_id}`);
			break;
		case "topic":
			closeOmni();
			if (row.stream_id && row.topic_id) goto(`/streams/${row.stream_id}/topics/${row.topic_id}`);
			break;
		case "message":
			// Message hits land ON the message — the ?message= deep link makes
			// ChatBox page back through history and jump to the row instead
			// of opening the parent topic at its newest page (2026-11-11).
			closeOmni();
			if (row.stream_id && row.topic_id && row.id)
				goto(`/streams/${row.stream_id}/topics/${row.topic_id}?message=${row.id}`);
			break;
		case "hint":
			break;
		default:
			void executeCommand(row.name, row);
	}
}

function handleKeyDown(e: KeyboardEvent) {
	if (e.key === "Escape") {
		if (omni.isOpen) {
			e.preventDefault();
			omni.isOpen = false;
		}
		return;
	}
	if (!omni.isOpen) {
		if (e.key === "Enter" && omni.commandInput.trim()) {
			e.preventDefault();
			if (omni.commandInput.trim().startsWith("/")) void executeCommand(omni.commandInput.trim());
			else void runOmniSearch(omni.commandInput.trim());
		}
		return;
	}
	if (e.key === "ArrowDown") {
		e.preventDefault();
		omni.selectedIndex = Math.min(omni.selectedIndex + 1, omni.suggestions.length - 1);
	} else if (e.key === "ArrowUp") {
		e.preventDefault();
		omni.selectedIndex = Math.max(omni.selectedIndex - 1, -1);
	} else if (e.key === "Enter") {
		e.preventDefault();
		const row = omni.suggestions[omni.selectedIndex];
		if (omni.selectedIndex >= 0 && row && row.type !== "hint") {
			activateRow(row);
		} else if (omni.commandInput.trim().startsWith("/")) {
			void executeCommand(omni.commandInput.trim());
		} else if (omni.commandInput.trim()) {
			void runOmniSearch(omni.commandInput.trim());
		}
	}
}
</script>

<div class="omni-wrapper">
    <div class="omni-bar" bind:this={omni.omniBarTrigger}>
      <span class="omni-icon ph ph-magnifying-glass"></span>
      {#if availableScope}
        <button
          type="button"
          class="omni-scope"
          class:off={scopeOff}
          title={scopeOff
            ? `Scope off — searching everything. Click to search ${availableScope.label} only.`
            : `Scoped to ${availableScope.label}. Click to search everything.`}
          onclick={() => {
            scopeOff = !scopeOff;
            if (omni.commandInput.trim()) void runOmniSearch(omni.commandInput.trim());
          }}
        ><span class="ph ph-funnel"></span>{availableScope.label}</button>
      {/if}
      <input
        type="text"
        class="omni-input"
        bind:this={omni.omniInputEl}
        bind:value={omni.commandInput}
        oninput={refreshOmni}
        onfocus={onOmniFocus}
        onkeydown={handleKeyDown}
        placeholder={effectiveScope
          ? `Search in ${effectiveScope.label} — from: mentions: has: …`
          : "Search messages — try from: mentions: in: has:"}
        autocomplete="off"
        spellcheck="false"
      />
      {#if omni.commandInput}
        <button
          type="button"
          class="omni-clear"
          title="Clear search"
          aria-label="Clear search"
          onclick={clearOmni}
        ><i class="ph ph-x"></i></button>
      {/if}
      {#if omni.loading}
        <span class="omni-loading">⏳</span>
      {/if}
      {#if omni.error}
        <span class="omni-error">{omni.error}</span>
      {/if}
    </div>

    <Popover
      open={omni.isOpen && omni.suggestions.length > 0}
      trigger={omni.omniBarTrigger}
      matchWidth
      maxHeight={420}
      modal={false}
      onclose={() => {
        // the Popover closes itself on outside click / dialog close — a
        // one-way `open` expression can't see that. Without syncing here,
        // isOpen stayed stuck true: the cheat sheet never re-opened on
        // refocus and arrows/Enter drove an invisible list.
        omni.isOpen = false;
      }}
    >
      <div class="suggestions-dropdown" role="listbox" aria-label="Search suggestions">
        {#each omni.sections as sec (sec.label + sec.rows[0].index)}
          {#if sec.label}
            <div class="suggestion-group">{sec.label}</div>
          {/if}
          {#each sec.rows as { row, index } (row.name + index)}
            <div
              class="suggestion-item {index === omni.selectedIndex ? 'selected' : ''}"
              class:user-row={row.type === 'user'}
              role="option"
              aria-selected={index === omni.selectedIndex}
              onclick={() => activateRow(row)}
            >
              {#if row.type === 'user'}
                <span class="suggestion-op">{row.op?.split(":")[0] ?? "mentions"}:</span>
                <UserAvatar name={row.name} avatarUrl={row.avatar_url} size={20} colorKey={row.id ?? row.name} profileUser={{ id: row.id ?? row.name, name: row.name, avatar_url: row.avatar_url }} />
                <span class="suggestion-name user-name">{row.name}</span>
                <span class="suggestion-desc">{row.description}</span>
              {:else if row.snippet}
                <span class="suggestion-icon ph ph-chat-text"></span>
                <div class="suggestion-content">
                  <!-- eslint-disable-next-line svelte/no-at-html-tags — escaped in renderSnippet -->
                  <span class="suggestion-snippet">{@html row.snippet}</span>
                  <span class="suggestion-desc">{row.meta} · {row.description}</span>
                </div>
              {:else}
                <span class="suggestion-icon">{row.icon || "⌕"}</span>
                <div class="suggestion-content">
                  <span class="suggestion-name" class:op-name={row.type === 'operator'}>{row.name}</span>
                  <span class="suggestion-desc">{row.description}</span>
                </div>
                {#if row.type === 'ui' || row.type === 'backend'}
                  <span class="suggestion-type">{row.type}</span>
                {/if}
              {/if}
            </div>
          {/each}
        {/each}
        {#if omni.activeOpKey === "due"}
          <div class="due-picker">
            <div class="due-picker-head">
              <button type="button" class="due-nav" aria-label="Previous month" onclick={() => shiftMonth(-1)}>
                <i class="ph ph-caret-left"></i>
              </button>
              <span class="due-month">{omni.pickerLabel}</span>
              <button type="button" class="due-nav" aria-label="Next month" onclick={() => shiftMonth(1)}>
                <i class="ph ph-caret-right"></i>
              </button>
            </div>
            <div class="due-grid due-grid-head">
              {#each ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"] as d (d)}<span>{d}</span>{/each}
            </div>
            <div class="due-grid">
              {#each omni.pickerCells as c (c.iso)}
                <button
                  type="button"
                  class="due-day"
                  class:dim={!c.inMonth}
                  class:today={c.isToday}
                  title={`due:${c.iso}`}
                  onclick={() => insertToken(`due:${c.iso}`)}
                >{c.day}</button>
              {/each}
            </div>
          </div>
        {/if}
      </div>
    </Popover>
</div>

<style>
  .omni-wrapper {
    position: relative;
    /* Expanded omnibox pinned LEFT: starts right after the menu button
       and fills all free space up to the mode badge (no max-width). */
    flex: 1 1 auto;
    min-width: 0;
    margin: 0 4px 0 12px;
  }
  
  .omni-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    background: var(--bg-highlight);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    padding: 3px 9px;
    height: 28px;
    transition: all 0.15s;
  }
  
  .omni-bar:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(110, 86, 207, 0.2);
  }
  
  .omni-icon {
    font-size: 15px;
    color: var(--accent);
    flex-shrink: 0;
    line-height: 1;
  }

  /* Context scope chip (2026-10): "this stream" / "this topic" — the
     omnibox defaults to the place you are; click opts out for the session. */
  .omni-scope {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 0;
    background: var(--accent-dim, rgba(110, 86, 207, 0.12));
    border: 1px solid color-mix(in srgb, var(--accent) 40%, transparent);
    color: var(--accent);
    border-radius: 999px;
    font-size: 9.5px;
    font-weight: var(--font-semibold, 600);
    padding: 1.5px 8px;
    cursor: pointer;
    white-space: nowrap;
    transition: all 0.15s;
  }
  .omni-scope .ph {
    font-size: 10px;
  }
  .omni-scope:hover {
    background: var(--accent);
    color: #fff;
  }
  .omni-scope.off {
    background: var(--bg-highlight);
    border-color: var(--border-default);
    color: var(--text-tertiary);
    text-decoration: line-through;
  }
  
  .omni-clear {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 22px;
    height: 22px;
    padding: 0;
    flex-shrink: 0;
    background: transparent;
    border: none;
    border-radius: 5px;
    color: var(--text-tertiary);
    font-size: 13px;
    cursor: pointer;
  }
  .omni-clear:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  .omni-input {
    flex: 1;
    background: transparent;
    border: none;
    color: var(--text-primary);
    font-size: 12px;
    outline: none;
  }
  
  .omni-input::placeholder {
    color: var(--text-tertiary);
  }
  
  .omni-loading {
    font-size: 13px;
    animation: spin 1s linear infinite;
  }
  
  .omni-error {
    color: var(--status-blocked);
    font-size: 11px;
  }
  
  .suggestions-dropdown {
    /* hosted by the Popover <dialog> (top layer) — panel visuals and
       position come from the dialog; this lays out the rows */
    overflow-y: auto;
    padding: 4px;
  }

  .suggestion-group {
    padding: 7px 10px 3px;
    font-size: 9.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.07em;
    color: var(--text-tertiary);
    user-select: none;
  }

  .suggestion-item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 7px 10px;
    cursor: pointer;
    transition: background 0.12s;
    border-radius: 6px;
  }

  .suggestion-item:hover,
  .suggestion-item.selected {
    background: var(--bg-highlight);
  }

  /* Zulip-style people rows: `mentions:` chip + avatar + name */
  .suggestion-item.user-row {
    border: 1px solid var(--border-subtle);
    margin: 2px 0;
    padding: 5px 10px;
  }
  .suggestion-item.user-row.selected,
  .suggestion-item.user-row:hover {
    border-color: var(--accent);
  }

  /* Inline due-date picker (activeOpKey === "due") */
  .due-picker {
    border-top: 1px solid var(--border-subtle);
    margin-top: 4px;
    padding: 8px 10px 6px;
    user-select: none;
  }
  .due-picker-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-bottom: 6px;
  }
  .due-month {
    font-size: 11.5px;
    font-weight: 700;
    color: var(--text-primary);
  }
  .due-nav {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
    padding: 0;
    background: transparent;
    border: none;
    border-radius: 5px;
    color: var(--text-tertiary);
    font-size: 13px;
    cursor: pointer;
  }
  .due-nav:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }
  .due-grid {
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: 2px;
  }
  .due-grid-head span {
    text-align: center;
    font-size: 9px;
    font-weight: 700;
    text-transform: uppercase;
    color: var(--text-tertiary);
    padding: 2px 0;
  }
  .due-day {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    height: 24px;
    padding: 0;
    background: transparent;
    border: none;
    border-radius: 5px;
    color: var(--text-secondary);
    font-size: 11px;
    cursor: pointer;
  }
  .due-day:hover {
    background: var(--accent-dim, var(--bg-highlight));
    color: var(--text-primary);
  }
  .due-day.dim {
    color: var(--text-tertiary);
    opacity: 0.45;
  }
  .due-day.today {
    box-shadow: inset 0 0 0 1px var(--accent);
    color: var(--accent);
    font-weight: 700;
  }
  .suggestion-op {
    color: var(--accent);
    font-weight: 700;
    font-size: 11.5px;
    flex-shrink: 0;
  }
  .suggestion-name.user-name {
    color: var(--text-primary);
    font-size: 12px;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* Operator rows keep the filter token in accent */
  .suggestion-name.op-name {
    font-family: var(--font-mono, ui-monospace, monospace);
  }

  /* Message rows: highlighted ts_headline snippet over a context line */
  .suggestion-snippet {
    display: block;
    font-size: 11.5px;
    color: var(--text-primary);
    line-height: 1.4;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .suggestion-snippet :global(mark) {
    background: color-mix(in srgb, var(--accent) 40%, transparent);
    color: inherit;
    border-radius: 3px;
    padding: 0 1px;
  }

  .suggestion-name {
    font-weight: 600;
    color: var(--accent);
    font-size: 11px;
    min-width: 100px;
  }

  .suggestion-desc {
    flex: 1;
    color: var(--text-secondary);
    font-size: 11px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  
  .suggestion-type {
    background: var(--bg-surface);
    color: var(--text-tertiary);
    padding: 2px 6px;
    border-radius: 3px;
    font-size: 9.5px;
    text-transform: uppercase;
  }

  @media (max-width: 767px) {
    .omni-wrapper { margin: 0; }
    .omni-input { min-width: 0; }
    .suggestion-name { min-width: 0; overflow-wrap: anywhere; }
    .suggestion-content { flex: 1; min-width: 0; }
    .suggestion-item.user-row { display: grid; grid-template-columns: auto 20px minmax(0, 1fr); align-items: start; gap: 2px 8px; }
    .user-row .suggestion-desc { grid-column: 3; }
    .suggestion-snippet, .suggestion-content .suggestion-desc, .suggestion-name.user-name, .user-row .suggestion-desc {
      display: block;
      min-width: 0;
      white-space: normal;
      overflow-wrap: anywhere;
    }
  }
</style>
