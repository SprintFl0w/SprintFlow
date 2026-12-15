/**
 * mermaid-action.ts — Svelte action that hydrates `pre.sf-mermaid` markers
 * produced by renderMarkdown() (utils/markdown.ts) into SVG diagrams.
 *
 * Attach to the element holding the `{@html ...}` markdown output:
 *
 *   <div class="message-text" use:mermaidEnhance>{@html html}</div>
 *
 * Two render triggers, one sequential queue:
 *  - an initial scan of the host (diagrams already in the DOM), and
 *  - a MutationObserver (childList/subtree) so messages STREAMING into a
 *    chat feed hydrate as they land — including when the host's innerHTML
 *    is swapped wholesale by a `{@html}` re-render (the action survives the
 *    swap; every new `pre.sf-mermaid` it introduces is picked up).
 *
 * Renders are SEQUENTIAL by design: mermaid render ids are global to the
 * document, so concurrent renders could collide. The queue is a plain
 * promise chain — no diagram starts before the previous one settles.
 */
import { renderMermaidElement } from "./mermaid";

export function mermaidEnhance(node: HTMLElement) {
	/** Fire-and-forget tail of the render queue. */
	let tail: Promise<void> = Promise.resolve();
	/** Elements already queued (not yet claimed by renderMermaidElement). */
	const queued = new Set<HTMLElement>();

	function enqueue(el: HTMLElement) {
		if (el.dataset.sfMermaidDone || queued.has(el)) return;
		queued.add(el);
		tail = tail
			.then(() => {
				queued.delete(el);
				return renderMermaidElement(el);
			})
			.catch(() => {
				// renderMermaidElement never throws for a bad diagram (it flags
				// sf-mermaid-failed); this guard only keeps the queue alive if
				// something unexpected escapes.
				queued.delete(el);
			});
	}

	function scanSubtree(root: HTMLElement | Node) {
		if (!(root instanceof HTMLElement)) return;
		if (root.matches("pre.sf-mermaid")) enqueue(root);
		root.querySelectorAll<HTMLElement>("pre.sf-mermaid").forEach(enqueue);
	}

	scanSubtree(node);

	const observer = new MutationObserver((records) => {
		for (const record of records) {
			record.addedNodes.forEach(scanSubtree);
		}
	});
	observer.observe(node, { childList: true, subtree: true });

	return {
		destroy() {
			observer.disconnect();
		},
	};
}
