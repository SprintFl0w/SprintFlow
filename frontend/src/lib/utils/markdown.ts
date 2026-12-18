import MarkdownIt from "markdown-it";
import githubAlerts from "markdown-it-github-alerts";
import taskCheckbox from "markdown-it-task-checkbox";
import { sfReplyRefPlugin, type SfRefEnv } from "./markdown-reply-ref";
import { sfMentionPlugin, mentionBadgeHtml } from "./markdown-mention";

// perf(2026-09): import the CORE hljs build and register only the languages
// this app highlights. The old `import hljs from "highlight.js"` pulled the
// full registry (190+ grammars, ~1MB of JS parsed + registered on every page
// that renders markdown — login included) just to auto-detect a 14-language
// subset. `highlightAuto` only considers registered languages, so a bounded
// registry gives identical results at a fraction of the cost.
// Static imports keep registration synchronous — the first rendered fence is
// already highlightable.
import hljs from "highlight.js/lib/core";
import python from "highlight.js/lib/languages/python";
import javascript from "highlight.js/lib/languages/javascript";
import typescript from "highlight.js/lib/languages/typescript";
import json from "highlight.js/lib/languages/json";
import bash from "highlight.js/lib/languages/bash";
import sql from "highlight.js/lib/languages/sql";
import xml from "highlight.js/lib/languages/xml"; // html
import css from "highlight.js/lib/languages/css";
import markdown from "highlight.js/lib/languages/markdown";
import yaml from "highlight.js/lib/languages/yaml";
import dockerfile from "highlight.js/lib/languages/dockerfile";
import go from "highlight.js/lib/languages/go";
import rust from "highlight.js/lib/languages/rust";
import java from "highlight.js/lib/languages/java";
import plaintext from "highlight.js/lib/languages/plaintext";

hljs.registerLanguage("python", python);
hljs.registerLanguage("javascript", javascript);
hljs.registerLanguage("typescript", typescript);
hljs.registerLanguage("json", json);
hljs.registerLanguage("bash", bash);
hljs.registerLanguage("sql", sql);
hljs.registerLanguage("html", xml);
hljs.registerLanguage("css", css);
hljs.registerLanguage("markdown", markdown);
hljs.registerLanguage("yaml", yaml);
hljs.registerLanguage("dockerfile", dockerfile);
hljs.registerLanguage("go", go);
hljs.registerLanguage("rust", rust);
hljs.registerLanguage("java", java);
hljs.registerLanguage("plaintext", plaintext);
// aliases so `sh|shell|zsh|js|ts|py|htm|xml|yml` fences hit the registry
hljs.registerAliases(["sh", "shell", "zsh"], { languageName: "bash" });
hljs.registerAliases(["js"], { languageName: "javascript" });
hljs.registerAliases(["ts"], { languageName: "typescript" });
hljs.registerAliases(["py"], { languageName: "python" });
hljs.registerAliases(["htm", "xml"], { languageName: "html" });
hljs.registerAliases(["yml"], { languageName: "yaml" });

// Common languages for auto-detection when a fence has no lang tag.
// highlightAuto over the full registry is slow; a subset keeps it snappy.
const HLJS_AUTO_LANGUAGES = [
	"python",
	"javascript",
	"typescript",
	"json",
	"bash",
	"sql",
	"html",
	"css",
	"markdown",
	"yaml",
	"dockerfile",
	"go",
	"rust",
	"java",
];

const md = new MarkdownIt({
	html: false,
	breaks: true,
	linkify: true,
	typographer: false,
})
	.use(githubAlerts)
	.use(sfReplyRefPlugin)
	.use(sfMentionPlugin)
	.use(taskCheckbox, {
		divWrap: false,
		divClass: "task-list",
		inputClass: "task-checkbox",
		checkedClass: "checked",
		ulClass: "task-list",
		liClass: "task-list-item",
	});

// ── INLINE VIDEO (2026-12): an image ref carrying the `"video"` title
// marker (spliced by attachment-markdown.ts) — or a video-extension URL —
// renders as an inline player instead of a broken <img>. Only the src is
// interpolated (markdown-it escapes it; html:false blocks raw HTML).
const VIDEO_EXT = /\.(mp4|webm|mov|m4v|mkv|avi|ogv)(\?|#|$)/i;
const defaultImage =
	md.renderer.rules.image ??
	((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options));
md.renderer.rules.image = (tokens, idx, options, env, self) => {
	const token = tokens[idx];
	const src = token.attrGet("src") ?? "";
	const title = token.attrGet("title") ?? "";
	if (title !== "video" && !VIDEO_EXT.test(src)) {
		return defaultImage(tokens, idx, options, env, self);
	}
	const safeSrc = md.utils.escapeHtml(src);
	const label = md.utils.escapeHtml(token.content || "video");
	return `<video class="video-md" controls preload="metadata" src="${safeSrc}" title="${label}"></video>`;
};

// External links open in a NEW TAB — a clicked URL must never navigate the
// app (and any active call/meeting) away from the user. Covers both
// `[text](url)` links and bare linkified URLs (`linkify: true`); both emit
// `link_open` tokens. Relative/app-internal links stay same-tab (SvelteKit
// client-routes them) and `mailto:`/other schemes are left untouched (a
// target on mailto just opens a blank tab in some browsers).
const defaultLinkOpen =
	md.renderer.rules.link_open ??
	((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options));
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
	const href = tokens[idx].attrGet("href") ?? "";
	if (/^(https?:)?\/\//i.test(href)) {
		tokens[idx].attrSet("target", "_blank");
		// The new tab must not reach back into this one (window.opener) and
		// must not leak the app URL as referrer.
		tokens[idx].attrSet("rel", "noopener noreferrer");
	}
	return defaultLinkOpen(tokens, idx, options, env, self);
};

// ── Mermaid diagrams (```mermaid fences) ────────────────────────────────
// A mermaid fence is NOT highlighted: it becomes a controlled raw-HTML
// marker that the client-side enhancer (utils/mermaid.ts, wired by the
// mermaidEnhance action) hydrates into an SVG figure. The source is
// escaped HERE exactly once, inside <code class="sf-mermaid-src"> — the
// code element's textContent is the ONLY thing hydration reads, so no
// HTML can inject through the diagram source (md.options.highlight is
// bypassed for this language by handling the fence in the rule itself;
// every other fence falls through to the default renderer unchanged).
const defaultFence =
	md.renderer.rules.fence ??
	((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options));
md.renderer.rules.fence = (tokens, idx, options, env, self) => {
	const token = tokens[idx];
	if ((token.info || "").trim().toLowerCase() === "mermaid") {
		return `<pre class="sf-mermaid" data-sf-mermaid><code class="sf-mermaid-src">${md.utils.escapeHtml(
			token.content ?? "",
		)}</code></pre>\n`;
	}
	return defaultFence(tokens, idx, options, env, self);
};

// Syntax highlighting. markdown-it escapes the fence content itself, so
// `str` arrives RAW — never pre-escape it before calling highlight.js
// (pre-escaping is what turned quotes into &quot; inside code blocks).
md.options.highlight = (str: string, lang: string) => {
	const language = (lang || "").trim().toLowerCase();
	if (language && hljs.getLanguage(language)) {
		try {
			return hljs.highlight(str, { language, ignoreIllegals: true }).value;
		} catch {
			// fall through to auto/escape below
		}
	}
	if (!language) {
		try {
			return hljs.highlightAuto(str, HLJS_AUTO_LANGUAGES).value;
		} catch {
			// fall through to plain escaping
		}
	}
	return md.utils.escapeHtml(str);
};

// Mentions: [@Name](user:<uuid>) / ([@Name](team:<uuid>)) — and the place
// mentions typed through the quick-mention triggers: [#Stream](stream:<uuid>)
// and [#Stream>Topic](topic:<topicId>:<streamId>). Parsing + badge markup
// live in the sfMentionPlugin (markdown-mention.ts) — the old
// %%SFMENTIONn%% placeholder swap around md.render is gone (its post-render
// substitute ran over code spans, and a user-typed literal placeholder
// adopted an earlier mention's badge).
const MENTION_REGEX = /\[([@#])([^\]]+)\]\((user|team|stream|topic):([^)]+)\)/g;

// `>>shortid` refs are parsed NATIVELY by the sfReplyRefPlugin (block rule
// claims ref-leading lines before blockquote eats them; inline rule emits
// sf_reply_ref tokens). Feed rendering passes env.sfResolve to link them to
// the loaded message set; without a resolver (descriptions) they render as
// the inert .msg-ref-plain chip. The old @@REF sentinel pre/post-processing
// around md.render is gone.

export function renderMarkdown(text: string, env?: SfRefEnv): string {
	if (!text) return "";

	try {
		// NOTE: the source is NOT pre-escaped here. markdown-it already
		// escapes raw HTML (html: false) and escapes code-fence and
		// inline-code content exactly once; pre-escaping the whole message
		// used to double-escape quotes inside code (`&quot;` showing as
		// literal text) and feed mangled text to highlight.js.
		return md.render(text, env ?? {});
	} catch {
		return escapeHtml(text);
	}
}

export function renderMentions(content: string): string {
	return content.replace(MENTION_REGEX, (_m, _prefix, name: string, type: string, id: string) =>
		mentionBadgeHtml(name, type, id),
	);
}

function escapeHtml(text: string): string {
	const map: Record<string, string> = {
		"&": "&amp;",
		"<": "&lt;",
		">": "&gt;",
		'"': "&quot;",
		"'": "&#39;",
	};

	return text.replace(/[&<>"']/g, (c) => map[c]);
}
