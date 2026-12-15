/**
 * markdown-it plugin: `[@Name](user:<uuid>)`-family mention badges, parsed
 * NATIVELY into the token stream (sf_mention token) — the successor of the
 * `%%SFMENTIONn%%` placeholder swap that used to wrap md.render.
 *
 * Why the placeholder had to go (same leak class as the old @@REF sentinel):
 *  - its post-render substitute ran over the WHOLE html, so a mention typed
 *    inside a code span / fence turned into a live badge inside the code;
 *  - a user-typed literal `%%SFMENTION0%%` in the same message as a real
 *    mention adopted that mention's badge (placeholder collision).
 *
 * The rule slots in before markdown-it's link rule (which would otherwise
 * parse the same shape as a plain `user:` link) and after `backticks`, so
 * code spans and fences keep mentions literal. Badge markup is built with
 * the same classes/attrs the placeholder version emitted — styles and any
 * data-mention-* consumers keep working unchanged.
 */

/** Escape untrusted display names / ids before they enter the badge HTML. */
function escapeHtml(text: string): string {
	return text.replace(/[&<>"']/g, (c) => {
		switch (c) {
			case "&":
				return "&amp;";
			case "<":
				return "&lt;";
			case ">":
				return "&gt;";
			case '"':
				return "&quot;";
			default:
				return "&#39;";
		}
	});
}

/** Badge HTML for one mention — identical output to the old placeholder
 *  pipeline (markdown.ts used to own this). rawName/rawId are escaped here
 *  so a display name can never inject markup. */
export function mentionBadgeHtml(
	rawName: string,
	rawType: string,
	rawId: string,
): string {
	const name = escapeHtml(rawName);
	const id = escapeHtml(rawId);

	if (rawType === "stream") {
		return `<a class="mention-badge-stream" href="/streams/${id}" data-mention-id="${id}" data-mention-type="stream"># ${name}</a>`;
	}
	if (rawType === "topic") {
		// the stored id is `<topicId>:<streamId>` — the topic page route
		// needs both to navigate; without a stream id the badge stays inert
		const [topicId, streamId] = rawId.split(":");
		if (topicId && streamId) {
			return `<a class="mention-badge-topic" href="/streams/${escapeHtml(streamId)}/topics/${escapeHtml(topicId)}" data-mention-id="${escapeHtml(topicId)}" data-mention-type="topic"># ${name}</a>`;
		}
		return `<span class="mention-badge-topic" data-mention-id="${escapeHtml(topicId ?? "")}" data-mention-type="topic"># ${name}</span>`;
	}
	const badgeClass = rawType === "user" ? "mention-badge-user" : "mention-badge-team";
	const type = rawType === "user" ? "user" : "team";
	// Plain `@Name` — no avatar glyph, no pill chrome (2026-11-12 user
	// request): the badge flows inline with the message text and
	// .mention-badge-user / .mention-badge-team CSS carries the whole style.
	return `<span class="${badgeClass}" data-mention-id="${id}" data-mention-type="${type}">@${name}</span>`;
}

// `[@Name](user:<uuid>)` — and the place mentions typed through the
// quick-mention triggers: [#Stream](stream:<uuid>) and
// [#Stream>Topic](topic:<topicId>:<streamId>).
const MENTION_AT_POS_RE = /^\[([@#])([^\]]+)\]\((user|team|stream|topic):([^)]+)\)/;

const LB = 0x5b; // '['

function sfMentionInline(state: any, silent: boolean): boolean {
	const src = state.src;
	const pos = state.pos;
	if (src.charCodeAt(pos) !== LB) return false;
	// Inside link/image TEXT the outer anchor already owns the content —
	// a badge there would nest <a> inside <a> (same guard the fedify
	// markdown-it-mention plugin applies via linkDepth tracking).
	if (state.linkLevel > 0) return false;
	const m = MENTION_AT_POS_RE.exec(src.slice(pos, state.posMax));
	if (!m) return false;
	if (!silent) {
		const token = state.push("sf_mention", "", 0);
		token.meta = { prefix: m[1], name: m[2], type: m[3], id: m[4] };
	}
	state.pos += m[0].length;
	return true;
}

export function sfMentionPlugin(md: any): void {
	md.inline.ruler.before("link", "sf_mention", sfMentionInline);
	md.renderer.rules.sf_mention = (tokens: any[], idx: number) => {
		const meta = tokens[idx]?.meta ?? {};
		return mentionBadgeHtml(String(meta.name ?? ""), String(meta.type ?? ""), String(meta.id ?? ""));
	};
}
