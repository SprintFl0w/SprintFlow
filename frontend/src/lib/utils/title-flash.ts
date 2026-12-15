/**
 * Title flash on new notifications (2026-10 user mandate): when a
 * notification arrives while the tab is BACKGROUNDED, the browser tab's
 * title alternates with a 🔔 banner AND the favicon swaps to a glowing
 * red-alert version, so the user notices from the tab strip. Flashing
 * stops the moment the tab is focused again (title + favicon restored).
 *
 * One flasher per tab — repeated notifications while already flashing
 * only keep it alive, never stack intervals.
 *
 * The alert favicon is drawn at runtime on a canvas: the app icon washed
 * red with a white "!" badge. No extra asset to maintain; falls back to
 * a solid red square if the source icon can't be loaded.
 */
const FLASH_MS = 1000;
const BANNER = "🔔 New notification — SprintFlow";

let flashTimer: ReturnType<typeof setInterval> | null = null;
let originalTitle = "";
let originalHref = "";
let restoreListener: (() => void) | null = null;

/** The site's favicon <link> (created if the page somehow lacks one). */
function faviconLink(): HTMLLinkElement | null {
	if (typeof document === "undefined") return null;
	let link = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
	if (!link) {
		link = document.createElement("link");
		link.rel = "icon";
		document.head.appendChild(link);
	}
	return link;
}

/** Paint a 64×64 alert favicon: red-washed icon + white "!" badge. */
function drawAlertFavicon(srcHref: string): Promise<string | null> {
	return new Promise((resolve) => {
		if (typeof document === "undefined") return resolve(null);
		const canvas = document.createElement("canvas");
		canvas.width = 64;
		canvas.height = 64;
		const ctx = canvas.getContext("2d");
		if (!ctx) return resolve(null);
		const finish = () => {
			// red wash + ring — reads as "attention" at 16×16 tab scale
			ctx.globalAlpha = 0.85;
			ctx.drawImage(img, 0, 0, 64, 64);
			ctx.globalAlpha = 1;
			ctx.fillStyle = "rgba(214, 69, 69, 0.5)";
			ctx.fillRect(0, 0, 64, 64);
			ctx.fillStyle = "#D64545";
			ctx.beginPath();
			ctx.arc(46, 46, 17, 0, Math.PI * 2);
			ctx.fill();
			ctx.strokeStyle = "#fff";
			ctx.lineWidth = 3;
			ctx.stroke();
			ctx.fillStyle = "#fff";
			ctx.fillRect(44, 36, 4, 13);
			ctx.fillRect(44, 52, 4, 4);
			resolve(canvas.toDataURL("image/png"));
		};
		const img = new Image();
		img.onload = finish;
		img.onerror = () => {
			// fallback: solid red square with the same badge
			ctx.fillStyle = "#D64545";
			ctx.fillRect(0, 0, 64, 64);
			ctx.fillStyle = "#fff";
			ctx.fillRect(28, 14, 8, 24);
			ctx.fillRect(28, 44, 8, 8);
			resolve(canvas.toDataURL("image/png"));
		};
		img.src = srcHref;
	});
}

export function flashTitleOnNotification(): void {
	if (typeof document === "undefined") return;
	if (!document.hidden) return; // tab is focused — the user sees it anyway
	if (flashTimer) return; // already flashing

	originalTitle = document.title;
	const link = faviconLink();
	originalHref = link?.href ?? "";

	// alternate title + favicon on the SAME interval — one tick does both
	let alertHref: string | null = null;
	let on = false;
	void drawAlertFavicon(originalHref).then((data) => {
		alertHref = data;
		if (flashTimer && on && link && alertHref) link.href = alertHref;
	});

	flashTimer = setInterval(() => {
		on = !on;
		document.title = on ? BANNER : originalTitle;
		if (link && alertHref) link.href = on ? alertHref : originalHref;
	}, FLASH_MS);

	restoreListener = () => {
		if (document.hidden) return;
		stopTitleFlash();
	};
	document.addEventListener("visibilitychange", restoreListener);
}

export function stopTitleFlash(): void {
	if (flashTimer) {
		clearInterval(flashTimer);
		flashTimer = null;
	}
	if (restoreListener) {
		document.removeEventListener("visibilitychange", restoreListener);
		restoreListener = null;
	}
	if (originalTitle) document.title = originalTitle;
	if (originalHref) {
		const link = faviconLink();
		if (link) link.href = originalHref;
	}
	originalTitle = "";
	originalHref = "";
}
