<script lang="ts">
	/**
	 * SSO callback — the OAuth/OIDC redirect lands here with the session:
	 *   ?token=…&is_new=…&provider=…   (success — full session issued)
	 *   ?error=…&message=…             (failure)
	 *
	 * The backend already set the refresh-token cookie on the redirect, so
	 * storing the access token + hydrated profile completes the same session
	 * shape a password login produces.
	 */
	import { goto } from "$app/navigation";
	import { hydrateSessionUser } from "$lib/services/session";
	import Spinner from "$lib/components/Spinner.svelte";

	let error = $state("");
	let busy = $state(true);
	let message = $state("");

	$effect(() => {
		if (!busy) return;
		(async () => {
			const params = new URLSearchParams(window.location.search);
			const token = params.get("token");
			const provider = params.get("provider");
			const isNew = params.get("is_new") === "true";
			// Deep-link invite: the backend re-emits the state-carried `next` here
			// (invite links carry `?call=meeting` — losing it kills the auto-join).
			const rawNext = params.get("next") || "";
			const nextTarget =
				rawNext.startsWith("/") && !rawNext.startsWith("//") && !rawNext.startsWith("/\\") ? rawNext : "";

			if (params.get("error")) {
				error = params.get("message") || params.get("error") || "Single sign-on failed.";
				busy = false;
				return;
			}
			if (!token) {
				error = "No session token in the callback URL.";
				busy = false;
				return;
			}

			try {
				localStorage.setItem("token", token);
				const user = await hydrateSessionUser(token);
				if (localStorage.getItem("token") !== token) return;
				if (!user) throw new Error("Could not load your profile");
				localStorage.setItem("user", JSON.stringify(user));
				message = provider
					? `Signed in via ${provider}${isNew ? " — welcome!" : ""}`
					: "Signed in";
				// explicit ?next= wins over the remembered route — both are
				// same-origin app paths only (never navigate off-app with them).
				// A remembered route that IS an SSO callback (stale stash from an
				// older build) would send this page back to itself — same-URL goto
				// is a no-op and the spinner never clears — so it is treated as
				// absent and we fall through to the dashboard.
				const lastRoute = localStorage.getItem("sprintflow-last-route");
				const candidate = nextTarget || lastRoute;
				const safeRoute =
					candidate &&
					candidate.startsWith("/") &&
					!candidate.startsWith("//") &&
					!candidate.startsWith("/\\") &&
					!candidate.startsWith("/auth/")
						? candidate
						: "/dashboard";
				goto(safeRoute, { replaceState: true });
			} catch (e: any) {
				if (localStorage.getItem("token") === token) localStorage.removeItem("token");
				error = e?.message || "Could not complete single sign-on.";
				busy = false;
			}
		})();
	});
</script>

<div class="callback-container">
	<div class="callback-box">
		<div class="callback-logo">SF</div>
		{#if busy}
			<h1 class="callback-title">Completing sign-on…</h1>
			<p class="callback-subtitle">Verifying your single sign-on session.</p>
			<div class="spinner-slot" aria-hidden="true"><Spinner size={22} stroke={2} /></div>
		{:else if error}
			<h1 class="callback-title">Sign-on failed</h1>
			<p class="callback-error">{error}</p>
			<a class="callback-back" href="/login">← Back to login</a>
		{:else}
			<h1 class="callback-title">Signed in</h1>
			<p class="callback-subtitle">{message}</p>
		{/if}
	</div>
</div>

<style>
	.callback-container {
		display: flex;
		align-items: center;
		justify-content: center;
		min-height: 100vh;
		background: var(--bg-deep);
	}

	.callback-box {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 12px;
		padding: 40px;
		width: 380px;
		text-align: center;
	}

	.callback-logo {
		width: 48px;
		height: 48px;
		border-radius: 12px;
		background: var(--accent);
		color: white;
		display: flex;
		align-items: center;
		justify-content: center;
		font-weight: 700;
		font-size: 18px;
		margin: 0 auto 16px;
	}

	.callback-title {
		font-size: 17px;
		font-weight: 600;
		color: var(--text-primary);
		margin: 0 0 6px;
	}

	.callback-subtitle {
		font-size: 12px;
		color: var(--text-tertiary);
		margin: 0 0 14px;
	}

	.callback-error {
		font-size: 12px;
		color: #f43f5e;
		background: rgba(244, 63, 94, 0.08);
		border: 1px solid rgba(244, 63, 94, 0.25);
		border-radius: 8px;
		padding: 10px 12px;
		margin: 0 0 14px;
	}

	.callback-back {
		font-size: 12px;
		color: var(--accent);
		text-decoration: none;
	}

	.callback-back:hover {
		text-decoration: underline;
	}

	.spinner-slot {
		display: flex;
		justify-content: center;
		margin: 10px auto 0;
	}
</style>
