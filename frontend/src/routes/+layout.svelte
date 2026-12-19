<script lang="ts">
	import { onMount } from "svelte";
	import { browser } from "$app/environment";
	import { goto } from "$app/navigation";
	import "../app.css";
	import AmbientBackground from "$lib/components/AmbientBackground.svelte";
	import DialogHost from "$lib/components/DialogHost.svelte";
	import { startFileDropGuard } from "$lib/utils/file-drop";

	import { registerServiceWorker } from "$lib/services/desktop-notifications";
	import { installNativeFileInputs } from "$lib/services/native/file-inputs";
	import { installMobileSso } from "$lib/services/native/mobile-sso";
	import { alertDialog } from "$lib/services/dialogs.svelte";

	// Register on every entry point, including login, for PWA installation.
	onMount(() => {
		void registerServiceWorker();
		let stopSso = () => {};
		let destroyed = false;
		void installMobileSso().then((stop) => { if (destroyed) stop(); else stopSso = stop; });
		const stopInputs = installNativeFileInputs((message) => {
			void alertDialog({ title: "Attachment unavailable", message, tone: "error" });
		});
		return () => { destroyed = true; stopSso(); stopInputs(); };
	});

	let user = $state<{ email: string; isSuperuser: boolean; isVerified: boolean } | null>(null);
	let token = $state<string | null>(null);

	// Apply theme on mount (pre-hydration; the theme service takes over)
	if (browser) {
		const savedRaw = localStorage.getItem("sprintflow-theme");
		// legacy ids migrate (zulip -> sprintflow); fresh browsers get the
		// SprintFlow brand theme — NOT linear (the old fallback here)
		const savedTheme = savedRaw === "zulip" ? "sprintflow" : savedRaw || "sprintflow";
		document.documentElement.setAttribute("data-theme", savedTheme);
		if (["aurora-frost", "sprintflow-frost", "obsidian-hex", "lava-lamp", "nebula", "obsidian-glass", "nebula-glass", "star-field", "sprintflow-flow", "spice-flow", "ion-stream", "cherenkov-pond", "photon-duality", "cherenkov-grid", "photon-duality-grid", "void-tempest", "astral-beacon", "universe-travel", "alien-clouds", "eventide", "sunlit-shallows", "firefly-hollow", "kaleido-drift", "silk-mesh", "rainfall-glass", "abyssal-glow"].includes(savedTheme)) {
			document.documentElement.setAttribute("data-frost", "true");
		} else {
			document.documentElement.removeAttribute("data-frost");
		}
	}

	// Load from localStorage on mount
	if (browser) {
		token = localStorage.getItem("token");
		const storedUser = localStorage.getItem("user");
		if (storedUser) {
			try {
				user = JSON.parse(storedUser);
			} catch {
				user = null;
				localStorage.removeItem("user");
			}
		}
	}

	// Redirect unauthenticated users to login (only once)
	$effect(() => {
		if (!browser || window.location.pathname === "/login" || window.location.pathname === "/logout") return;

		if (!token) {
			// Deep-link invites: the exact wanted URL (incl. `?call=meeting`)
			// rides `?next=` through the login page and the SIGNED OAuth state
			// (localStorage alone can't cross an SSO round-trip from a fresh
			// browser profile). Same-origin app paths only — never off-app.
			const wanted = window.location.pathname + window.location.search;
			const safe = wanted.startsWith("/") && !wanted.startsWith("//") && !wanted.startsWith("/\\");
			// Never remember an SSO callback as "where the user was": it is a
			// transient hop and carries the bearer token in its query. A
			// first-visit callback would otherwise become last-route, and the
			// callback page would navigate to ITSELF after hydration (same-URL
			// goto is a no-op → spinner forever).
			if (safe && !window.location.pathname.startsWith("/auth/")) {
				// Stash BEFORE any child effect runs: the call-join strip removes
				// `?call=` from the URL during this same mount flush, and a 401
				// refresh-failure bounce later would lose it. Login restores
				// path + query from this key (its original contract).
				localStorage.setItem("sprintflow-last-route", wanted);
			}
			goto(safe ? `/login?next=${encodeURIComponent(wanted)}` : "/login", { replaceState: true });
		} else if (window.location.pathname === "/login" || window.location.pathname === "/logout") {
			goto("/dashboard", { replaceState: true });
		}
	});

	// Desktop drag-and-drop guard: files released OUTSIDE one of the app's
	// drop zones must never make the browser navigate to them (Chrome, Safari
	// and Firefox all open a dropped file otherwise). The zones themselves are
	// `fileDropZone` opt-ins — see utils/file-drop.ts.
	$effect(() => {
		if (!browser) return;
		const stopGuard = startFileDropGuard();
		return () => stopGuard();
	});

	// Build-time public configuration (Vite env, baked into the artifact).
	// import.meta.env rather than $env/static/public: absent vars evaluate to
	// undefined instead of failing the build — analytics-off must still build.
	const umamiWebsiteId: string | undefined = import.meta.env.VITE_UMAMI_WEBSITE_ID;

	// Analytics tag is PROBED, not static (2026-12-19): instances without the
	// Umami proxy (UMAMI_INTERNAL_URL unset) serve the SPA fallback at
	// /script.js — text/html — and the browser refuses to execute it
	// (console MIME errors on every page). Fetch first, inject only when the
	// proxy really answers JavaScript; the HTML cache makes the second load free.
	$effect(() => {
		if (!browser || !umamiWebsiteId) return;
		fetch("/script.js")
			.then((r) => {
				const type = r.headers.get("content-type") ?? "";
				if (!r.ok || !type.includes("javascript")) return;
				const s = document.createElement("script");
				s.defer = true;
				s.src = "/script.js";
				s.setAttribute("data-website-id", umamiWebsiteId);
				document.head.appendChild(s);
			})
			.catch(() => {});
	});

</script>

<!-- Theme-driven abstract background (WebGPU → WebGL2 → Canvas2D) -->
<AmbientBackground />

{#if user && token}
  <slot {user} {token} />
{:else}
  <slot />
{/if}

<!-- Promise-based confirm/alert/prompt dialogs (dialogs.svelte.ts) — one host for the whole app -->
<DialogHost />

<style>
	:global(body) {
		margin: 0;
		padding: 0;
		background: var(--bg-deepest);
		color: var(--text-primary);
	}

	/* No global page transition - layout stays stable */
	/* Individual content areas animate with Edge Reveal */
</style>
