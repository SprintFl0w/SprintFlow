/**
 * GTD-style quick task input parsing.
 *
 * Turn one line of fast typing into task fields without leaving the
 * keyboard:
 *
 *   fix the login bug !urgent @alice due:tomorrow
 *   ship the release !!! @bob due:2026-09-30
 *
 * - `!urgent !high !normal !low !trivial` (or `!!!` `!!` `!`) → priority
 * - `@name` → assignee, resolved against workspace users (prefix match on
 *   name or email local-part); unmatched tokens stay in the subject
 * - `due:today|tomorrow|<weekday>|next week|YYYY-MM-DD` → due date
 * - `[tag1,tag2,tag3]` anywhere in the line → task tags (bracket group
 *   stripped from the subject; comma-separated, `#` prefixes tolerated)
 * - everything else (whitespace-collapsed) → the task subject
 */

export interface ParsedQuickTask {
	subject: string;
	priority?: string;
	assigneeId?: string;
	assigneeName?: string;
	dueDate?: string; // YYYY-MM-DD
	/** Tag names parsed from `[tag1,tag2]` bracket groups (2026-10). */
	tags: string[];
	/** Raw tokens recognized and stripped from the subject (for preview chips). */
	usedTokens: string[];
}

export interface QuickAddUser {
	id: string;
	name: string;
	email?: string;
}

const PRIORITY_TOKENS: Record<string, string> = {
	"!urgent": "urgent",
	"!high": "high",
	"!normal": "normal",
	"!low": "low",
	"!trivial": "trivial",
	"!!!": "urgent",
	"!!": "high",
	"!": "low",
};

const WEEKDAYS = [
	"sunday",
	"monday",
	"tuesday",
	"wednesday",
	"thursday",
	"friday",
	"saturday",
];

/** Resolve `due:<value>` to a YYYY-MM-DD date string, or null. */
export function parseDueToken(value: string): string | null {
	const raw = value.trim().toLowerCase();
	if (!raw) return null;
	const today = new Date();

	const iso = (d: Date) => {
		const y = d.getFullYear();
		const m = String(d.getMonth() + 1).padStart(2, "0");
		const day = String(d.getDate()).padStart(2, "0");
		return `${y}-${m}-${day}`;
	};
	const addDays = (n: number) => {
		const d = new Date(today);
		d.setDate(d.getDate() + n);
		return d;
	};

	if (raw === "today") return iso(today);
	if (raw === "tomorrow" || raw === "tmr") return iso(addDays(1));
	if (raw === "next-week" || raw === "nextweek") return iso(addDays(7));

	const weekday = WEEKDAYS.indexOf(raw);
	if (weekday >= 0) {
		const delta = (weekday - today.getDay() + 7) % 7 || 7; // next occurrence
		return iso(addDays(delta));
	}

	if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
	return null;
}

/** Resolve an @token to a workspace user (prefix match on name/email). */
export function resolveAssignee(
	token: string,
	users: QuickAddUser[],
): QuickAddUser | null {
	const query = token.replace(/^@/, "").trim().toLowerCase();
	if (!query) return null;
	const matches = users.filter(
		(u) =>
			u.name.toLowerCase().startsWith(query) ||
			u.name.toLowerCase().split(/\s+/).some((part) => part === query) ||
			(u.email ?? "").toLowerCase().startsWith(query) ||
			(u.email ?? "").toLowerCase().split("@")[0] === query,
	);
	return matches.length === 1 ? matches[0] : null;
}

/**
 * Parse one line of quick-add input into task fields.
 * Unmatched @tokens stay in the subject — nothing the user typed is
 * silently dropped.
 */
export function parseQuickTask(
	raw: string,
	users: QuickAddUser[] = [],
): ParsedQuickTask {
	let subject = "";
	let priority: string | undefined;
	let assigneeId: string | undefined;
	let assigneeName: string | undefined;
	let dueDate: string | undefined;
	const usedTokens: string[] = [];
	const tags: string[] = [];

	// `[tag1,tag2]` bracket groups → tags, stripped before tokenizing
	// (a group may span spaces: `[backend, code review]`).
	const tagGroups = raw.match(/\[[^[\]]+\]/g) ?? [];
	let rest0 = raw;
	for (const group of tagGroups) {
		const names = group
			.slice(1, -1)
			.split(",")
			.map((t) => t.trim().replace(/^#/, ""))
			.filter(Boolean);
		if (names.length === 0) continue;
		for (const n of names) if (!tags.includes(n)) tags.push(n);
		usedTokens.push(group);
		rest0 = rest0.replace(group, " ");
	}

	const tokens = rest0.trim().split(/\s+/).filter(Boolean);
	const rest: string[] = [];

	for (const token of tokens) {
		const lower = token.toLowerCase();

		if (PRIORITY_TOKENS[lower] && !priority) {
			priority = PRIORITY_TOKENS[lower];
			usedTokens.push(token);
			continue;
		}

		if (lower.startsWith("due:")) {
			const parsed = parseDueToken(lower.slice(4));
			if (parsed && !dueDate) {
				dueDate = parsed;
				usedTokens.push(token);
				continue;
			}
			rest.push(token);
			continue;
		}

		if (token.startsWith("@") && token.length > 1 && !assigneeId) {
			const user = resolveAssignee(token, users);
			if (user) {
				assigneeId = user.id;
				assigneeName = user.name;
				usedTokens.push(token);
				continue;
			}
		}

		rest.push(token);
	}

	subject = rest.join(" ").replace(/\s+/g, " ").trim();
	return { subject, priority, assigneeId, assigneeName, dueDate, tags, usedTokens };
}

/** Split raw capture input into task lines (supports pasted lists). */
export function splitTaskLines(raw: string): string[] {
	return raw
		.split(/\n+/)
		.map((line) => line.trim())
		.filter(Boolean);
}
