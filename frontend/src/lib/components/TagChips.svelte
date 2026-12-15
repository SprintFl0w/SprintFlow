<!--
	TagChips (2026-10) — task tag pills + an inline editor.

	One component for every tag surface:
	- TaskCard (compact): pills after the title; clicking a pill asks the
	  board to filter by that tag (onFilter); the 🏷 affordance opens the
	  editor when `editable`.
	- TaskFullView (roomy): the same editor with completion of existing
	  tags (GET /api/tags search — lazily fetched once per popover).

	Tags ride `Topic.tags` (list of NAMES). Edits emit the full new list;
	the owner persists it (PATCH /api/topics/{id} {tags}).
-->
<script lang="ts">
	import { tick } from "svelte";
	import { getApiUrl } from "$lib/api/config";
	import Popover from "$lib/components/Popover.svelte";

	interface Props {
		tags: string[];
		/** Click on a pill → filter by this tag (TaskCard wiring). */
		onFilter?: (tag: string) => void;
		/** Editable surface: pills get ✕ and an add affordance appears. */
		editable?: boolean;
		/** Persist the new tag-name list. */
		onChanged?: (tags: string[]) => void;
		/** Visual size (card rows use sm). */
		size?: "sm" | "md";
		/** aria/hover label for the add affordance. */
		addTitle?: string;
	}

	let { tags, onFilter, editable = false, onChanged, size = "sm", addTitle = "Edit tags" }: Props =
		$props();

	let editing = $state(false);
	let draft = $state("");
	let triggerEl: HTMLButtonElement | null = $state(null);
	let inputEl: HTMLInputElement | null = $state(null);
	/** Existing workspace tags for completion (lazy, cached per mount). */
	let knownTags: string[] = $state([]);
	let knownLoaded = $state(false);
	let activeIndex = $state(-1);

	const visible = $derived(tags ?? []);
	const completions = $derived.by(() => {
		const q = draft.trim().toLowerCase();
		const slug = (v: string) => v.toLowerCase().replace(/[\s_-]+/g, "-");
		const draftSlug = slug(draft);
		const matched = knownTags
			.filter((t) => !visible.some((v) => slug(v) === slug(t)))
			.filter((t) => !q || t.toLowerCase().includes(q))
			.filter((t) => slug(t) !== draftSlug)
			.slice(0, 6);
		// "lesson" is the classroom bucket tag — always offered first so
		// making a task a lesson is ONE click (2026-12 user ask).
		if (!matched.includes("lesson") && !visible.some((v) => slug(v) === "lesson")) {
			return ["lesson", ...matched];
		}
		return matched;
	});

	async function openEditor() {
		editing = true;
		draft = "";
		activeIndex = -1;
		await tick();
		requestAnimationFrame(() => inputEl?.focus());
		void loadKnown();
	}

	function closeEditor() {
		editing = false;
		draft = "";
		activeIndex = -1;
	}

	async function loadKnown() {
		if (knownLoaded) return;
		try {
			const token = localStorage.getItem("token");
			const res = await fetch(getApiUrl("/tags?pageSize=100&orderBy=name&sortOrder=asc"), {
				headers: token ? { Authorization: `Bearer ${token}` } : {},
			});
			if (!res.ok) return;
			const data = await res.json();
			knownTags = (data.items ?? []).map((t: { name: string }) => t.name);
			knownLoaded = true;
		} catch {
			/* completion is best-effort — typing new names always works */
		}
	}

	function commit(names: string[]) {
		const slug = (v: string) => v.trim().toLowerCase().replace(/[\s_-]+/g, "-").replace(/^#/, "");
		const next = [...(visible ?? [])];
		for (const raw of names) {
			const name = raw.trim().replace(/^#/, "");
			if (!name) continue;
			if (next.some((v) => slug(v) === slug(name))) continue;
			next.push(name);
		}
		if (next.length !== visible.length) onChanged?.(next);
	}

	function addDraft() {
		const parts = draft
			.split(",")
			.map((p) => p.trim())
			.filter(Boolean);
		if (parts.length === 0) return;
		commit(parts);
		draft = "";
		activeIndex = -1;
		inputEl?.focus();
	}

	function removeTag(name: string) {
		onChanged?.(visible.filter((t) => t !== name));
	}

	function onInputKeydown(e: KeyboardEvent) {
		if (e.key === "Enter" || e.key === ",") {
			e.preventDefault();
			if (activeIndex >= 0 && completions[activeIndex]) {
				commit([completions[activeIndex]]);
				draft = "";
				activeIndex = -1;
			} else {
				addDraft();
			}
		} else if (e.key === "Escape") {
			e.preventDefault();
			closeEditor();
		} else if (e.key === "ArrowDown") {
			e.preventDefault();
			activeIndex = Math.min(activeIndex + 1, completions.length - 1);
		} else if (e.key === "ArrowUp") {
			e.preventDefault();
			activeIndex = Math.max(activeIndex - 1, -1);
		} else if (e.key === "Backspace" && !draft && visible.length > 0) {
			// bash-style: backspace on an empty input removes the last tag
			removeTag(visible[visible.length - 1]);
		}
	}
</script>

<div class="tag-chips {size}" role="group" aria-label="Tags">
	{#each visible as tag (tag)}
		<span class="tag-pill">
			<button
				type="button"
				class="tag-name"
				title={onFilter ? `Filter the board by #${tag}` : `#${tag}`}
				onclick={(e) => {
					e.stopPropagation();
					if (editing) return;
					onFilter?.(tag);
				}}
			>
				#{tag}
			</button>
		</span>
	{/each}

	{#if editable}
		<span class="tag-edit-anchor">
			<button
				type="button"
				bind:this={triggerEl}
				class="tag-add"
				class:active={editing}
				title={addTitle}
				aria-label={addTitle}
				onclick={(e) => {
					e.stopPropagation();
					editing ? closeEditor() : openEditor();
				}}
			>🏷</button>
			{#if editing}
				<Popover bind:open={editing} trigger={triggerEl} onclose={closeEditor} width={240} modal={false}>
				<div class="tag-popover" role="form" aria-label="Edit tags">
					{#if visible.length > 0}
						<div class="tag-edit-list">
							{#each visible as tag (tag)}
								<button type="button" class="tag-edit-remove" aria-label="Remove tag {tag}" onclick={() => removeTag(tag)}>#{tag} ✕</button>
							{/each}
						</div>
					{/if}
					<input
						bind:this={inputEl}
						bind:value={draft}
						placeholder="Add tags — comma separated"
						onkeydown={onInputKeydown}
						onclick={(e) => e.stopPropagation()}
					/>
					{#if completions.length > 0}
						<div class="tag-completions">
							{#each completions as suggestion, i (suggestion)}
								<button
									type="button"
									class:sel={i === activeIndex}
									onclick={(e) => {
										e.stopPropagation();
										commit([suggestion]);
										draft = "";
										inputEl?.focus();
									}}
								>#{suggestion}</button>
							{/each}
						</div>
					{/if}
					<p class="tag-hint">⏎ add · comma for several · backspace removes the last</p>
				</div>
				</Popover>
			{/if}
		</span>
	{/if}
</div>

<style>
	.tag-chips {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		min-width: 0;
		flex-wrap: nowrap;
		overflow: hidden;
		max-width: 100%;
	}
	.tag-chips.sm {
		gap: 3px;
	}
	.tag-pill {
		display: inline-flex;
		align-items: center;
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		flex-shrink: 0;
		overflow: hidden;
	}
	.tag-chips.sm .tag-pill {
		height: 16px;
	}
	.tag-chips.md .tag-pill {
		height: 22px;
	}
	.tag-name {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 9px;
		font-weight: var(--font-semibold, 600);
		padding: 0 6px;
		line-height: 1;
		cursor: pointer;
		white-space: nowrap;
		transition: color 0.15s;
	}
	.tag-chips.md .tag-name {
		font-size: 11px;
		padding: 0 8px;
	}
	.tag-name:hover {
		color: var(--accent);
	}
	.tag-edit-anchor {
		position: relative;
		display: inline-flex;
		flex-shrink: 0;
	}
	.tag-add {
		background: transparent;
		border: none;
		font-size: 10px;
		line-height: 1;
		padding: 1px 3px;
		cursor: pointer;
		opacity: 0;
		transition: opacity 0.15s;
		color: var(--text-tertiary);
	}
	.tag-add:hover,
	.tag-add.active {
		opacity: 1;
		color: var(--accent);
	}
	/* Visibility is owned by the PARENT through the inherited --tag-reveal
	   custom property (scoped styles can't reach child internals — Svelte
	   scopes per component): TaskCard sets --tag-reveal: 0 on clean rows and
	   1 on card hover; TaskFullView leaves the default (always visible). */
	.tag-add {
		opacity: var(--tag-reveal, 1);
	}
	.tag-popover {
		background: var(--popover-tint, var(--bg-surface));
		padding: 8px;
		width: 100%;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.tag-popover input {
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 11px;
		padding: 5px 8px;
		outline: none;
		width: 100%;
	}
	.tag-popover input:focus {
		border-color: var(--accent);
	}
	.tag-completions {
		display: flex;
		flex-wrap: wrap;
		gap: 4px;
	}
	.tag-edit-list { display: flex; flex-wrap: wrap; gap: 4px; }
	.tag-edit-remove {
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		color: var(--text-secondary);
		font-size: 10px;
		padding: 4px 8px;
		max-width: 100%;
		overflow-wrap: anywhere;
		cursor: pointer;
	}
	.tag-completions button {
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		color: var(--text-secondary);
		font-size: 10px;
		padding: 2px 8px;
		cursor: pointer;
	}
	.tag-completions button.sel,
	.tag-completions button:hover {
		border-color: var(--accent);
		color: var(--accent);
	}
	.tag-hint {
		margin: 0;
		font-size: 9px;
		color: var(--text-tertiary);
	}
	@media (max-width: 767px) {
		.tag-chips { overflow-x: auto; overscroll-behavior-x: contain; }
		.tag-pill { max-width: 100%; }
		.tag-chips:has(.tag-add) .tag-pill { max-width: calc(100% - 36px); }
		.tag-chips.sm .tag-pill, .tag-chips.md .tag-pill { height: auto; min-height: 22px; }
		.tag-name { min-width: 0; white-space: normal; overflow-wrap: anywhere; text-align: left; }
		.tag-edit-anchor { position: sticky; right: 0; background: var(--bg-surface); }
		.tag-chips .tag-add { opacity: 1; min-width: 32px; min-height: 32px; }
		.tag-completions button { overflow-wrap: anywhere; max-width: 100%; }
	}
</style>
