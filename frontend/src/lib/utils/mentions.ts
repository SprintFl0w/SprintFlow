/**
 * Mention Utilities
 * Handles parsing, rendering, and autocomplete for quick mentions:
 *
 * - `@user` / `@team`            → [@Name](user:<uuid>) / ([@Name](team:<uuid>))
 * - `#stream`                    → [#Stream](stream:<uuid>)
 * - `#Stream>Topic`              → [#Stream>Topic](topic:<topicId>:<streamId>)
 * - `>>shortid` (reply mention)  → `>>abc12` — the chat >>ref jump-link syntax
 */

import { shortIdOf, type ShortIdMaps } from "$lib/utils/chat-refs";
import { topicsApi } from "$lib/services/api";
import type { ComposerTextInput } from "$lib/utils/composer-input";

export interface MentionUser {
	id: string;
	name: string;
	email: string;
	/** Uploaded avatar URL (camelCase — /users/public is a camelized struct). */
	avatarUrl?: string | null;
}

export interface MentionTeam {
	id: string;
	name: string;
	slug: string;
}

export interface MentionStream {
	id: string;
	name: string;
	slug: string;
	/** Persisted emoji identity (sidebar/lobby) — shown in the picker. */
	icon?: string | null;
}

export interface MentionTopic {
	id: string;
	subject: string;
	/** Owner stream — the topic page route needs both ids. */
	streamId: string;
	streamName: string;
	streamIcon?: string | null;
}

export type MentionSuggestion =
	| (MentionUser & { type: "user" })
	| (MentionTeam & { type: "team" })
	| (MentionStream & { type: "stream" })
	| (MentionTopic & { type: "topic" });

export interface MentionParsed {
	type: "text" | "mention";
	value: string;
	mentionType?: "user" | "team" | "stream" | "topic";
	mentionId?: string;
	mentionName?: string;
}

// Cache for users and teams
let usersCache: MentionUser[] = [];
let teamsCache: MentionTeam[] = [];
let streamsCache: MentionStream[] = [];
let topicsCache: MentionTopic[] = [];
let botsCache: MentionUser[] | null = null; // fetched once per session
let cacheTimestamp: number = 0;
// perf(2026-10-25): per-cache freshness stamps — the single shared
// `cacheTimestamp` let a teams fetch refresh the USERS cache window (and
// vice versa), silently extending one list's staleness behind another's
// fetch.
let teamsCacheAt: number = 0;
let streamsCacheAt: number = 0;
let topicsCacheAt: number = 0;
const CACHE_DURATION = 5 * 60 * 1000; // 5 minutes
// perf(2026-10-25 boot-burst): concurrent first callers (composer focus +
// keystrokes) each fired their own /teams walk — share one in-flight
// promise until it settles, the same shape fetchUsers already has.
let teamsInflight: Promise<MentionTeam[]> | null = null;

/**
 * Fetch system bots (Sprinty) so they are @-mentionable everywhere.
 * Bots are inactive accounts, so they never appear in the user lists —
 * this merges them in explicitly. Best-effort: empty list on failure.
 *
 * perf(2026-10-25 boot-burst): now rides the coalesced dashboardApi.bots()
 * (shared in-flight + TTL) instead of its own raw fetch — ChatBox's own
 * bot merge and this used to duplicate the request in one boot.
 */
async function fetchBots(): Promise<MentionUser[]> {
	if (botsCache) return botsCache;
	let result: MentionUser[] = [];
	try {
		const { dashboardApi } = await import("$lib/services/api");
		const bots = await dashboardApi.bots();
		result = (bots as any[]).map((b) => ({
			id: b.user_id ?? b.id,
			name: b.name ?? "Sprinty",
			email: b.email ?? "",
		}));
	} catch {
		result = [];
	}
	botsCache = result;
	return result;
}

/**
 * Fetch users from API for autocomplete
 */
let usersInflight: Promise<MentionUser[]> | null = null;
export async function fetchUsers(): Promise<MentionUser[]> {
	const now = Date.now();
	if (usersCache.length > 0 && now - cacheTimestamp < CACHE_DURATION) {
		return usersCache;
	}
	// perf(flood fix 2026-10-22): the post-success cache left the IN-FLIGHT
	// window unprotected — N concurrent boot callers each fired their own
	// /users/public walk (2.7k duplicates during the pins/unread reactive
	// loop). Share one promise until it settles.
	if (usersInflight) return usersInflight;
	usersInflight = (async () => {
		try {
			// perf(2026-09): /users/public?pageSize=1000 covers the whole
			// workspace in ONE request for ≤1000 users; the old
			// fetchAllPages("/users") walked the admin endpoint 100-per-page
			// SEQUENTIALLY (an extra round-trip per 100 users) just to build the
			// mention list. /users/public also serves the camelCase summary the
			// AGENTS.md contract fixes for user lists. fetchAllPages only walks
			// further pages when a workspace genuinely exceeds the page size.
			const { fetchAllPages } = await import("$lib/services/api");
			const [items, bots] = await Promise.all([
				fetchAllPages<any>("/users/public", { pageSize: 1000, maxPages: 20 }),
				fetchBots(),
			]);
			const seen = new Set(bots.map((b) => b.id));
			usersCache = [
				...bots,
				...items
					.filter((u: any) => !seen.has(u.id))
					.map((u: any) => ({
						id: u.id,
						name: u.name || u.email,
						email: u.email,
						avatarUrl: u.avatarUrl ?? u.avatar_url ?? null,
					})),
			];
			cacheTimestamp = now;
			return usersCache;
		} catch (error) {
			console.error("Failed to fetch users:", error);
			return [];
		} finally {
			usersInflight = null;
		}
	})();
	return usersInflight;
}

/**
 * Fetch teams from API for autocomplete
 */
export async function fetchTeams(): Promise<MentionTeam[]> {
	const now = Date.now();
	if (teamsCache.length > 0 && now - teamsCacheAt < CACHE_DURATION) {
		return teamsCache;
	}
	if (teamsInflight) return teamsInflight;
	teamsInflight = (async () => {
		try {
			const { fetchAllPages } = await import("$lib/services/api");
			const items = await fetchAllPages<any>("/teams", { pageSize: 100 });
			teamsCache = items.map((t: any) => ({
				id: t.id,
				name: t.name,
				slug: t.slug,
			}));
			teamsCacheAt = Date.now();
			return teamsCache;
		} catch (error) {
			console.error("Failed to fetch teams:", error);
			return [];
		} finally {
			teamsInflight = null;
		}
	})();
	return teamsInflight;
}

/**
 * Fetch streams for `#` autocomplete — the caller's accessible streams
 * (same coalesced endpoint the sidebar uses, so this is cheap and fresh).
 */
export async function fetchStreams(): Promise<MentionStream[]> {
	const now = Date.now();
	if (streamsCache.length > 0 && now - streamsCacheAt < CACHE_DURATION) {
		return streamsCache;
	}
	try {
		const { streamsApi } = await import("$lib/services/api");
		const items = await streamsApi.getAll();
		streamsCache = items.map((s) => ({
			id: s.id,
			name: s.name,
			slug: s.slug,
			icon: s.icon ?? null,
		}));
		streamsCacheAt = Date.now();
		return streamsCache;
	} catch (error) {
		console.error("Failed to fetch streams:", error);
		return [];
	}
}

/**
 * Fetch topics for the `#Stream>` stage — all accessible topics minus DMs
 * (DM threads live in one hidden host stream; linking one would 404 for
 * everyone who isn't a participant). Each row keeps its owner stream so the
 * inserted mention carries both ids for navigation.
 */
export async function fetchTopics(): Promise<MentionTopic[]> {
	const now = Date.now();
	if (topicsCache.length > 0 && now - topicsCacheAt < CACHE_DURATION) {
		return topicsCache;
	}
	try {
		const [{ topicsApi }, streams] = await Promise.all([
			import("$lib/services/api"),
			fetchStreams(),
		]);
		const [items, hostStream] = await Promise.all([
			topicsApi.getAll(),
			Promise.resolve(streams.find((s) => s.slug === "direct-messages")),
		]);
		const byId = new Map(streams.map((s) => [s.id, s]));
		topicsCache = items
			.filter((t) => t.topic_type !== "dm" && (!hostStream || t.stream_id !== hostStream.id))
			.map((t) => {
				const stream = byId.get(t.stream_id);
				return {
					id: t.id,
					subject: t.subject || "Untitled",
					streamId: t.stream_id,
					streamName: stream?.name ?? "Stream",
					streamIcon: stream?.icon ?? null,
				};
			});
		topicsCacheAt = Date.now();
		return topicsCache;
	} catch (error) {
		console.error("Failed to fetch topics:", error);
		return [];
	}
}

/**
 * Get all mention suggestions (users and teams)
 */
export async function getMentionSuggestions(
	query: string,
): Promise<MentionSuggestion[]> {
	const [users, teams] = await Promise.all([fetchUsers(), fetchTeams()]);

	const lowerQuery = query.toLowerCase();

	const userMatches = users
		.filter(
			(u) =>
				u.name.toLowerCase().includes(lowerQuery) ||
				u.email.toLowerCase().includes(lowerQuery),
		)
		.map((u) => ({ ...u, type: "user" as const }));

	const teamMatches = teams
		.filter(
			(t) =>
				t.name.toLowerCase().includes(lowerQuery) ||
				t.slug.toLowerCase().includes(lowerQuery),
		)
		.map((t) => ({ ...t, type: "team" as const }));

	return [...userMatches, ...teamMatches].slice(0, 10);
}

// ── Trigger tokens (@ / # / #Stream> / >>) ───────────────────────────────

/** What the caret is currently typing. */
export type TriggerKind = "user" | "team" | "stream" | "topic" | "reply";

export interface TriggerToken {
	kind: TriggerKind;
	/** Index of the trigger itself (`@`, `#` or the first `>` of `>>`). */
	start: number;
	/** Cursor position — the token spans [start, end). */
	end: number;
	/** Query typed after the trigger (after `>` in the `#Stream>` stage). */
	text: string;
	/** `#Stream>` stage — the stream name between `#` and `>` (or inside an
	 *  inserted stream mention when the stage came from `mention>`). */
	streamName?: string;
	/** Topic stage pinned to an exact stream (an inserted
	 *  `[#Stream](stream:<uuid>)` followed by `>`). */
	streamId?: string;
}

/**
 * One quick-mention trigger at the caret:
 *
 * - `@word`        → user/team (the historical behavior, unchanged)
 * - `>>query`      → reply mention; `>>` must start the line or follow
 *                    whitespace, the query is free text (filters messages)
 * - `#query`       → stream mention; `#` must start the line or follow
 *                    whitespace (so `## heading`, `C#`, `#` inside words
 *                    never trigger), the name may contain spaces
 * - `#Stream>q`    → the topic stage: topics of the best-matching stream
 * - `[#Stream](stream:<uuid>)>q` → the topic stage for that EXACT stream
 *                    (typing `>` right after an inserted stream mention);
 *                    picking replaces the stream ref with the topic ref
 */
export function findTriggerAtCursor(textarea: ComposerTextInput): TriggerToken | null {
	const pos = textarea.selectionStart ?? 0;
	if (pos <= 0) return null;
	const before = textarea.value.slice(0, pos);

	// @user / @team — the legacy trigger keeps its original shape
	const at = before.match(/@(\w*)$/);
	if (at) {
		return { kind: "user", start: pos - at[0].length, end: pos, text: at[1] };
	}

	// >>reply — free-text filter query (newlines and `>` end it)
	const gt = before.match(/(?:^|\s)>>([^\n>]*)$/);
	if (gt) {
		return { kind: "reply", start: pos - 2 - gt[1].length, end: pos, text: gt[1] };
	}

	// an INSERTED stream mention followed by `>` — the topic stage for that
	// exact stream (`[#Alira](stream:<uuid>)>Hom`). The token starts at the
	// mention's `[` so picking a topic replaces the whole stream ref + `>`.
	const refTopic = before.match(
		/\[#([^\]\n]+)\]\(stream:([0-9a-fA-F-]+)\)>([^>\n]*)$/,
	);
	if (refTopic) {
		return {
			kind: "topic",
			start: pos - refTopic[0].length,
			end: pos,
			text: refTopic[3],
			streamName: refTopic[1],
			streamId: refTopic[2],
		};
	}

	// #stream or #stream>topic
	const hash = before.match(/(?:^|\s)#([^#>\n]*)(?:>([^>\n]*))?$/);
	if (hash) {
		const lead = hash[0].startsWith("#") ? 0 : 1; // swallow the boundary space
		if (hash[2] !== undefined) {
			return {
				kind: "topic",
				start: pos - (hash[0].length - lead),
				end: pos,
				text: hash[2],
				streamName: hash[1],
			};
		}
		return { kind: "stream", start: pos - (hash[0].length - lead), end: pos, text: hash[1] };
	}

	return null;
}

/** Suggestions for whatever the caret is typing (users/teams/streams/topics). */
export async function getSuggestionsForTrigger(
	trigger: TriggerToken,
): Promise<MentionSuggestion[]> {
	if (trigger.kind === "stream") {
		const streams = await fetchStreams();
		const q = trigger.text.trim().toLowerCase();
		return streams
			.filter(
				(s) =>
					s.name.toLowerCase().includes(q) || s.slug.toLowerCase().includes(q),
			)
			.slice(0, 10)
			.map((s) => ({ ...s, type: "stream" as const }));
	}

	if (trigger.kind === "topic") {
		const streams = await fetchStreams();
		let stream: MentionStream | undefined;
		if (trigger.streamId) {
			// pinned by an inserted `[#Stream](stream:<uuid>)>` — the exact
			// stream, no name guessing
			stream = streams.find((s) => s.id === trigger.streamId);
		} else {
			const q = (trigger.streamName ?? "").trim().toLowerCase();
			// exact name/slug wins; otherwise the first contains-match
			stream =
				streams.find(
					(s) => s.name.toLowerCase() === q || s.slug.toLowerCase() === q,
				) ??
				streams.find(
					(s) =>
						s.name.toLowerCase().includes(q) || s.slug.toLowerCase().includes(q),
				);
		}
		if (!stream) return [];
		const tq = trigger.text.trim().toLowerCase();
		// STREAM-SCOPED fetch — the old path walked EVERY topic of every
		// stream (fetchAllPages over /topics) just to filter it down to one
		// stream afterwards; at production scale that is 14+ sequential
		// pages per keystroke, and any failed page closed the picker
		// without a single suggestion. One stream's page(s) instead; the
		// coalescer keys by stream_id so repeats stay one request.
		const topics = await topicsApi.getAll(stream.id);
		return topics
			.filter((t) => t.topic_type !== "dm" && t.stream_id === stream.id)
			.filter((t) => t.subject.toLowerCase().includes(tq))
			.slice(0, 10)
			.map((t) => ({
				...t,
				type: "topic" as const,
				streamId: stream.id,
				streamName: stream.name,
				streamIcon: stream.icon ?? null,
			}));
	}

	// user/team — the legacy path
	return getMentionSuggestions(trigger.text);
}

// ── Reply candidates (>> recent-message picker) ─────────────────────────

/** One recent message offered by the `>>` picker. */
export interface ReplyCandidate {
	/** Full message id (the picker re-derives the short id from the maps). */
	id: string;
	/** Display short id — the same value the feed renders. */
	shortId: string;
	/** Sender display name (or "Sprinty"). */
	sender: string;
	/** Single-line content preview. */
	snippet: string;
	/** Lowercased haystack (sender + snippet + short id) for filtering. */
	searchText: string;
}

/** Snippet builder: first line, whitespace-collapsed, capped. */
function messageSnippet(content: string | null | undefined, cap = 90): string {
	const line = (content ?? "").replace(/\s+/g, " ").trim();
	return line.length > cap ? `${line.slice(0, cap - 1)}…` : line;
}

/**
 * The recent-message list behind the `>>` picker: newest first, capped,
 * searchable. Short ids come from the SAME maps the feed renders, so a
 * picked `>>shortid` always resolves in the surrounding feed.
 */
export function buildReplyCandidates(
	messages: Array<{
		id: string;
		content: string | null;
		sender?: { name?: string | null; email?: string | null } | null;
		sender_type?: string | null;
		created_at: string;
	}>,
	maps: ShortIdMaps | null | undefined,
	limit = 25,
): ReplyCandidate[] {
	const newest = [...messages]
		.sort(
			(a, b) =>
				new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
		)
		.slice(0, limit);
	const out: ReplyCandidate[] = [];
	for (const m of newest) {
		const snippet = messageSnippet(m.content);
		if (!snippet) continue; // attachment-only rows have nothing to filter on
		const sender =
			m.sender?.name || m.sender?.email || (m.sender_type === "bot" ? "Sprinty" : "user");
		const shortId = shortIdOf(maps, m.id);
		out.push({
			id: m.id,
			shortId,
			sender,
			snippet,
			searchText: `${sender} ${snippet} ${shortId}`.toLowerCase(),
		});
	}
	return out;
}

// ── Insertion ────────────────────────────────────────────────────────────

/** Markdown-safe mention label: brackets would break the `[label](target)`. */
function safeMentionLabel(name: string): string {
	return name.replace(/[[\]]/g, "").trim() || "mention";
}

/**
 * Replace the trigger token with the picked suggestion's markdown:
 *
 * - user/team → [@Name](user:<uuid>) / ([@Name](team:<uuid>))
 * - stream    → [#Name](stream:<uuid>)
 * - topic     → [#Stream>Topic](topic:<topicId>:<streamId>)
 * - reply     → `>>shortid ` (the feed's >>ref jump-link syntax)
 */
export function insertTriggerSuggestion(
	textarea: ComposerTextInput,
	trigger: TriggerToken,
	suggestion: MentionSuggestion | ReplyCandidate,
): void {
	let mentionText: string;
	if ("shortId" in suggestion) {
		// ReplyCandidate — the `>>` reply mention (the feed's jump-link syntax)
		mentionText = `>>${suggestion.shortId} `;
	} else if (suggestion.type === "user" || suggestion.type === "team") {
		mentionText = `[@${safeMentionLabel(suggestion.name)}](${suggestion.type}:${suggestion.id})`;
	} else if (suggestion.type === "stream") {
		mentionText = `[#${safeMentionLabel(suggestion.name)}](stream:${suggestion.id})`;
	} else {
		const label = `${safeMentionLabel(suggestion.streamName)}>${safeMentionLabel(suggestion.subject)}`;
		mentionText = `[#${label}](topic:${suggestion.id}:${suggestion.streamId})`;
	}

	const newValue =
		textarea.value.slice(0, trigger.start) + mentionText + textarea.value.slice(trigger.end);
	textarea.value = newValue;
	// the input event re-runs the trigger scan (and closes the popup)
	textarea.dispatchEvent(new Event("input", { bubbles: true }));
	const newPos = trigger.start + mentionText.length;
	textarea.setSelectionRange(newPos, newPos);
	textarea.focus();
}

/**
 * Parse mentions from text content
 * Format: [@Name](type:id) — `#` labels mark place mentions (stream/topic).
 */
export function parseMentions(content: string): Array<{
	type: "text" | "mention";
	value: string;
	mentionType?: "user" | "team" | "stream" | "topic";
	mentionId?: string;
	mentionName?: string;
}> {
	// Older composers stored pre-rendered <span> badges; normalize them to
	// the canonical [@Name](type:id) syntax before parsing.

	const regex = /\[([@#])([^\]]+)\]\((user|team|stream|topic):([^)]+)\)/g;
	const result: Array<{
		type: "text" | "mention";
		value: string;
		mentionType?: "user" | "team" | "stream" | "topic";
		mentionId?: string;
		mentionName?: string;
	}> = [];

	let lastIndex = 0;
	let match: RegExpExecArray | null;

	while (true) {
		match = regex.exec(content);
		if (match === null) break;
		// Add text before the mention
		if (match.index > lastIndex) {
			result.push({
				type: "text",
				value: content.slice(lastIndex, match.index),
			});
		}

		// Add the mention
		const [, , name, type, id] = match;
		result.push({
			type: "mention",
			value: name,
			mentionType: type as "user" | "team" | "stream" | "topic",
			mentionId: id,
			mentionName: name,
		});

		lastIndex = match.index + match[0].length;
	}

	// Add remaining text
	if (lastIndex < content.length) {
		result.push({
			type: "text",
			value: content.slice(lastIndex),
		});
	}

	return result;
}

/**
 * Convert raw content to formatted mention syntax
 * Handles /assign @username format
 */
export function extractMentionsFromCommand(content: string): string {
	// Pattern: /assign @username or /assign @teamname
	const mentionRegex = /@(\w+)/g;

	return content.replace(mentionRegex, (match, name) => {
		// This will be replaced by actual mention syntax when we have the ID
		// For now, just return the original
		return match;
	});
}

/**
 * Render mentions with HTML/markdown
 */
export function renderMentions(content: string): string {
	const regex = /\[([@#])([^\]]+)\]\((user|team|stream|topic):([^)]+)\)/g;

	return content.replace(regex, (match, _prefix, name, type, id) => {
		if (type === "stream") {
			return `<a class="mention-badge-stream" href="/streams/${id}" data-mention-id="${id}" data-mention-type="stream"># ${escapeMentionText(name)}</a>`;
		}
		if (type === "topic") {
			const [topicId, streamId] = String(id).split(":");
			if (topicId && streamId) {
				return `<a class="mention-badge-topic" href="/streams/${streamId}/topics/${topicId}" data-mention-id="${topicId}" data-mention-type="topic"># ${escapeMentionText(name)}</a>`;
			}
		}
		const badgeClass =
			type === "user" ? "mention-badge-user" : "mention-badge-team";
		// Plain `@Name` — kept in sync with markdown-mention.ts.
		return `<span class="${badgeClass}" data-mention-id="${id}" data-mention-type="${type}">@${escapeMentionText(name)}</span>`;
	});
}

function escapeMentionText(text: string): string {
	return text.replace(/[&<>"']/g, (c) =>
		({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] ?? c,
	);
}

/**
 * Insert mention at cursor position in textarea.
 * `range` replaces the partially typed `@query` token (from
 * findMentionAtCursor) so no half-typed name is left behind; when omitted
 * the current selection is replaced.
 */
export function insertMention(
	textarea: ComposerTextInput,
	mentionName: string,
	mentionType: "user" | "team",
	mentionId: string,
	range?: { start: number; end: number },
): void {
	const start = range ? range.start : textarea.selectionStart;
	const end = range ? range.end : textarea.selectionEnd;
	const value = textarea.value;

	// Format: [@Name](type:id)
	const mentionText = `[@${mentionName}](${mentionType}:${mentionId})`;

	const newValue =
		value.substring(0, start) + mentionText + value.substring(end);

	// Update textarea value
	textarea.value = newValue;

	// Trigger input event
	textarea.dispatchEvent(new Event("input", { bubbles: true }));

	// Set cursor position after inserted mention
	const newPos = start + mentionText.length;
	textarea.setSelectionRange(newPos, newPos);

	// Focus textarea
	textarea.focus();
}

/**
 * Find mention at cursor position
 */
export function findMentionAtCursor(textarea: ComposerTextInput): {
	start: number;
	end: number;
	text: string;
} | null {
	const pos = textarea.selectionStart;
	const value = textarea.value;

	// Find @ before cursor
	const beforeCursor = value.substring(0, pos);
	const atMatch = beforeCursor.match(/@(\w*)$/);

	if (!atMatch) return null;

	const start = beforeCursor.length - atMatch[1].length - 1;
	const end = pos;

	return {
		start,
		end,
		text: atMatch[1],
	};
}
