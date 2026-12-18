<script lang="ts">
	import Dialog from "./Dialog.svelte";
	import DescriptionComposer from "./DescriptionComposer.svelte";
import { getApiUrl } from "$lib/api/config";

interface Props {
	isOpen: boolean;
	onClose: () => void;
	onSuccess: (teamId: string) => void;
}

let { isOpen, onClose, onSuccess }: Props = $props();

let name = $state("");
let description = $state("");
// Detached uploads staged by the description composer — no team exists yet,
// so the create call claims them onto the new team. ⚠️ the teams endpoint is
// a CamelizedBaseStruct — the wire key is attachmentIds (camelCase).
let descriptionAttachmentIds = $state<string[]>([]);
let loading = $state(false);
let error = "";

async function handleSubmit() {
	if (!name.trim()) {
		error = "Name is required";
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

		const res = await fetch(getApiUrl("/teams"), {
			method: "POST",
			headers,
			body: JSON.stringify({
				name: name.trim(),
				description: description.trim() || undefined,
				tags: [],
				...(descriptionAttachmentIds.length > 0
					? { attachmentIds: descriptionAttachmentIds }
					: {}),
			}),
		});

		if (!res.ok) {
			const data = await res.json().catch(() => ({}));
			throw new Error(data.detail || data.title || "Failed to create team");
		}

		const data = await res.json();
		const teamId = data.id || data.team_id;

		name = "";
		description = "";
		descriptionAttachmentIds = [];
		onClose();
		onSuccess(teamId);
	} catch (e: any) {
		error = e.message || "Failed to create team";
	} finally {
		loading = false;
	}
}


$effect(() => {
	if (isOpen) {
		name = "";
		description = "";
		descriptionAttachmentIds = [];
		document.body.style.overflow = "hidden";
	} else {
		document.body.style.overflow = "";
	}
});
</script>

{#if isOpen}
  <Dialog open={isOpen} title="Create New Team" onClose={onClose} width="xl">
            {#if error}
          <div class="error-banner">{error}</div>
        {/if}
        
        <div class="form-group">
          <label for="team-name">Name <span class="required">*</span></label>
          <input
            type="text"
            id="team-name"
            bind:value={name}
            placeholder="e.g., Engineering, Product, Design"
            class="form-input"
            autocomplete="off"
          />
        </div>
        
        <div class="form-group">
          <label for="team-description">Description</label>
          <DescriptionComposer
            bind:value={description}
            bind:attachmentIds={descriptionAttachmentIds}
            rows={7}
            inputId="team-description"
            toggleable
            ariaLabel="Team description"
            placeholder="Brief description of this team..."
          />
        </div>

    {#snippet footer()}
        <button class="btn btn-secondary" onclick={onClose} disabled={loading}>
          Cancel
        </button>
        <button class="btn btn-primary" onclick={handleSubmit} disabled={loading || !name.trim()}>
          {loading ? 'Creating...' : 'Create Team'}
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

</style>
