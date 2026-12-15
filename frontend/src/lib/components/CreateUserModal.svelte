<script lang="ts">
	import Dialog from "./Dialog.svelte";
import { getApiUrl } from "$lib/api/config";

interface Props {
	isOpen: boolean;
	onClose: () => void;
	onSuccess: (userId: string) => void;
}

let { isOpen, onClose, onSuccess }: Props = $props();

let email = $state("");
let password = $state("");
let name = $state("");
let username = $state("");
let isSuperuser = $state(false);
let loading = $state(false);
let error = "";

async function handleSubmit() {
	if (!email || !password) {
		error = "Email and password are required";
		return;
	}

	loading = true;
	error = "";

	try {
		const token = localStorage.getItem("token");
		const headers: Record<string, string> = {
			"Content-Type": "application/json",
		};
		if (token) headers["Authorization"] = `Bearer ${token}`;

		const res = await fetch(getApiUrl("/users"), {
			method: "POST",
			headers,
			body: JSON.stringify({
				email: email.trim(),
				password: password,
				name: name.trim() || undefined,
				username: username.trim() || undefined,
				is_superuser: isSuperuser,
				is_active: true,
				is_verified: false,
			}),
		});

		if (!res.ok) {
			const data = await res.json().catch(() => ({}));
			throw new Error(data.detail || data.title || "Failed to create user");
		}

		const data = await res.json();
		const userId = data.id || data.user_id;

		email = "";
		password = "";
		name = "";
		username = "";
		isSuperuser = false;
		onClose();
		onSuccess(userId);
	} catch (e: any) {
		error = e.message || "Failed to create user";
	} finally {
		loading = false;
	}
}


$effect(() => {
	if (isOpen) {
		email = "";
		password = "";
		name = "";
		username = "";
		isSuperuser = false;
		document.body.style.overflow = "hidden";
	} else {
		document.body.style.overflow = "";
	}
});
</script>

{#if isOpen}
  <Dialog open={isOpen} title="Create New User" onClose={onClose} width="xl">
            {#if error}
          <div class="error-banner">{error}</div>
        {/if}
        
        <div class="form-group">
          <label for="user-email">Email <span class="required">*</span></label>
          <input
            type="email"
            id="user-email"
            bind:value={email}
            placeholder="user@example.com"
            class="form-input"
            autocomplete="email"
          />
        </div>
        
        <div class="form-group">
          <label for="user-password">Password <span class="required">*</span></label>
          <input
            type="password"
            id="user-password"
            bind:value={password}
            placeholder="Minimum 8 characters"
            class="form-input"
            autocomplete="new-password"
          />
        </div>
        
        <div class="form-group">
          <label for="user-name">Full Name</label>
          <input
            type="text"
            id="user-name"
            bind:value={name}
            placeholder="John Doe"
            class="form-input"
            autocomplete="name"
          />
        </div>
        
        <div class="form-group">
          <label for="user-username">Username</label>
          <input
            type="text"
            id="user-username"
            bind:value={username}
            placeholder="johndoe"
            class="form-input"
            autocomplete="username"
          />
        </div>
        
        <div class="form-group checkbox-group">
          <label class="checkbox-label">
            <input
              type="checkbox"
              bind:checked={isSuperuser}
            />
            <span class="checkbox-text">Make superuser</span>
          </label>
        </div>
        
        <p class="hint">User will need to verify their email before logging in.</p>

    {#snippet footer()}
        <button class="btn btn-secondary" onclick={onClose} disabled={loading}>
          Cancel
        </button>
        <button class="btn btn-primary" onclick={handleSubmit} disabled={loading || !email || !password}>
          {loading ? 'Creating...' : 'Create User'}
        </button>
    {/snippet}
  </Dialog>
{/if}

<style>
  
  
  
  
  
  
  .modal-body {
    padding: 24px;
  }
  
  .required {
    color: var(--status-blocked);
  }

  .checkbox-group {
    display: flex;
    align-items: center;
  }
  
  .checkbox-label {
    display: flex;
    align-items: center;
    gap: 8px;
    cursor: pointer;
    font-size: 12px;
    color: var(--text-secondary);
  }
  
  .checkbox-label input[type="checkbox"] {
    width: 18px;
    height: 18px;
    cursor: pointer;
    accent-color: var(--accent);
  }
  
  .hint {
    margin-top: 16px;
    font-size: 10px;
    color: var(--text-tertiary);
    font-style: italic;
  }
  
</style>
