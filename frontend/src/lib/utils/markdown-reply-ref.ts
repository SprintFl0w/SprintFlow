/**
 * markdown-it plugin: `>>shortid` reply refs, parsed NATIVELY in the token
 * stream — no sentinel pre/post-processing around md.render.
 *
 * Two rules:
 *  - BLOCK  `sf_reply_ref_block` — a line that STARTS with `>>hex5+` is
 *    claimed BEFORE the blockquote rule can eat it (markdown-it would nest
 *    the `>>` into a double blockquote and swallow the id). The line
 *    becomes an ordinary paragraph so the inline rule below parses the ref
 *    inside it. Only fires where a new block may start (top level,
 *    blockquote, list) — mid-paragraph ref lines stay a softbreak, same
 *    as the old sentinel pipeline.
 *  - INLINE `sf_reply_ref` — `>>hex5+` anywhere in inline content becomes
 *    one token, rendered from env: a jump link when env.sfResolve knows
 *    the target, the inert `>>id` chip (`.msg-ref-plain`, same class the
 *    description renderer has always used) otherwise. The raw sentinel
 *    form can never reach the page.
 *
 * Semantics are identical to the previous sentinel pipeline: a greedy
 * run of 5+ lowercase hex chars right after `>>`; code spans and fences
 * keep `>>…` literal (backticks rule runs before this one, and fence
 * bodies never reach the inline parser). The resolver rides `env`, so
 * this module stays decoupled from the feed's ShortIdMaps.
 */

/** Render-time resolver passed through `md.render(src, env)`. */
export interface SfRefEnv {
	/** Resolve a ref id to a full message id; null/undefined = inert chip. */
	sfResolve?: (short: string) => string | null;
}

const GT = 0x3e; // '>'

function isLowerHex(code: number): boolean {
	return (
		(code >= 0x30 && code <= 0x39) || // 0-9
		(code >= 0x61 && code <= 0x66) // a-f
	);
}

/** `>>hex5+` at the START of a block line — claim the line as a paragraph
 *  so the blockquote tokenizer never swallows the id. */
function sfReplyRefBlock(
	state: any,
	startLine: number,
	_endLine: number,
	silent: boolean,
): boolean {
	const startPos = state.bMarks[startLine] + state.tShift[startLine];
	const maxPos = state.eMarks[startLine];
	if (startPos + 2 > maxPos) return false;
	if (
		state.src.charCodeAt(startPos) !== GT ||
		state.src.charCodeAt(startPos + 1) !== GT
	) {
		return false;
	}
	// greedy hex run — same shape the old sentinel regex matched
	let pos = startPos + 2;
	while (pos < maxPos && isLowerHex(state.src.charCodeAt(pos))) pos++;
	if (pos - (startPos + 2) < 5) return false;
	if (silent) return true;

	const open = state.push("paragraph_open", "p", 1);
	open.map = [startLine, startLine + 1];
	const inline = state.push("inline", "", 0);
	inline.content = state.src.slice(startPos, maxPos);
	inline.map = [startLine, startLine + 1];
	inline.children = [];
	state.push("paragraph_close", "p", -1);
	state.line = startLine + 1;
	return true;
}

/** `>>hex5+` inside inline content → one `sf_reply_ref` token. */
function sfReplyRefInline(state: any, silent: boolean): boolean {
	const src = state.src;
	const pos = state.pos;
	if (pos + 2 > state.posMax) return false;
	if (src.charCodeAt(pos) !== GT || src.charCodeAt(pos + 1) !== GT) return false;
	let end = pos + 2;
	while (end < state.posMax && isLowerHex(src.charCodeAt(end))) end++;
	if (end - (pos + 2) < 5) return false;
	if (!silent) {
		const token = state.push("sf_reply_ref", "", 0);
		token.meta = { id: src.slice(pos + 2, end) };
	}
	state.pos = end;
	return true;
}

export function sfReplyRefPlugin(md: any): void {
	md.block.ruler.before("blockquote", "sf_reply_ref_block", sfReplyRefBlock, {
		alt: ["blockquote", "list"],
	});
	md.inline.ruler.after("backticks", "sf_reply_ref", sfReplyRefInline);
	md.renderer.rules.sf_reply_ref = (
		tokens: any[],
		idx: number,
		_options: unknown,
		env?: SfRefEnv,
	) => {
		const id = String(tokens[idx]?.meta?.id ?? "");
		const resolve = env?.sfResolve;
		const target = resolve ? resolve(id) : null;
		return target
			? `<a class="msg-ref" data-target-id="${target}" title="Jump to message #${id}">&gt;&gt;${id}</a>`
			: `<span class="msg-ref-plain">&gt;&gt;${id}</span>`;
	};
}
