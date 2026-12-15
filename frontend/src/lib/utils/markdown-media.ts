/**
 * Markdown-embedded animated images (2026-10) — the freeze pass.
 *
 * Chat bodies render markdown via {@html}, so `![…](….gif)` images are raw
 * DOM the Svelte templates can't reach. When "disable animated content" is
 * on, `tameMarkdownAnimatedImages()` swaps each gif/webp <img> for its
 * first frame (canvas) with a play button; clicking restores the animated
 * image. Turning the preference back off restores every frozen image.
 *
 * Only extension-bearing URLs (.gif/.webp) are considered — attachment
 * previews go through AnimatedImage (server metadata), and pasted
 * screenshots are PNGs (static). Probing is session-cached in
 * animated-media.ts, so repeat renders cost nothing.
 */
import { fetchAnimationInfo, firstFrameBitmap, isAnimatedMediaUrl } from "./animated-media";

const FROZEN_FLAG = "md-gif-freeze";

export function tameMarkdownAnimatedImages(container: HTMLElement | null, disabled: boolean): void {
	if (!container) return;
	const imgs = Array.from(container.querySelectorAll<HTMLImageElement>("img"));
	for (const img of imgs) {
		if (!isAnimatedMediaUrl(img.getAttribute("src"))) continue;
		if (disabled) void freezeOne(img);
		else unfreeze(img.parentElement);
	}
}

async function freezeOne(img: HTMLImageElement): Promise<void> {
	if (img.dataset.tamed === "1") return;
	const src = img.getAttribute("src");
	if (!src) return;
	img.dataset.tamed = "1"; // one probe per img instance, even when static
	const info = await fetchAnimationInfo(src);
	if (!info?.animated || !img.isConnected) return;
	const bitmap = await firstFrameBitmap(src, 480);
	if (!bitmap || !img.isConnected) return;

	const wrap = document.createElement("span");
	wrap.className = FROZEN_FLAG;
	wrap.dataset.src = src;
	wrap.dataset.alt = img.getAttribute("alt") ?? "";
	const canvas = document.createElement("canvas");
	canvas.width = bitmap.width;
	canvas.height = bitmap.height;
	canvas.getContext("2d")?.drawImage(bitmap, 0, 0);
	const btn = document.createElement("button");
	btn.type = "button";
	btn.className = "md-gif-play";
	btn.title = "Play animation";
	btn.setAttribute("aria-label", "Play animation");
	btn.innerHTML = '<i class="ph ph-play" aria-hidden="true"></i>';
	btn.addEventListener("click", (e) => {
		// play overrides the frozen preference until the next render
		e.preventDefault();
		e.stopPropagation();
		unfreeze(wrap.parentElement);
	});
	img.replaceWith(wrap);
	wrap.append(canvas, btn);
}

function unfreeze(parent: Element | null): void {
	const wrap = parent?.querySelector(`:scope > span.${FROZEN_FLAG}`) as HTMLElement | null;
	if (!wrap) return;
	const img = document.createElement("img");
	img.src = wrap.dataset.src || "";
	img.alt = wrap.dataset.alt || "";
	img.loading = "lazy";
	img.decoding = "async";
	wrap.replaceWith(img);
}
