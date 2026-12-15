/**
 * Chat message short-ids + >>ref rendering — shared by the topic ChatBox
 * and the Stream Lobby feed (single source; extracted from ChatBox).
 *
 * Git-style: each message's short id is the shortest unique TAIL of its
 * uuid (min 5 chars; extends on clash). Guarantees every displayed short
 * id resolves back to exactly one full message id among the loaded set.
 */
import { renderMarkdown } from "$lib/utils/markdown";

export interface ShortIdMaps {
	/** full id -> short id (display) */
	byFull: Map<string, string>;
	/** short id -> full id (resolution) */
	byShort: Map<string, string>;
}

/** Split EVERY leading `>>shortid` reply-reference line OFF message
 * content — MULTIPLE REPLIES (2026-10-28) stage one ref line per target;
 * they all render INLINE as meta-row chips. Order is preserved. */
export function splitReplyRefs(content: string): { refs: string[]; body: string } {
	const refs: string[] = [];
	let body = content;
	for (;;) {
		const m = /^>>([0-9a-f]{5,16})[ \t]*(?:\r?\n|$)/.exec(body);
		if (!m) break;
		refs.push(m[1]);
		body = body.slice(m[0].length);
	}
	return { refs, body };
}

/** Single-ref convenience wrapper (the common case). */
export function splitReplyRef(content: string): { ref: string | null; body: string } {
	const { refs, body } = splitReplyRefs(content);
	return { ref: refs[0] ?? null, body };
}

/** Longest tail length tried before falling back to the full id. 16 hex
 *  chars make accidental collisions statistically impossible; the fallback
 *  keeps correctness anyway. */
const SHORT_ID_MAX_TAIL = 16;

export function buildShortIdMaps(ids: string[]): ShortIdMaps {
	const byFull = new Map<string, string>();
	const byShort = new Map<string, string>();
	if (ids.length === 0) return { byFull, byShort };
	// Git-style: each message's short id is the shortest unique TAIL of its
	// uuid (min 5 chars; extends on clash). One counting pass per candidate
	// length — O(n × tailLen). (The old implementation re-scanned the whole
	// id list for every id × length — O(n² × len), enough to jank the lobby
	// once a few hundred messages were loaded.)
	for (let len = 5; len <= SHORT_ID_MAX_TAIL; len++) {
		const counts = new Map<string, number>();
		for (const id of ids) {
			const tail = id.slice(-len);
			counts.set(tail, (counts.get(tail) ?? 0) + 1);
		}
		let unresolved = false;
		for (const id of ids) {
			if (byFull.has(id)) continue;
			const tail = id.slice(-len);
			if ((counts.get(tail) ?? 0) === 1) {
				byFull.set(id, tail);
				if (!byShort.has(tail)) byShort.set(tail, id);
			} else if (len < SHORT_ID_MAX_TAIL) {
				unresolved = true;
			}
		}
		if (!unresolved) break;
	}
	// Anything still unresolved (clash at the cap) falls back to its full id.
	for (const id of ids) {
		if (!byFull.has(id)) {
			byFull.set(id, id);
			if (!byShort.has(id)) byShort.set(id, id);
		}
	}
	return { byFull, byShort };
}

export function shortIdOf(maps: ShortIdMaps | null | undefined, id: string): string {
	return maps?.byFull.get(id) ?? id.slice(-6);
}

/** Identity-stable maps for a given id set.
 *
 *  Feed components re-derive the id array on unrelated state changes (head
 *  refreshes, edit badges, activity rows); returning the SAME object when
 *  the id SET is unchanged lets the memoized message bodies skip re-render
 *  entirely. Bounded LRU so multiple mounted surfaces don't thrash.
 */
const stableMapsCache = new Map<string, ShortIdMaps>();
const STABLE_MAPS_MAX = 4;

export function stableShortIdMaps(ids: string[]): ShortIdMaps {
	const key = ids.join(",");
	const cached = stableMapsCache.get(key);
	if (cached) {
		// refresh LRU position
		stableMapsCache.delete(key);
		stableMapsCache.set(key, cached);
		return cached;
	}
	const maps = buildShortIdMaps(ids);
	stableMapsCache.set(key, maps);
	if (stableMapsCache.size > STABLE_MAPS_MAX) {
		const oldest = stableMapsCache.keys().next().value;
		if (oldest !== undefined) stableMapsCache.delete(oldest);
	}
	return maps;
}

/** Full message id for a short id (legacy unique-suffix refs accepted). */
export function resolveShortId(
	maps: ShortIdMaps | null | undefined,
	short: string,
): string | null {
	if (!maps) return null;
	const exact = maps.byShort.get(short);
	if (exact) return exact;
	const hits = [...maps.byFull.keys()].filter((id) => id.endsWith(short));
	return hits.length === 1 ? hits[0] : null;
}

// ── Backlinks (4chan-style cross refs) ─────────────────────────────────
// A message that several replies >>ref collects those ref ids on its own
// top bar so the reader can hop back and forth. Everything here is derived
// from the LOADED message set — the same set the >>ref links resolve
// against — so a backlink never points at a row that cannot be jumped to.

/** Every `>>shortid` ref in a message body (deduped, first-appearance
 *  order). Same shape the renderer turns into .msg-ref links, so backlinks
 *  and rendered links always agree. */
export function extractRefShorts(content: string | null | undefined): string[] {
	if (!content) return [];
	const out: string[] = [];
	const seen = new Set<string>();
	const re = /\u003e\u003e([0-9a-f]{5,})/g;
	let m: RegExpExecArray | null;
	while ((m = re.exec(content))) {
		const short = m[1];
		if (!seen.has(short)) {
			seen.add(short);
			out.push(short);
		}
	}
	return out;
}

/** target full id → ids of the loaded messages that >>ref it, in load
 *  order (oldest reply first). Self-refs are ignored. */
export function buildBacklinks(
	messages: { id: string; content: string | null }[],
	maps: ShortIdMaps,
): Map<string, string[]> {
	const out = new Map<string, string[]>();
	if (messages.length === 0) return out;
	for (const m of messages) {
		for (const short of extractRefShorts(m.content)) {
			const target = resolveShortId(maps, short);
			if (!target || target === m.id) continue;
			const list = out.get(target);
			if (list) {
				if (!list.includes(m.id)) list.push(m.id);
			} else {
				out.set(target, [m.id]);
			}
		}
	}
	return out;
}

export interface BacklinkChips {
	/** Full ids of the replies to show (chronological, capped). */
	ids: string[];
	/** How many replies were hidden behind the cap. */
	extra: number;
}

/** Cap for the backlink chip row — a Sprinty announcement can collect
 *  dozens of replies; the bar stays one line and the rest fold into +N. */
export const BACKLINKS_CAP = 8;

/** Capped chip list for one message's top bar. */
export function capBacklinks(all: string[] | null | undefined): BacklinkChips | null {
	if (!all || all.length === 0) return null;
	if (all.length <= BACKLINKS_CAP) return { ids: all, extra: 0 };
	return { ids: all.slice(0, BACKLINKS_CAP), extra: all.length - BACKLINKS_CAP };
}

/**
 * Markdown -> html with >>shortid reply refs turned into jump links.
 * The refs are parsed natively by the sfReplyRefPlugin (see
 * markdown-reply-ref.ts); this wrapper only supplies the resolver for the
 * LOADED message set through env — resolvable refs become .msg-ref jump
 * links, anything outside the set degrades to the inert >>chip.
 *
 * perf(2026-09): memoized per (maps identity, content). Feed components
 * re-create the ShortIdMaps object whenever the loaded message set changes;
 * without the cache every loaded message body re-ran markdown-it (+hljs)
 * on each refetch — O(loaded messages) work per incoming message.
 */
const renderMemo = new WeakMap<ShortIdMaps, Map<string, string>>();
const RENDER_MEMO_MAX = 2048;

export function renderMessageHtml(content: string, maps: ShortIdMaps | null | undefined): string {
	if (!maps) return renderMarkdown(content);
	let memo = renderMemo.get(maps);
	if (!memo) {
		memo = new Map();
		renderMemo.set(maps, memo);
	}
	const cached = memo.get(content);
	if (cached !== undefined) return cached;
	const html = renderMarkdown(content, { sfResolve: (short) => resolveShortId(maps, short) });
	if (memo.size >= RENDER_MEMO_MAX) {
		// bounded: drop the oldest quarter instead of growing unbounded
		const drop = Math.floor(RENDER_MEMO_MAX / 4);
		let dropped = 0;
		for (const key of memo.keys()) {
			memo.delete(key);
			if (++dropped >= drop) break;
		}
	}
	memo.set(content, html);
	return html;
}

/** Minimal attribute/text escaper for injected chip markup (the ref short
 *  and lobby topic subjects come from user content — never interpolate
 *  raw). Shared by buildLeadingRefHtml and the lobby's trailing chips. */
export function escChipText(s: string): string {
	return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] as string));
}

/**
 * Leading `>>` chip HTML for the INLINE body: the reply-to refs plus the
 * backlinks, injected INSIDE the first text block so they sit in front of
 * the message text on its own first line (2026-11-02 user spec — a floated
 * banner starved the body column and forced early wraps). Returns null when
 * there is nothing to lead with. Callers inject via ChatMessageBody's
 * `leadingChipsHtml` prop.
 */
export function buildLeadingRefHtml(
	maps: ShortIdMaps,
	refs: string[],
	backlinkIds: string[] | null | undefined,
): string | null {
	const parts: string[] = [];
	for (const ref of refs) {
		const full = maps.byShort.get(ref) ?? "";
		parts.push(`<span class="msg-backlink reply-ref" data-target-id="${full}" title="Jump to reply #${shortIdOf(maps, full) || ref}">&gt;&gt;${escChipText(ref)}</span>`);
	}
	if (backlinkIds && backlinkIds.length > 0) {
		parts.push('<span class="msg-backlinks">');
		for (const rid of backlinkIds.slice(0, BACKLINKS_CAP)) {
			parts.push(`<span class="msg-backlink" data-target-id="${rid}" title="Jump to reply #${shortIdOf(maps, rid)}">&gt;&gt;${shortIdOf(maps, rid)}</span>`);
		}
		const extra = backlinkIds.length - BACKLINKS_CAP;
		if (extra > 0) parts.push(`<span class="msg-backlink-extra" title="${extra} more replies">+${extra}</span>`);
		parts.push("</span>");
	}
	return parts.length ? parts.join(" ") : null;
}
