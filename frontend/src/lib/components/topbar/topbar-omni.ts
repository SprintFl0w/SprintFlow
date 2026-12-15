/**
 * TopBar omnibox — PURE helpers only (no svelte imports): the operator
 * vocabulary + parsing, suggestion filtering/ranking, snippet/excerpt
 * formatting, create-command argument parsing, due-picker date math and
 * the notification category/filter helpers. All state lives in
 * `topbar-state.svelte.ts`; the UI lives in `TopBarOmnibox.svelte` /
 * `TopBarNotifications.svelte`.
 *
 * ⚠ The operator vocabulary below mirrors the backend search parser
 * (search_query.py) — `from:/sender:/in:/stream:/project:/topic:/
 * mentions:/mention:/has:/due:/status:/priority:/progress:/assignee:/
 * is:/sprint:` — and is shared with the task-board filter bar. Do not
 * rename the operator tokens.
 */
import type { Notification, Topic } from "$lib/types";
import { searchApi, streamSubscriptionsApi, topicsApi, bumpStreamCache } from "$lib/services/api";
import { getApiUrl } from "$lib/api/config";

/** One row of the omnibox dropdown. */
export type Suggestion = {
	name: string;
	description: string;
	/** ui | backend | hint | stream | topic | message | operator | user */
	type?: string;
	id?: string;
	stream_id?: string;
	topic_id?: string;
	icon?: string;
	/** Operator rows: the literal token inserted into the query box. */
	op?: string;
	/** People rows (mentions:/from: completion). */
	avatar_url?: string | null;
	/** Message rows: pre-escaped snippet HTML with <mark> highlights. */
	snippet?: string;
	/** Message rows: "stream / topic · time" context line. */
	meta?: string;
	/** Dropdown section header this row renders under. */
	group?: string;
};

/** Slash commands handled entirely in the UI. */
export const uiCommands = [
	{ name: "/create-topic", description: "Create a new topic", type: "ui" },
	{ name: "/create-stream", description: "Create a new stream", type: "ui" },
	{ name: "/create-user", description: "Create a new user", type: "ui" },
	{ name: "/create-team", description: "Create a new team", type: "ui" },
	{ name: "/search", description: "Search topics and messages", type: "ui" },
	{ name: "/goto", description: "Navigate to a page", type: "ui" },
	{ name: "/help", description: "Show help", type: "ui" },
];

/** Slash commands the backend executes. */
export const backendCommands = [
	{ name: "/list-streams", description: "List all streams", type: "backend" },
	{
		name: "/list-topics",
		description: "List topics by stream",
		type: "backend",
	},
];

/** Slash-command rows (the `/`-prefixed mode of the omnibox). */
export function commandRows(query: string): Suggestion[] {
	const q = query.toLowerCase();
	return [...uiCommands, ...backendCommands]
		.filter(
			(cmd) =>
				cmd.name.includes(q) ||
				cmd.description.toLowerCase().includes(q),
		)
		.slice(0, 8)
		.map((cmd) => ({
			name: cmd.name,
			description: cmd.description,
			type: cmd.type,
			group: "Commands",
		}));
}

// ── Merged full-text search (the /search surface, in-dropdown) ─────────
// Zulip-style operator discovery + completion and live results — the
// omnibox IS the search surface now: no separate results page.
// The full set the backend parser understands (search_query.py), aliases
// included. Placeholder rows insert only the `key:` prefix — completion
// then offers the concrete values (people, streams, topics).
export const OPERATORS: { op: string; hint: string; insert?: string }[] = [
	{ op: "from:me", hint: "Messages you sent" },
	{ op: "from:@name", hint: "Messages from a user", insert: "from:" },
	{ op: "sender:<name>", hint: "Alias of from:", insert: "sender:" },
	{ op: "in:<stream>", hint: "Restrict to a stream by name or slug", insert: "in:" },
	{ op: "stream:<name>", hint: "Alias of in:", insert: "stream:" },
	{ op: "project:<name>", hint: "Alias of in:", insert: "project:" },
	{ op: "topic:<subject>", hint: "Restrict to a topic subject", insert: "topic:" },
	{ op: "mentions:me", hint: "Messages that mention you" },
	{ op: "mentions:@name", hint: "Messages mentioning a user", insert: "mentions:" },
	{ op: "mention:<name>", hint: "Alias of mentions:", insert: "mention:" },
	{ op: "has:link", hint: "Messages containing links" },
	{ op: "has:file", hint: "Messages with attachments" },
	// Task-field operators (status/priority/progress/due/assignee live on
	// the owning topic; the backend applies them to message AND topic hits).
	{ op: "due:today", hint: "Tasks due today" },
	{ op: "due:soon", hint: "Due within a week" },
	{ op: "due:overdue", hint: "Past due and not done" },
	{ op: "due:none", hint: "No due date set" },
	{ op: "due:dd/mm/yyyy", hint: "Due on a date — pick it below", insert: "due:" },
	{ op: "status:<value>", hint: "Task status — in_progress, done, open…", insert: "status:" },
	{ op: "priority:<value>", hint: "Task priority — urgent…trivial", insert: "priority:" },
	{ op: "progress:<value>", hint: "Task progress — started…complete", insert: "progress:" },
	{ op: "assignee:me", hint: "Tasks assigned to you" },
	{ op: "assignee:@name", hint: "Tasks assigned to a user", insert: "assignee:" },
	{ op: "is:doc", hint: "Doc threads only" },
	{ op: "is:task", hint: "Task threads only" },
	{ op: "sprint:current", hint: "Topics in the active sprint" },
	{ op: "sprint:none", hint: "Topics without a sprint" },
	{ op: "sprint:<name>", hint: "Restrict to a sprint by name", insert: "sprint:" },
	{ op: "tag:<name>", hint: "Tasks tagged with… (multi-tag ORs)", insert: "tag:" },
];

/** Operator keys the completion menus cover (incl. backend aliases). */
export const OP_KEYS = ["from", "sender", "in", "stream", "project", "topic", "mention", "mentions", "has", "due", "deadline", "status", "state", "priority", "prio", "progress", "assignee", "assigned", "is", "type", "sprint"];

/** Canonical vocabularies mirrored from the backend Topic model. */
export const STATUS_VALUES = ["not_started", "in_progress", "review", "blocked", "completed", "deployed", "cancelled"];
export const STATUS_ALIASES = ["open", "active", "todo", "wip", "done"];
export const PRIORITY_VALUES = ["urgent", "high", "normal", "low", "trivial"];
export const PRIORITY_ALIASES = ["critical", "p0", "p1", "p2", "p3"];
export const PROGRESS_VALUES = ["empty", "started", "progressing", "mostly_done", "complete"];
export const PROGRESS_ALIASES = ["done"];
export const DUE_QUICK = ["today", "tomorrow", "soon", "overdue", "none"];

/** Fold a typed operator value the same way the backend normalizes. */
export function normToken(v: string): string {
	return v.trim().toLowerCase().replace(/[\s-]+/g, "_");
}

export function humanize(v: string): string {
	return v.replace(/_/g, " ");
}

export function canonicalOpKey(key: string): string {
	return key === "sender" ? "from"
		: key === "stream" || key === "project" ? "in"
		: key === "mention" ? "mentions"
		: key;
}

export function operatorRows(prefix: string): Suggestion[] {
	const p = prefix.trim().toLowerCase();
	return OPERATORS.filter((o) => !p || o.op.toLowerCase().startsWith(p)).map((o) => ({
		name: o.op,
		description: o.hint,
		type: "operator",
		op: o.insert ?? o.op,
		group: "Search filters",
	}));
}

/** Whitespace tokenizer that keeps "quoted segments" intact —
 * `sprint:"Sprint Sep 17"` is ONE token, not four. */
export function omniTokens(input: string): string[] {
	return input.match(/(?:[^\s"]+|"[^"]*")+/g) ?? [];
}

/** "mentions:aur" → { key: "mentions", value: "aur" }; null when the last token is not an operator. */
export function operatorContext(input: string): { key: string; value: string } | null {
	const tokens = omniTokens(input);
	const token = tokens[tokens.length - 1] ?? "";
	const m = token.match(/^([A-Za-z_]+):(.*)$/);
	if (!m) return null;
	const key = m[1].toLowerCase();
	if (!OP_KEYS.includes(key)) return null;
	return { key, value: m[2] };
}

/** Partial operator key without the colon yet ("men"); "" when the box
 * ends in a space; null when the token cannot be an operator (free text).
 * An EXACT key ("sprint", "in", "from"…) is deliberately free text — the
 * colon is the explicit filter entry, and those words are common search
 * terms. */
export function operatorPrefix(input: string): string | null {
	const tokens = omniTokens(input);
	const token = (tokens[tokens.length - 1] ?? "").toLowerCase();
	if (!token || token.includes(":")) return null;
	if (OP_KEYS.includes(token)) return null;
	if (!OP_KEYS.some((k) => k.startsWith(token))) return null;
	return token;
}

/** ts_headline wraps hits in << >> — escape the snippet, strip the common
 * markdown noise (links → label, bold, inline code) without touching the
 * << >> markers, then turn the markers into <mark> so user content can
 * never inject HTML. */
export function renderSnippet(raw: string): string {
	const escaped = (raw ?? "")
		.replace(/&/g, "&amp;")
		.replace(/</g, "&lt;")
		.replace(/>/g, "&gt;");
	const cleaned = escaped
		.replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
		.replace(/\*\*([^*]+)\*\*/g, "$1")
		.replace(/__([^_]+)__/g, "$1")
		.replace(/`([^`]+)`/g, "$1")
		.replace(/^#{1,6}\s+/gm, "")
		.replace(/^&gt;\s?/gm, "");
	return cleaned.replace(/&lt;&lt;/g, "<mark>").replace(/&gt;&gt;/g, "</mark>");
}

/** Plaintext one-liner from raw markdown message content. */
export function plainExcerpt(content: string): string {
	const one = (content ?? "")
		.replace(/```[\s\S]*?```/g, " [code] ")
		.replace(/`([^`]+)`/g, "$1")
		.replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
		.replace(/\*\*([^*]+)\*\*/g, "$1")
		.replace(/__([^_]+)__/g, "$1")
		.replace(/^#+\s+/gm, "")
		.replace(/^>\s?/gm, "")
		.replace(/\s+/g, " ")
		.trim();
	return one.length > 90 ? one.slice(0, 89) + "…" : one;
}

export function fmtAgo(iso: string): string {
	try {
		const diff = Date.now() - new Date(iso).getTime();
		const m = Math.floor(diff / 60000);
		if (m < 1) return "just now";
		if (m < 60) return `${m}m ago`;
		const h = Math.floor(m / 60);
		if (h < 24) return `${h}h ago`;
		const d = Math.floor(h / 24);
		if (d < 30) return `${d}d ago`;
		return new Date(iso).toLocaleDateString();
	} catch {
		return "";
	}
}

/** Strip operator tokens (from: in:"X" topic: has: …) — only the message
 * search endpoint parses them; topics/streams search on free text alone. */
export function freeTextOnly(q: string): string {
	return q
		.replace(/[A-Za-z_]+:(?:"[^"]*"|\S*)/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

export function parseCreateTopicArgs(args: string): { valid: boolean; data: any } {
	const parts = args.split(/\s+/);
	if (parts.length === 0) return { valid: false, data: {} };
	const subject = parts[0];
	const stream = parts[1];
	const priority = parts[2] || "high";
	const validPriorities = ["urgent", "high", "normal", "low", "trivial"];
	if (!validPriorities.includes(priority)) return { valid: false, data: {} };
	return { valid: true, data: { subject, stream_id: stream, priority } };
}

export function parseCreateStreamArgs(args: string): { valid: boolean; data: any } {
	const parts = args.split(/\s+/);
	if (parts.length === 0) return { valid: false, data: {} };
	return { valid: true, data: { name: parts[0], icon: parts[1] || "📁" } };
}

// ── Due-date picker (inline calendar, activeOpKey === "due") ───────────

export function fmtIso(d: Date): string {
	const p = (n: number) => String(n).padStart(2, "0");
	return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** "September 2026" style header for the viewed month. */
export function duePickerLabel(month: { y: number; m: number }): string {
	return new Date(month.y, month.m, 1).toLocaleString(undefined, { month: "long", year: "numeric" });
}

export interface DuePickerCell {
	iso: string;
	day: number;
	inMonth: boolean;
	isToday: boolean;
}

/** 6-week (42-cell) Sunday-start grid for the viewed month. */
export function duePickerCells(month: { y: number; m: number }): DuePickerCell[] {
	const first = new Date(month.y, month.m, 1);
	const start = new Date(first);
	start.setDate(1 - first.getDay()); // back to Sunday — 6-week grid
	const todayIso = fmtIso(new Date());
	const cells: DuePickerCell[] = [];
	for (let i = 0; i < 42; i++) {
		const d = new Date(start);
		d.setDate(start.getDate() + i);
		cells.push({
			iso: fmtIso(d),
			day: d.getDate(),
			inMonth: d.getMonth() === month.m,
			isToday: fmtIso(d) === todayIso,
		});
	}
	return cells;
}

/** Insert an operator token into the query, replacing the half-typed
 * filter token — or appending after trailing whitespace. Pure: returns
 * the new query string. */
export function insertTokenIntoQuery(raw: string, token: string): string {
	const trimmed = raw.replace(/\s+$/, "");
	const hadTrailingSpace = /\s$/.test(raw) && trimmed.length > 0;
	const parts = trimmed.split(/\s+/).filter(Boolean);
	if (parts.length && !hadTrailingSpace) {
		parts[parts.length - 1] = token;
	} else {
		parts.push(token);
	}
	return parts.join(" ") + " ";
}

// ── Notification categories (one button per type) ─────────────────────
// mention → "@" button; call_* → phone button; everything else → bell.

export const CALL_NOTIF_PREFIX = "call";

/**
 * Which notification surface the bar is showing — every button on the
 * notification bar represents ONE notification type:
 *   "mentions" — (@) messages that @mentioned the user
 *   "general"  — (bell) every other notification (assignments, invites,
 *                sprint starts, status changes, bot alerts, …)
 *   "calls"    — (phone) ongoing calls (grouped by stream) + call activity
 */
export type NotifPanel = "mentions" | "general" | "calls";

export function notifCategory(type: string): NotifPanel {
	if (type === "mention") return "mentions";
	if (type.startsWith(CALL_NOTIF_PREFIX)) return "calls";
	return "general";
}

/** Notification rows for one button, unread first then newest. */
export function notifsForPanel(items: Notification[], panel: NotifPanel): Notification[] {
	const rows = items.filter((n) => notifCategory(n.type) === panel);
	return [...rows].sort((a, b) => {
		if (a.is_read !== b.is_read) return a.is_read ? 1 : -1;
		return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
	});
}

/** Unread count for one notification button's category. */
export function unreadCount(items: Notification[], panel: NotifPanel): number {
	return items.filter((n) => !n.is_read && notifCategory(n.type) === panel).length;
}

export function notifTime(dateStr: string): string {
	const diff = Date.now() - new Date(dateStr).getTime();
	const minutes = Math.floor(diff / 60000);
	if (minutes < 1) return "just now";
	if (minutes < 60) return `${minutes}m ago`;
	const hours = Math.floor(minutes / 60);
	if (hours < 24) return `${hours}h ago`;
	return new Date(dateStr).toLocaleDateString();
}

export const NOTIF_ICONS: Record<string, string> = {
	// mention rows render the @ badge explicitly (notif-icon-at) so the
	// icon matches the (@) button that represents them
	message_new: "📩",
	// someone >>ref-ed one of your messages (reply notifications, 2026-11)
	reply: "↩️",
	topic_status_changed: "🔄",
	topic_progress_changed: "📊",
	topic_assigned: "🙋",
	stream_added: "👥",
	sprint_started: "🚀",
	// end-of-sprint sweep (2026-11): T-1d announce + owner prompt, T+1d
	// auto-close rolling into the next sprint
	sprint_closing: "⏳",
	sprint_close_prompt: "🏁",
	sprint_auto_closed: "⚙️",
	// sprint automation (2026-11): Sprinty asks each assigned person to
	// check in before the close + the lead/SU remaining-unchecked report
	sprint_checkin_request: "🐾",
	sprint_closing_unchecked: "📋",
	// bot alert types (Sprinty)
	task_completed: "✅",
	task_blocked: "🚫",
	task_assigned: "👤",
	bot_alert: "🔔",
};

/** Badge label — capped so two digits never blow the button up. */
export function badgeCount(n: number): string {
	return n > 9 ? "9+" : String(n);
}

// ── Omnibox API loaders + command fetchers ────────────────────────────
// The data side of the omnibox: raw fetches, session-cached completion
// sources and the search row builder. NO svelte imports and NO dropdown
// state here — `TopBarOmnibox.svelte` owns navigation (goto), the
// `OmniState` sequencing (seq/loading/error) and openSuggestions().

/** Bearer header for the raw fetches below (no token = anonymous). */
export function authHeader(): Record<string, string> {
	const token = localStorage.getItem("token");
	const headers: Record<string, string> = {};
	if (token) headers["Authorization"] = `Bearer ${token}`;
	return headers;
}

/** `/create-topic <args>` — POST the topic, return the created record
 * (the component navigates to it). Throws when unauthenticated. */
export async function createTopicViaApi(data: any): Promise<{ stream_id: string; id: string }> {
	const token = localStorage.getItem("token");
	if (!token) throw new Error("Not authenticated");
	const res = await fetch(getApiUrl("/topics"), {
		method: "POST",
		headers: {
			"Content-Type": "application/json",
			Authorization: `Bearer ${token}`,
		},
		body: JSON.stringify(data),
	});
	if (!res.ok) throw new Error(`Failed to create topic: ${await res.text()}`);
	return res.json();
}

/** `/create-stream <args>` — POST the stream, return the created record. */
export async function createStreamViaApi(data: any): Promise<{ id: string }> {
	const token = localStorage.getItem("token");
	if (!token) throw new Error("Not authenticated");
	const res = await fetch(getApiUrl("/streams"), {
		method: "POST",
		headers: {
			"Content-Type": "application/json",
			Authorization: `Bearer ${token}`,
		},
		body: JSON.stringify(data),
	});
	if (!res.ok) throw new Error(`Failed to create stream: ${await res.text()}`);
	const stream = await res.json();
	// Realtime fix (2026-12): the POST is a raw fetch — drop the coalesced
	// /streams entry so the sidebar's `stream.created`-driven loadStreams()
	// cannot be swallowed by the 4s TTL and serve the pre-create list.
	bumpStreamCache();
	return stream;
}

/**
 * `/list-streams` rows — every stream as a navigable suggestion row.
 * (Previously this just jumped to /dashboard without listing anything.)
 */
export async function fetchStreamSuggestionRows(): Promise<Suggestion[]> {
	const res = await fetch(getApiUrl("/streams?pageSize=100"), { headers: authHeader() });
	if (!res.ok) throw new Error("Failed to list streams");
	const data = await res.json();
	// Hide the DM host stream — DMs surface in the DIRECT MESSAGES section.
	const items: any[] = (data.items || data || []).filter(
		(s: any) => s.slug !== "direct-messages",
	);
	return items.length
		? items.map((s: any) => ({
				name: s.name,
				description: `Stream${s.description ? " · " + s.description : ""}`,
				type: "stream",
				id: s.id,
				stream_id: s.id,
				icon: "📁",
			}))
		: [{ name: "No streams yet", description: "Create one with /create-stream", type: "hint" }];
}

/**
 * `/list-topics [stream-name]` rows — a stream's topics as navigable rows.
 * Without an argument uses the stream selected in the sidebar
 * (`fallbackStreamId`). Returns hint rows for the no-match/no-stream cases.
 */
export async function fetchTopicSuggestionRows(
	streamArg: string,
	fallbackStreamId: string,
): Promise<Suggestion[]> {
	const headers = authHeader();

	let streamId = fallbackStreamId || "";
	let streamName = "selected stream";
	if (streamArg) {
		const res = await fetch(
			getApiUrl(`/streams?searchString=${encodeURIComponent(streamArg)}&pageSize=50`),
			{ headers },
		);
		const data = await res.json();
		const items: any[] = data.items || [];
		const match =
			items.find((s: any) => s.name.toLowerCase() === streamArg.toLowerCase()) ||
			items[0];
		if (!match) {
			return [
				{
					name: `No stream matching "${streamArg}"`,
					description: "Try /list-streams to see all streams",
					type: "hint",
				},
			];
		}
		streamId = match.id;
		streamName = match.name;
	}
	if (!streamId) {
		return [
			{ name: "Pick a stream", description: "Usage: /list-topics <stream-name>", type: "hint" },
		];
	}

	const res = await fetch(getApiUrl(`/topics?stream_id=${streamId}&pageSize=100`), { headers });
	const data = await res.json();
	const topics: any[] = data.items || [];
	return topics.length
		? topics.map((t: any) => ({
				name: t.subject,
				description: `Topic in ${streamName}${t.status ? " · " + t.status.replace(/_/g, " ") : ""}`,
				type: "topic",
				id: t.id,
				stream_id: t.stream_id,
				topic_id: t.id,
				icon: "📝",
			}))
		: [{ name: "No topics in this stream", description: streamName, type: "hint" }];
}

/** "/help" body — post the command reference INTO the open topic (backend
 * executes it as a channel command, visible to everyone). Throws on
 * failure; the component maps that to the omnibox error line. */
export async function postHelpIntoTopic(topicId: string): Promise<void> {
	const t = localStorage.getItem("token");
	const headers: Record<string, string> = { "Content-Type": "application/json" };
	if (t) headers["Authorization"] = `Bearer ${t}`;
	const res = await fetch(getApiUrl(`/messages/topics/${topicId}`), {
		method: "POST",
		headers,
		body: JSON.stringify({ content: "/help" }),
	});
	if (!res.ok) throw new Error(await res.text());
}

/** Lazily-loaded completion sources (cached for the session).
 *  perf(2026-10-25 boot-burst): the people list now rides the SAME
 *  coalesced loader the mention autocomplete uses — the omnibox used to
 *  fire its own /users/public walk in the same boot burst. */
let peopleCache: { id: string; name: string; email: string; avatar_url: string | null }[] | null = null;
export async function ensurePeople() {
	if (peopleCache) return peopleCache;
	try {
		const { fetchUsers } = await import("$lib/utils/mentions");
		const items = await fetchUsers();
		peopleCache = items.map((u) => ({
			id: u.id,
			// Display name = profile name; username is for login/mentions only.
			name: u.name || u.email,
			email: u.email ?? "",
			avatar_url: u.avatarUrl ?? null,
		}));
	} catch {
		peopleCache = [];
	}
	return peopleCache;
}

let streamsCache: any[] | null = null;
export async function ensureStreams() {
	if (streamsCache) return streamsCache;
	try {
		const token = localStorage.getItem("token");
		const res = await fetch(
			getApiUrl("/streams?pageSize=1000"),
			{ headers: token ? { Authorization: `Bearer ${token}` } : {} },
		);
		const data = await res.json();
		// Hide the DM host stream — DMs surface in the DIRECT MESSAGES section.
		streamsCache = (data.items || data || []).filter((s: any) => s.slug !== "direct-messages");
	} catch {
		streamsCache = [];
	}
	return streamsCache;
}

/** All sprints across the user's subscribed streams, cached per session —
 * the sprints endpoint is per-stream, so walk subscriptions once. */
let sprintsCache: { id: string; name: string; status: string; stream: string }[] | null = null;
export async function ensureSprints() {
	if (sprintsCache) return sprintsCache;
	try {
		const subs = await streamSubscriptionsApi.mySubscriptions();
		const streamIds = (subs.streams || []).map((s) => s.stream_id).filter(Boolean).slice(0, 15);
		const lists = await Promise.all(
			streamIds.map((id: string) =>
				fetch(getApiUrl(`/streams/${id}/sprints`), {
					headers: { Authorization: `Bearer ${localStorage.getItem("token") ?? ""}` },
				})
					.then((r) => (r.ok ? r.json() : { sprints: [] }))
					.catch(() => ({ sprints: [] })),
			),
		);
		const streamNameById = new Map(
			(streamsCache ?? []).map((s: any) => [s.id as string, s.name as string]),
		);
		const seen = new Set<string>();
		sprintsCache = lists
			.flatMap((d: any) => d.sprints || [])
			.filter((s: any) => {
				if (seen.has(s.sprint_id)) return false;
				seen.add(s.sprint_id);
				return true;
			})
			.map((s: any) => ({
				id: s.sprint_id,
				name: s.name,
				status: s.status,
				stream: streamNameById.get(s.stream_id) || "",
			}));
	} catch {
		sprintsCache = [];
	}
	return sprintsCache;
}

export type OmniSearchRows = { rows: Suggestion[]; hit: boolean };

/** Where the current search is scoped to (2026-10): the omnibox defaults
 *  to the place the user IS — stream page → that stream, topic page →
 *  that topic — while dashboard/admin surfaces (no route context) search
 *  everything. Explicit `in:`/`stream:`/`project:` operators in the query
 *  name their own scope, so the contextual scope is never double-applied. */
export interface OmniScope {
	/** Stream to scope messages + topic hits to. */
	streamId?: string;
	/** Topic to scope message hits to (topic pages). */
	topicId?: string;
	/** Human label for the scope chip ("this stream"). */
	label: string;
}

/** True when the query already names its own stream scope — passing the
 *  contextual stream_id too would AND them into zero results. */
export function queryHasStreamOperator(query: string): boolean {
	return /(?:^|\s)(?:in|stream|project):/.test(query);
}

/** Live merged search data: messages (+ topics + streams) fan-out and the
 *  deduped, grouped suggestion rows. Pure data — the component applies the
 *  seq guard and assigns `omni.suggestions`/`selectedIndex` from `hit`. */
export async function fetchOmniSearchRows(
	query: string,
	scope?: OmniScope | null,
): Promise<OmniSearchRows> {
	const headers = authHeader();
	const freeText = freeTextOnly(query);
	const scoped = scope && !queryHasStreamOperator(query) ? scope : null;
	const [msgRes, topicRes, streamData] = await Promise.all([
		searchApi.messages(query, {
			limit: 8,
			streamId: scoped?.streamId,
			topicId: scoped?.topicId,
		}).catch(() => null),
		// topics/search parses the same operators server-side — pass the
		// full query so status:/due:/assignee: filter topic hits too.
		topicsApi.search(query, 6, scoped?.streamId).catch(() => [] as Topic[]),
		freeText
			? fetch(getApiUrl(`/streams?searchString=${encodeURIComponent(freeText)}&pageSize=5`), { headers })
				.then((r) => (r.ok ? r.json() : { items: [] }))
				.catch(() => ({ items: [] }))
			: Promise.resolve({ items: [] }),
	]);
	// Stream-name lookup disambiguates identical topic subjects (the
	// same "Sprint — Scope" exists in several streams here).
	const streamNameById = new Map(
		((await ensureStreams()) ?? []).map((s: any) => [s.id as string, (s.name || "") as string]),
	);
	// One row per real thing: dedupe by kind+id (and topic subject per
	// stream) so the same suggestion can never render twice.
	const seen = new Set<string>();
	const rows: Suggestion[] = [];
	const pushRow = (row: Suggestion, key: string) => {
		const k = key.toLowerCase();
		if (seen.has(k)) return;
		seen.add(k);
		rows.push(row);
	};
	const scopeSuffix = scoped ? ` · in ${scoped.label}` : "";
	const msgs = msgRes?.items ?? [];
	if (msgs.length) {
		for (const m of msgs) {
			const excerpt = plainExcerpt(m.content) || "message";
			// Identical excerpts (bot broadcasts repeat across topics) are
			// noise in an 8-row jump list — keep the highest-ranked hit.
			pushRow({
				name: excerpt,
				description: `${m.sender_name ?? "unknown"} · ${fmtAgo(m.created_at)}`,
				type: "message",
				id: m.id,
				stream_id: m.stream_id,
				topic_id: m.topic_id,
				snippet: renderSnippet(m.snippet),
				meta: `${m.stream_name} / ${m.topic_subject}`,
				group: `Messages (${msgRes?.total ?? msgs.length})${scopeSuffix}`,
			}, `message:${excerpt}`);
		}
	}
	const topics = (topicRes ?? []) as Topic[];
	if (topics.length) {
		for (const t of topics) {
			const streamName = streamNameById.get(t.stream_id) || "";
			pushRow({
				name: t.subject,
				description: `${streamName ? streamName + " · " : ""}Topic${t.status ? " · " + t.status.replace(/_/g, " ") : ""}`,
				type: "topic",
				id: t.id,
				stream_id: t.stream_id,
				topic_id: t.id,
				icon: "📝",
				group: "Topics",
			}, `topic:${t.stream_id}:${t.subject}`);
		}
	}
	const streams = streamData.items ?? [];
	if (streams.length) {
		for (const s of streams) {
			pushRow({
				name: s.name,
				description: s.description || "Stream",
				type: "stream",
				id: s.id,
				stream_id: s.id,
				icon: s.icon || "📁",
				group: "Streams",
			}, `stream:${s.id}`);
		}
	}
	return { rows, hit: rows.length > 0 };
}
