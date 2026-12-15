/**
 * mermaid.ts — lazy Mermaid.js hydration for fenced ```mermaid blocks.
 *
 * renderMarkdown() turns a mermaid fence into a controlled marker
 * (`pre.sf-mermaid > code.sf-mermaid-src`, source escaped once in
 * utils/markdown.ts). This module loads mermaid ON DEMAND — a dynamic
 * `import()` keeps it out of the main bundle (it lands in its own split
 * chunk) — initializes it once with the theme matching `html[data-theme]`
 * (light for every Light & Bright theme, dark otherwise) and replaces the
 * marker with the rendered SVG on success.
 *
 * Failure policy: a diagram that does not parse NEVER becomes a blank box —
 * the pre gains `sf-mermaid-failed` and the escaped source code block stays
 * visible, styled like a normal code fence.
 *
 * Render order matters: mermaid render ids are GLOBAL (every call registers
 * `#sfm-n` on the shared document), so callers must render sequentially —
 * the mermaidEnhance action owns a promise queue for exactly that.
 */
import type { Mermaid } from "mermaid";

/** The canonical Light & Bright set (services/theme.ts + themes/light.css —
 *  a cheap membership check; theme switching mid-session just re-evaluates
 *  on the next diagram render). */
const LIGHT_THEMES: ReadonlySet<string> = new Set([
	"sprintflow-light",
	"github-light",
	"catppuccin-latte",
	"solarized-light",
	"paper-ink",
	"dawn-mist",
	"matcha-cream",
	"sakura-bloom",
]);

/** Lazily-resolved mermaid module singleton — the ONLY import of mermaid
 *  in the app, and never evaluated until the first diagram renders. */
let mermaidModule: Promise<Mermaid> | null = null;

function getMermaid(): Promise<Mermaid> {
	if (!mermaidModule) {
		mermaidModule = import("mermaid").then((mod) => {
			const mermaid = mod.default;
			const theme = LIGHT_THEMES.has(
				document.documentElement.getAttribute("data-theme") ?? "",
			)
				? "default"
				: "dark";
			mermaid.initialize({
				startOnLoad: false,
				securityLevel: "strict",
				theme,
			});
			return mermaid;
		});
		// A failed chunk load evicts the cache so a later render can retry
		// (and the rejection doesn't poison every future diagram).
		mermaidModule.catch(() => {
			mermaidModule = null;
		});
	}
	return mermaidModule;
}

/** Global render-id sequence (mermaid ids are document-wide). */
let renderSeq = 0;

/**
 * Hydrate one `pre.sf-mermaid` marker into an SVG figure. Idempotent per
 * element (`data-sf-mermaid-done`), safe to call repeatedly from a
 * MutationObserver-driven action.
 */
export async function renderMermaidElement(el: HTMLElement): Promise<void> {
	if (el.dataset.sfMermaidDone) return;
	// Claim BEFORE the await: a streaming re-render can re-run the scan while
	// a render is in flight, and two renders of the same pre must never race.
	el.dataset.sfMermaidDone = "1";

	const source = el.querySelector("code.sf-mermaid-src")?.textContent ?? "";
	if (!source.trim()) {
		el.classList.add("sf-mermaid-failed");
		return;
	}

	try {
		const mermaid = await getMermaid();
		const { svg } = await mermaid.render(`sfm-${++renderSeq}`, source);
		const figure = document.createElement("div");
		figure.className = "sf-mermaid-figure";
		figure.innerHTML = svg; // mermaid 'strict' securityLevel sanitizes
		el.replaceChildren(figure);
	} catch (err) {
		console.warn("[mermaid] render failed — keeping the source visible:", err);
		// Leave the escaped source <code> exactly where it is; the failure
		// class only restyles it (never a blank box).
		el.classList.add("sf-mermaid-failed");
	}
}
