<script lang="ts">
	import { browser } from "$app/environment";
	import { goto } from "$app/navigation";
	import sprintflowLogo from "$lib/assets/Sprintflow.png";
	import { hydrateSessionUser } from "$lib/services/session";
	import { getApiUrl } from "$lib/api/config";
	import { startMobileSso, usesMobileSso } from "$lib/services/native/mobile-sso";
	import { clearMobileSession, isNativeSession, requireSecureMobileApi, saveMobileRefreshToken } from "$lib/services/native/secure-session";
	import { onMount } from "svelte";

	let email = $state("");
	let password = $state("");
	let error = $state("");
	let loading = $state(false);
	let mfaRequired = $state(false);
	let mfaChallenge = $state("");
	let verificationCode = $state("");

	// SSO providers configured on the server (Authentik, Casdoor, …)
	interface SsoProvider {
		name: string;
		displayName: string;
		kind: "oauth" | "oidc";
	}
	let ssoProviders = $state<SsoProvider[]>([]);
	let ssoLoading = $state<string | null>(null);
	// ?sso=<provider> auto-starts SSO once providers load — the enrollment
	// flow's zero-click redirect lands here (login?sso=authentik) because the
	// OAuth callback requires a server-minted state (the init route mints it).
	let ssoAutoStarted = $state(false);
	// Deep-link invite target (?next=<encoded in-app path>): must be captured
	// BEFORE autoStartFromUrl strips the query — it rides the OAuth state
	// through the provider round-trip and the password-login redirect.
	let nextTarget = $state("");
	let nextCaptured = false;
	function captureNext() {
		if (nextCaptured) return nextTarget;
		nextCaptured = true;
		const raw = new URLSearchParams(window.location.search).get("next") || "";
		// same-origin app paths only — never navigate off-app with it; a
		// next pointing back at /login (redirect-loop artifact) is ignored
		nextTarget =
			raw.startsWith("/") && !raw.startsWith("//") && !raw.startsWith("/\\") && !raw.startsWith("/login")
				? raw
				: "";
		return nextTarget;
	}
	onMount(() => {
		const onError = (event: Event) => { error = (event as CustomEvent<string>).detail; ssoLoading = null; };
		window.addEventListener("sprintflow-mobile-sso-error", onError);
		return () => window.removeEventListener("sprintflow-mobile-sso-error", onError);
	});

	$effect(() => {
		if (!browser) return;
		(async () => {
			captureNext();
			try {
				const res = await fetch(getApiUrl("/config/oauth"));
				if (!res.ok) return;
				const data = await res.json();
				ssoProviders = (data.providers ?? []) as SsoProvider[];
			} catch {
				// SSO is optional — login form still works when the probe fails
			}
			await autoStartFromUrl();
		})();
	});

	async function autoStartFromUrl() {
		if (!browser || ssoAutoStarted) return;
		const params = new URLSearchParams(window.location.search);
		const wanted = params.get("sso");
		if (!wanted) return;
		ssoAutoStarted = true; // once — never re-fire (a failure must not loop)
		// strip the param so a retry/refresh lands on the plain login form
		history.replaceState({}, "", window.location.pathname);
		const provider = ssoProviders.find((p) => p.name === wanted);
		if (provider) await startSso(provider);
	}

	async function startSso(provider: SsoProvider) {
		error = "";
		ssoLoading = provider.name;
		try {
			if (usesMobileSso() && provider.kind === "oidc") {
				await startMobileSso(provider.name);
				ssoLoading = null;
				return;
			}
			const redirectUrl = `${window.location.origin}/auth/${provider.name}/callback`;
			const base = provider.kind === "oidc" ? `/auth/oauth/oidc/${provider.name}` : `/auth/oauth/${provider.name}`;
			// the deep-link target rides the SIGNED state through the provider —
			// the backend re-emits it as ?next= on the callback redirect
			const next = captureNext();
			const nextParam = next ? `&next=${encodeURIComponent(next)}` : "";
			const res = await fetch(`${getApiUrl(base)}?redirect_url=${encodeURIComponent(redirectUrl)}${nextParam}`);
			const data = await res.json().catch(() => ({}));
			const authorizationUrl = data.authorizationUrl ?? data.authorization_url;
			if (!res.ok || !authorizationUrl) {
				throw new Error(data.detail || `${provider.displayName} SSO is not available`);
			}
			// top-level navigation — the provider round-trips back to the
			// callback route with the session
			window.location.href = authorizationUrl;
		} catch (e: any) {
			error = e.message || "Could not start single sign-on.";
			ssoLoading = null;
		}
	}

	async function handleSubmit(e: Event) {
		e.preventDefault();
		error = "";
		loading = true;

		try {
			const mobile = isNativeSession();
			if (mobile) requireSecureMobileApi();
			const value = verificationCode.trim();
			const headers: Record<string, string> = {
				"Content-Type": mfaRequired ? "application/json" : "application/x-www-form-urlencoded",
			};
			if (mobile) headers["X-SprintFlow-Mobile"] = "1";
			if (mobile && mfaRequired) headers["X-SprintFlow-Mfa-Challenge"] = mfaChallenge;
			const body = mfaRequired
				? JSON.stringify(/^\d{6}$/.test(value) ? { code: value } : { recovery_code: value })
				: new URLSearchParams({ username: email, password });
			const res = await fetch(getApiUrl(mfaRequired ? "/mfa/challenge/verify" : "/access/login"), {
				method: "POST", headers, body, credentials: "include",
			});

			if (!res.ok) {
				const errorData = await res.json().catch(() => ({}));
				throw new Error(errorData.detail || errorData.title || "Login failed");
			}

			const data = await res.json();
			if (data.mfaRequired || data.mfa_required) {
				if (mobile && !data.challenge) throw new Error("Missing verification challenge.");
				mfaChallenge = data.challenge || "";
				mfaRequired = true;
				password = "";
				return;
			}
			if (typeof data.access_token !== "string" || !data.access_token) throw new Error("No session token was returned.");
			if (mobile) await saveMobileRefreshToken(data.refresh_token);

			if (browser) {
				localStorage.setItem("token", data.access_token);
				// The login response carries only tokens — fetch the real
				// profile (with id) for the user/{id} socket channel.
				let user = (await hydrateSessionUser(data.access_token, email)) || data.user || null;
				// A newer sign-in or logout may have replaced this session while
				// the profile request was in flight.
				if (localStorage.getItem("token") !== data.access_token) return;
				if (mobile && !user) {
					localStorage.removeItem("token");
					await clearMobileSession().catch(() => {});
					throw new Error("Could not load your profile. Please try signing in again.");
				}
				if (!user) {
					user = {
						email: email,
						isSuperuser: data.extras?.is_superuser || false,
						isVerified: data.extras?.is_verified || false,
					};
				}
				localStorage.setItem("user", JSON.stringify(user));

				// An explicit ?next= deep link wins (invite links carry
				// `?call=meeting` — losing it kills the auto-join); fall back
				// to the last visited route, then the dashboard. Same-origin
				// app paths only — never navigate off-app with it. A stale
				// SSO-callback stash is treated as absent (it would just bounce
				// back through the callback).
				const candidate = nextTarget || localStorage.getItem("sprintflow-last-route");
				const safeRoute =
					candidate &&
					candidate.startsWith("/") &&
					!candidate.startsWith("//") &&
					!candidate.startsWith("/\\") &&
					!candidate.startsWith("/auth/")
						? candidate
						: "/dashboard";
				goto(safeRoute, { replaceState: true });
			}
		} catch (e: any) {
			error = e.message || "Login failed. Please try again.";
		} finally {
			loading = false;
		}
	}
</script>

<div class="login-container">
  <div class="login-box">
    <img class="login-logo" src={sprintflowLogo} alt="SprintFlow" />
    <h1 class="login-title">SprintFlow</h1>
    <p class="login-subtitle">Sign in to your account</p>
    
    {#if error}
      <div class="error-banner">{error}</div>
    {/if}
    
    <form onsubmit={handleSubmit} class="login-form">
      {#if !mfaRequired}
      <div class="form-group">
        <label for="email">Email</label>
        <input
          class="form-input"
          type="email"
          id="email"
          name="username"
          bind:value={email}
          placeholder="you@example.com"
          autocomplete="username"
          autocapitalize="none"
          spellcheck="false"
          required
        />
      </div>
      
      <div class="form-group">
        <label for="password">Password</label>
        <input
          class="form-input"
          type="password"
          id="password"
          name="password"
          bind:value={password}
          placeholder="••••••••"
          autocomplete="current-password"
          required
        />
      </div>
      {:else}
      <div class="form-group">
        <label for="verification-code">Authenticator or recovery code</label>
        <input class="form-input" id="verification-code" bind:value={verificationCode} autocomplete="one-time-code" required />
      </div>
      {/if}
      
      <button type="submit" class="login-btn" disabled={loading}>
        {loading ? 'Signing in...' : mfaRequired ? 'Verify and sign in' : 'Sign In'}
      </button>
      {#if mfaRequired}
        <button type="button" onclick={() => { mfaRequired = false; mfaChallenge = ""; verificationCode = ""; error = ""; }}>Back to sign in</button>
      {/if}
    </form>

    {#if ssoProviders.length > 0}
      <div class="sso-section">
        <div class="sso-divider"><span>or continue with</span></div>
        {#each ssoProviders as provider (provider.name)}
          <button
            class="sso-btn"
            onclick={() => startSso(provider)}
            disabled={ssoLoading !== null}
          >
            {#if ssoLoading === provider.name}
              Redirecting to {provider.displayName}…
            {:else}
              <span class="sso-icon">🔐</span> Continue with {provider.displayName}
            {/if}
          </button>
        {/each}
      </div>
    {/if}

    <div class="login-footer">
      <p>Ask an administrator for an account — or sign in with SSO above.</p>
    </div>
  </div>
</div>

<style>
  .login-container {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 100vh;
    background: var(--bg-deep);
  }
  
  .login-box {
    background: var(--bg-surface);
    border: 1px solid var(--border-subtle);
    border-radius: 12px;
    padding: 32px;
    width: 100%;
    max-width: 400px;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.4);
  }
  
  .login-logo {
    width: 72px;
    height: 72px;
    object-fit: contain;
    display: block;
    margin: 0 auto 18px;
    border-radius: 16px;
    /* Dark app-icon plate (--logo-plate-* in app.css): the mark's pale
       orbit ring needs dark behind it — on light themes it vanished. */
    background: var(--logo-plate-bg);
    border: var(--logo-plate-border);
    box-shadow: var(--logo-plate-shadow);
    padding: 8px;
  }
  
  .login-title {
    font-size: 23px;
    font-weight: 600;
    color: var(--text-primary);
    text-align: center;
    margin-bottom: 8px;
  }
  
  .login-subtitle {
    font-size: 13px;
    color: var(--text-tertiary);
    text-align: center;
    margin-bottom: 24px;
  }
  
  .login-form {
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  
  .form-group {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  /* flex+gap handles the spacing — the utility's label margin is off. */
  .form-group > label {
    margin-bottom: 0;
  }

  .login-btn {
    background: var(--accent);
    color: white;
    border: none;
    border-radius: 6px;
    padding: 12px;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    transition: background 0.15s;
    margin-top: 8px;
  }
  
  .login-btn:hover:not(:disabled) {
    background: var(--accent-hover);
  }
  
  .login-btn:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
  
  .login-footer {
    margin-top: 24px;
    padding-top: 16px;
    border-top: 1px solid var(--border-subtle);
  }

  /* ── SSO buttons (Authentik / Casdoor / …) ── */
  .sso-section {
    margin-top: 20px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .sso-divider {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 4px;
    color: var(--text-tertiary);
    font-size: 10.5px;
  }

  .sso-divider::before,
  .sso-divider::after {
    content: "";
    flex: 1;
    height: 1px;
    background: var(--border-subtle);
  }

  .sso-btn {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    width: 100%;
    padding: 9px 12px;
    border-radius: 8px;
    border: 1px solid var(--border-default);
    background: var(--bg-elevated);
    color: var(--text-primary);
    font-size: 12.5px;
    font-weight: 500;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }

  .sso-btn:hover:not(:disabled) {
    border-color: var(--accent);
    background: var(--bg-highlight);
  }

  .sso-btn:disabled {
    opacity: 0.6;
    cursor: wait;
  }

  .sso-icon {
    font-size: 14px;
  }
  
  .login-footer p {
    font-size: 11px;
    color: var(--text-tertiary);
    text-align: center;
  }
  
  .login-footer code {
    background: var(--bg-highlight);
    padding: 2px 6px;
    border-radius: 4px;
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    color: var(--text-secondary);
  }

  @media (max-width: 767px) {
    .login-container { height: 100dvh; min-height: 0; overflow-y: auto; padding: 16px; }
    .login-box { padding: 24px 20px; margin: auto; }
  }
</style>
