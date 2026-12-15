<script lang="ts">
import { browser } from "$app/environment";
import { goto } from "$app/navigation";
import sprintflowLogo from "$lib/assets/Sprintflow.png";
import { getApiUrl } from "$lib/api/config";
import { hydrateSessionUser } from "$lib/services/session";

interface Props {
	user: any;
	token: string | null;
	children: any;
}

let { user, token, children }: Props = $props();

let email = $state("");
let password = $state("");
let error = $state("");
let loading = $state(false);

async function handleSubmit(e: Event) {
	e.preventDefault();
	e.stopPropagation();
	error = "";
	loading = true;

	try {
		const params = new URLSearchParams();
		params.append("username", email);
		params.append("password", password);

		const res = await fetch(getApiUrl("/access/login"), {
			method: "POST",
			headers: {
				"Content-Type": "application/x-www-form-urlencoded",
			},
			credentials: "include", // Important: receive refresh token cookie
			body: params,
		});

		if (!res.ok) {
			const errorData = await res.json().catch(() => ({}));
			throw new Error(errorData.detail || errorData.title || "Login failed");
		}

		const data = await res.json();

		if (browser) {
			localStorage.setItem("token", data.access_token);
			// The login response carries only tokens — fetch the real profile
			// (with id) so the omni socket can subscribe to user/{id}.
			let user = (await hydrateSessionUser(data.access_token, email)) || data.user || null;
			if (!user) {
				user = {
					email: email,
					isSuperuser: data.extras?.is_superuser || false,
					isVerified: data.extras?.is_verified || false,
				};
			}
			localStorage.setItem("user", JSON.stringify(user));
			// Use SvelteKit navigation to ensure proper state update
			goto("/", { replaceState: true });
		}
	} catch (e: any) {
		error = e.message || "Login failed. Please try again.";
	} finally {
		loading = false;
	}
}
</script>

{#if user && token}
  {@render children?.()}
{:else}
  <div class="login-container">
    <div class="login-box">
      <img class="login-logo" src={sprintflowLogo} alt="SprintFlow" />
      <h1 class="login-title">SprintFlow</h1>
      <p class="login-subtitle">Sign in to your account</p>
      
      {#if error}
        <div class="error-banner">{error}</div>
      {/if}
      
      <form onsubmit={handleSubmit} class="login-form">
        <div class="form-group">
          <label for="email">Email</label>
          <input
            class="form-input"
            type="email"
            id="email"
            bind:value={email}
            placeholder="you@example.com"
            required
          />
        </div>
        
        <div class="form-group">
          <label for="password">Password</label>
          <input
            class="form-input"
            type="password"
            id="password"
            bind:value={password}
            placeholder="••••••••"
            required
          />
        </div>
        
        <button type="submit" class="login-btn" disabled={loading}>
          {loading ? 'Signing in...' : 'Sign In'}
        </button>
      </form>
      
      <div class="login-footer">
        <p>Demo credentials: <code>test@example.com</code> / <code>password</code></p>
      </div>
    </div>
  </div>
{/if}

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
    width: 52px;
    height: 52px;
    object-fit: contain;
    display: block;
    margin: 0 auto 20px;
    border-radius: 12px;
    /* Dark app-icon plate (--logo-plate-* in app.css) — replaces the old
       barely-visible slate wash; the orbit ring needs dark behind it. */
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
  
  .login-footer p {
    font-size: 11px;
    color: var(--text-tertiary);
    text-align: center;
  }
  
  .login-footer code {
    background: var(--bg-highlight);
    padding: 2px 6px;
    border-radius: 4px;
    font-size: 10px;
    color: var(--text-secondary);
  }
</style>
