/**
 * Task-board filter query — the client-side twin of the backend's
 * Zulip-style operator vocabulary (`app/lib/utils/search_query.py`) and the
 * omnibox's operator list (TopBar). The Task Board filter bar parses the
 * SAME tokens the main search understands, but evaluates them locally over
 * the loaded topics so grouping/sorting stay instant and offline:
 *
 *   status:open  status:in_progress  state:done        — task status
 *   priority:high  prio:p0                             — task priority
 *   progress:started  progress:done                   — task progress
 *   due:today  due:soon  due:overdue  due:none        — due date
 *   due:2026-09-30  due:30/09/26  due:5.10.26          — due on a date
 *   assignee:me  assignee:@sarah  assignee:none         — assignee
 *   sprint:current  sprint:none  sprint:"Sep 17"        — sprint membership
 *   is:task  is:doc  type:doc                           — topic type
 *   seen:yes  seen:no  read:yes  read:no                — caller's read state
 *   topic:"scope"                                       — subject substring
 *
 * Aliases mirror the backend: sender:→(n/a here), state:→status,
 * prio:→priority, deadline:→due, assigned:→assignee, type:→is.
 * Everything else is free text matched against the subject + task id.
 *
 * The alias tables and the date parsing are deliberately line-for-line the
 * backend's semantics (done→completed, open→open statuses, day-first
 * dates…) so a query that filters here filters identically server-side.
 */
import { normalizePriority, normalizeProgress, normalizeStatus } from "./emoji-utils";
import type { SprintSummary, Topic } from "$lib/types";

export interface TaskFilterValues {
	status: string | null;
	priority: string | null;
	progress: string | null;
	due: string | null;
	assignee: string | null;
	sprint: string | null;
	is: string | null;
	/** Caller's read state — `seen:yes` (caught up) / `seen:no` (has
	 *  unread). `read:` is a spelling alias of `seen:` (2026-10). */
	seen: string | null;
	topic: string | null;
	/** Last `tag:` value (the raw query still carries every tag token —
	    the server search ORs them; this drives chips + activation). */
	tag: string | null;
}

export interface ParsedTaskQuery extends TaskFilterValues {
	/** Free text left after stripping operator tokens. */
	text: string;
	/** Operator key → raw "key:value" token as written (for chip rendering). */
	tokens: Record<keyof TaskFilterValues, string | null>;
}

const EMPTY_VALUES: TaskFilterValues = {
	status: null,
	priority: null,
	progress: null,
	due: null,
	assignee: null,
	sprint: null,
	is: null,
	seen: null,
	topic: null,
	tag: null,
};

/** Same tokenizer contract as the backend: `key:"quoted value"` or
    `key:bare`, case-insensitive keys, unknown keys stay free text. */
const TOKEN_RE = /([A-Za-z_]+):(?:"([^"]*)"|(\S+))/g;

/** Operator keys the parser consumes (canonical + aliases). */
export const TASK_OP_KEYS = [
	"status",
	"state",
	"priority",
	"prio",
	"progress",
	"due",
	"deadline",
	"dueon",
	"assignee",
	"assigned",
	"sprint",
	"is",
	"type",
	"seen",
	"read",
	"topic",
	"tag",
	"label",
] as const;

/** Canonical alias folding (backend `parse_search_operators`). */
function canonicalKey(key: string): keyof TaskFilterValues | null {
	switch (key) {
		case "status":
		case "state":
			return "status";
		case "priority":
		case "prio":
			return "priority";
		case "progress":
			return "progress";
		case "due":
		case "deadline":
		case "dueon":
			return "due";
		case "assignee":
		case "assigned":
			return "assignee";
		case "sprint":
			return "sprint";
		case "is":
		case "type":
			return "is";
		case "seen":
		case "read":
			return "seen";
		case "topic":
			return "topic";
		case "tag":
		case "label":
			return "tag";
		default:
			return null;
	}
}

/** Parse a raw filter query into structured values. Unknown `foo:bar`
    tokens stay in the free text (they may be part of what the user hunts
    for), exactly like the backend. */
export function parseTaskFilterQuery(q: string): ParsedTaskQuery {
	const values: TaskFilterValues = { ...EMPTY_VALUES };
	const tokens: ParsedTaskQuery["tokens"] = { ...EMPTY_VALUES };
	let text = q ?? "";

	// STRICT SYNTAX (2026-10 user decision): the value must be GLUED to the
	// colon — `seen:no`, `status:open`. A spaced `seen: no` is free text,
	// not the operator; the UI always inserts the glued form (the pager
	// strip's unread badge drops `seen:no` in verbatim). Mirrors the
	// backend tokenizer exactly.

	text = text.replace(TOKEN_RE, (match, rawKey: string, quoted: string, bare: string) => {
		const value = (quoted ?? bare ?? "").trim();
		if (!value) return match;
		const key = canonicalKey(rawKey.toLowerCase());
		if (!key) return match;
		values[key] = key === "assignee" || key === "topic" ? value : value.toLowerCase();
		// Keep the token exactly as written so chip ✕ can strip it verbatim.
		tokens[key] = match;
		return " ";
	});

	const clean = text.split(/\s+/).filter(Boolean).join(" ");
	return { text: clean, ...values, tokens };
}

/** True when the query carries at least one filter (operator or text). */
export function taskQueryActive(parsed: ParsedTaskQuery): boolean {
	return Boolean(
		parsed.text ||
			parsed.status ||
			parsed.priority ||
			parsed.progress ||
			parsed.due ||
			parsed.assignee ||
			parsed.sprint ||
			parsed.is ||
			parsed.seen ||
			parsed.topic ||
			parsed.tag,
	);
}

/** Operator keys actually present in the query. */
export function activeTaskFilterKeys(parsed: ParsedTaskQuery): Array<keyof TaskFilterValues> {
	return (Object.keys(parsed.tokens) as Array<keyof TaskFilterValues>).filter(
		(k) => parsed.tokens[k] !== null,
	);
}

/** Remove one operator token from a raw query (chip ✕). */
export function removeTaskFilterToken(rawQuery: string, key: keyof TaskFilterValues): string {
	const parsed = parseTaskFilterQuery(rawQuery);
	const token = parsed.tokens[key];
	if (!token) return rawQuery;
	return rawQuery
		.replace(token, " ")
		.split(/\s+/)
		.filter(Boolean)
		.join(" ")
		.trim();
}

// ── Alias tables (backend `_STATUS_ALIASES` etc.) ───────────────────────

const STATUS_ALIASES: Record<string, string[]> = {
	done: ["completed"],
	complete: ["completed"],
	closed: ["completed", "cancelled"],
	todo: ["not_started"],
	wip: ["in_progress"],
	open: ["not_started", "in_progress", "blocked", "review"],
	active: ["not_started", "in_progress", "blocked", "review"],
	// review → the checked-in family — mirrors the backend search aliases
	// (search_query._STATUS_ALIASES) so a query filters identically here
	// and server-side.
	review: ["checked-in"],
};

const PRIORITY_ALIASES: Record<string, string[]> = {
	crit: ["urgent"],
	critical: ["urgent"],
	p0: ["urgent"],
	p1: ["high"],
	p2: ["normal"],
	p3: ["low"],
};

const PROGRESS_ALIASES: Record<string, string[]> = {
	done: ["complete"],
	half: ["mostly_done"],
};

export type DueMode = "range" | "overdue" | "none" | "any" | "";

/** Resolve a `due:` value into (start, endExclusive, mode) — backend
    `parse_due_value` semantics, day-first for numeric dates. */
export function parseDueValue(
	value: string,
	today = new Date(),
): { start: Date | null; end: Date | null; mode: DueMode } {
	const v = (value || "").trim().toLowerCase().replace(/\s+/g, "_");
	const day0 = new Date(today.getFullYear(), today.getMonth(), today.getDate());

	const day = (d: Date) => {
		const start = new Date(d.getFullYear(), d.getMonth(), d.getDate());
		const end = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);
		return { start, end };
	};
	const addDays = (d: Date, n: number) =>
		new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);

	if (v === "today") return { ...day(today), mode: "range" };
	if (v === "tomorrow" || v === "tmr") return { ...day(addDays(today, 1)), mode: "range" };
	if (v === "yesterday") return { ...day(addDays(today, -1)), mode: "range" };
	if (["week", "this_week", "soon", "next7", "next_7_days"].includes(v))
		return { start: day0, end: addDays(day0, 7), mode: "range" };
	if (["month", "this_month", "next30", "next_30_days"].includes(v))
		return { start: day0, end: addDays(day0, 30), mode: "range" };
	if (v === "overdue" || v === "late")
		return { start: null, end: day0, mode: "overdue" };
	if (["none", "never", "no_due", "no_date", "unset"].includes(v))
		return { start: null, end: null, mode: "none" };
	if (["any", "all", "set", "has_due"].includes(v))
		return { start: null, end: null, mode: "any" };

	// Absolute dates — ISO first, then day-first d/m[/y] forms (any of
	// / . - as the separator, mirroring the backend's format table).
	const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
	if (iso) {
		const d = new Date(Number(iso[1]), Number(iso[2]) - 1, Number(iso[3]));
		if (!Number.isNaN(d.getTime())) return { ...day(d), mode: "range" };
	}
	const m = /^(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2}|\d{4}))?$/.exec(value.trim());
	if (m) {
		const dd = Number(m[1]);
		const mm = Number(m[2]);
		let yy = m[3] ? Number(m[3]) : today.getFullYear();
		if (m[3] && yy < 100) yy += yy < 69 ? 2000 : 1900;
		if (mm < 1 || mm > 12 || dd < 1 || dd > 31) return { start: null, end: null, mode: "" };
		const d = new Date(yy, mm - 1, dd);
		if (Number.isNaN(d.getTime())) return { start: null, end: null, mode: "" };
		return { ...day(d), mode: "range" };
	}
	return { start: null, end: null, mode: "" };
}

/** Context the matcher needs beyond the topic rows. */
export interface TaskFilterContext {
	/** "me" resolution — the signed-in user id. */
	myUserId: string | null;
	/** Workspace users for assignee: name/username/email fragment matching. */
	users: Array<{ id: string; name?: string; email?: string; username?: string }>;
	/** The stream's sprints (current/none/any/name matching). */
	sprints: SprintSummary[];
	now?: Date;
}

function resolveAssigneeIds(
	value: string,
	ctx: TaskFilterContext,
): { ids: Set<string>; unassigned: boolean } {
	const q = (value || "").trim().replace(/^@/, "");
	if (!q) return { ids: new Set(), unassigned: false };
	if (q.toLowerCase() === "me") {
		return { ids: new Set(ctx.myUserId ? [ctx.myUserId] : []), unassigned: false };
	}
	if (["none", "unassigned", "nobody"].includes(q.toLowerCase())) {
		return { ids: new Set(), unassigned: true };
	}
	const like = q.toLowerCase();
	const ids = new Set<string>();
	for (const u of ctx.users) {
		const name = (u.name || "").toLowerCase();
		const email = (u.email || "").toLowerCase();
		const username = ((u as { username?: string }).username || "").toLowerCase();
		if (name.includes(like) || email.includes(like) || username.includes(like)) {
			ids.add(u.id);
		}
	}
	return { ids, unassigned: false };
}

function resolveSprintIds(value: string, ctx: TaskFilterContext): {
	ids: Set<string>;
	mode: "none" | "any" | "ids" | "";
} {
	const v = (value || "").trim();
	if (!v) return { ids: new Set(), mode: "" };
	const n = v.toLowerCase().replace(/[\s-]+/g, "_");
	if (["current", "active"].includes(n)) {
		return {
			ids: new Set(ctx.sprints.filter((s) => s.status === "active").map((s) => s.sprint_id)),
			mode: "ids",
		};
	}
	if (["none", "no_sprint", "unsprinted"].includes(n)) return { ids: new Set(), mode: "none" };
	if (["any", "all", "set"].includes(n)) return { ids: new Set(), mode: "any" };
	return {
		ids: new Set(
			ctx.sprints.filter((s) => s.name.toLowerCase().includes(v.toLowerCase())).map((s) => s.sprint_id),
		),
		mode: "ids",
	};
}

function enumMatch(raw: string | null | undefined, value: string, aliases: Record<string, string[]>): boolean {
	const v = (value || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
	if (!v) return true;
	const normalized = raw ?? "";
	if (aliases[v]) return aliases[v].includes(normalized);
	return normalized.toLowerCase().includes(v);
}

function dueMatch(topic: Topic, value: string, ctx: TaskFilterContext): boolean {
	const { start, end, mode } = parseDueValue(value, ctx.now ?? new Date());
	const due = topic.due_date ? new Date(topic.due_date) : null;
	const done = topic.status === "completed" || topic.status === "cancelled";
	if (mode === "range" && start && end) return due !== null && due >= start && due < end;
	if (mode === "overdue") return due !== null && due < (end as Date) && !done;
	if (mode === "none") return due === null || Number.isNaN(due.getTime());
	if (mode === "any") return due !== null && !Number.isNaN(due.getTime());
	return true; // unparseable — skip silently (backend parity)
}

/** Evaluate one parsed query against a topic. Same semantics as the
    backend's topic search operators. */
export function topicMatchesTaskQuery(topic: Topic, parsed: ParsedTaskQuery, ctx: TaskFilterContext): boolean {
	if (parsed.text) {
		const needle = parsed.text.toLowerCase();
		const subject = (topic.subject || "").toLowerCase();
		const taskId = (topic.task_id || "").toLowerCase();
		if (!subject.includes(needle) && !taskId.includes(needle)) return false;
	}
	if (parsed.status && !enumMatch(normalizeStatus(topic.status), parsed.status, STATUS_ALIASES)) return false;
	if (parsed.priority && !enumMatch(normalizePriority(topic.priority), parsed.priority, PRIORITY_ALIASES)) return false;
	if (parsed.progress && !enumMatch(normalizeProgress(topic.progress), parsed.progress, PROGRESS_ALIASES)) return false;
	if (parsed.due && !dueMatch(topic, parsed.due, ctx)) return false;
	if (parsed.topic) {
		if (!(topic.subject || "").toLowerCase().includes(parsed.topic.toLowerCase())) return false;
	}
	if (parsed.sprint) {
		const { ids, mode } = resolveSprintIds(parsed.sprint, ctx);
		if (mode === "none" && topic.sprint_id) return false;
		if (mode === "any" && !topic.sprint_id) return false;
		if (mode === "ids" && (!topic.sprint_id || !ids.has(topic.sprint_id))) return false;
	}
	if (parsed.assignee) {
		const { ids, unassigned } = resolveAssigneeIds(parsed.assignee, ctx);
		if (unassigned) {
			if (topic.assignee_id) return false;
		} else if (!topic.assignee_id || !ids.has(topic.assignee_id)) {
			return false;
		}
	}
	if (parsed.is) {
		const v = parsed.is.replace(/s$/, "");
		if (v === "task" || v === "doc") {
			if ((topic.topic_type || "task") !== v) return false;
		} else {
			return false; // backend parity: unknown is: values match nothing
		}
	}
	if (parsed.seen) {
		// the unread lens as an operator (2026-10) — seen:no = has unread,
		// seen:yes = caught up; the same rule the unread badges and the
		// board's unread-only lens use. Unknown values skip silently
		// (backend parity with unparseable due: values).
		const unread = (topic.unread_count ?? 0) > 0 || !!topic.has_mention;
		if (parsed.seen === "no" && !unread) return false;
		if (parsed.seen === "yes" && unread) return false;
	}
	return true;
}

/** Filter + keep only matching topics. */
export function filterTopicsByTaskQuery(
	topics: Topic[],
	parsed: ParsedTaskQuery,
	ctx: TaskFilterContext,
): Topic[] {
	if (!taskQueryActive(parsed)) return topics;
	return topics.filter((t) => topicMatchesTaskQuery(t, parsed, ctx));
}
