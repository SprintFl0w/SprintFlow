<!--
	Select.svelte — THE reusable themed select. Dialog-based dropdown, not native.

	Every native <select> in the app was unthemed (OS chrome) and got clipped by
	dialogs/stacking contexts. This component is the reusable version of the
	house dropdown pattern (Popover.svelte → native <dialog> + showModal()):
	the list renders in the browser's TOP LAYER, so it always paints above
	modals, transformed ancestors and backdrop carriers, with native Esc and
	click-outside closing, and every color comes from the theme tokens.

	Usage:
		<Select bind:value={status} options={statusOptions} />
		<Select value={member.role} controlled onchange={(v) => saveRole(member, v)} options={ROLES} />
		<Select searchable bind:value={userId} options={userOptions} placeholder="Unassigned" />

	- `searchable` turns it into a COMBO: a quick filter field above the list
	  (for long option lists — users, streams, topics). Arrow keys navigate the
	  FILTERED list, Enter picks, Esc closes.
	- Non-searchable selects keep native-style type-ahead: typing letters jumps
	  through options starting with them.
	- `variant="ghost"` renders the compact toolbar/sidebar chip (transparent
	  trigger, hover highlight) used by sort selects; default "input" is the
	  form-field look.
	- `controlled` (default false): when true the component never writes `value`
	  itself — it only fires `onchange`, so a rejected server update can't lie
	  in the UI. Use it for server-validated picks (roles, assignees).
	- Options are rich: { value, label, icon?, color?, hint?, disabled? } —
	  `icon` is emoji text or a Phosphor class ("ph ph-check-square").
-->
<script lang="ts" module>
	export interface SelectOption {
		value: string | number;
		label: string;
		/** Emoji text or a Phosphor icon class ("ph ph-star"). */
		icon?: string;
		/** Avatar image URL — a round photo before the label (person
		    pickers). Wins over `icon` when both are set. */
		avatar?: string;
		/** Colored dot in front of the label (status-style swatch). */
		color?: string;
		/** Secondary text after the label. */
		hint?: string;
		disabled?: boolean;
	}
</script>

<script lang="ts">
	import { browser } from "$app/environment";
	import UserAvatar from "./UserAvatar.svelte";
	import Popover from "./Popover.svelte";

	interface Props {
		/** Selected option value. Bindable — unless `controlled` is set. */
		value?: string | number | null;
		options: SelectOption[];
		/** Fires with the picked value + option (and null on no explicit clear path). */
		onchange?: (value: string | number | null, option: SelectOption | undefined) => void;
		/** Trigger text when nothing is selected. */
		placeholder?: string;
		/** Combo mode: quick search/filter field above the list. */
		searchable?: boolean;
		/** Search placeholder (combo mode). */
		searchPlaceholder?: string;
		/** Empty-state text. */
		emptyText?: string;
		/** Rendered under `emptyText` with the current query — e.g. a "Create …" action. */
		empty?: import("svelte").Snippet<[string]>;
		/** Never write `value` internally — server-validated picks only. */
		controlled?: boolean;
		disabled?: boolean;
		/** "input" = form field look; "ghost" = compact transparent chip. */
		variant?: "input" | "ghost";
		size?: "sm" | "md";
		/** Stretch the trigger to the container's full width (form fields). */
		fullWidth?: boolean;
		align?: "left" | "right";
		/** Pin the panel's width to the trigger's (default: true for input, false for ghost). */
		matchWidth?: boolean | null;
		/** Panel max-height in px before the LIST scrolls internally. */
		maxHeight?: number;
		id?: string;
		title?: string;
		ariaLabel?: string;
		class?: string;
	}

	let {
		value = $bindable(null),
		options = [],
		onchange,
		placeholder = "Select…",
		searchable = false,
		searchPlaceholder = "Type to filter…",
		emptyText = "No matches",
		empty,
		controlled = false,
		disabled = false,
		variant = "input",
		size = "md",
		fullWidth = false,
		align = "left",
		matchWidth = null,
		maxHeight = 320,
		id,
		title,
		ariaLabel,
		class: klass = "",
	}: Props = $props();

	const uid = $props.id();
	let open = $state(false);
	let trigger: HTMLButtonElement | null = $state(null);
	let listEl: HTMLDivElement | null = $state(null);
	let searchEl: HTMLInputElement | null = $state(null);
	let query = $state("");
	let activeIndex = $state(0);
	let typeBuffer = "";
	let typeAt = 0;

	const useMatchWidth = $derived(matchWidth ?? variant === "input");
	const selected = $derived(options.find((o) => o.value === value));
	const filtered = $derived.by(() => {
		if (!searchable) return options;
		const q = query.trim().toLowerCase();
		if (!q) return options;
		return options.filter(
			(o) =>
				o.label.toLowerCase().includes(q) ||
				(o.hint ?? "").toLowerCase().includes(q),
		);
	});

	/** Panel opens with the highlight on the selected row (or the first). */
	$effect(() => {
		if (!open) return;
		query = "";
		const at = options.findIndex((o) => o.value === value);
		activeIndex = at >= 0 ? at : 0;
	});

	/* Fresh keystrokes reset the combo highlight to the top of the filtered list. */
	$effect(() => {
		if (open && searchable) {
			void query;
			activeIndex = Math.max(0, filtered.findIndex((option) => !option.disabled));
		}
	});

	/* Focus lives INSIDE the panel so its keydown handler sees every key:
	   the filter input in combo mode, the list itself otherwise. One frame
	   deferred — the Popover dialog must showModal() before focus sticks. */
	$effect(() => {
		if (!browser || !open) return;
		const raf = requestAnimationFrame(() => {
			if (searchable) searchEl?.focus({ preventScroll: true });
			else listEl?.focus({ preventScroll: true });
		});
		return () => cancelAnimationFrame(raf);
	});

	/* Keep the highlighted row visible while arrowing through the list. */
	$effect(() => {
		if (!open) return;
		void activeIndex;
		listEl
			?.querySelector('[data-active="true"]')
			?.scrollIntoView({ block: "nearest" });
	});

	function close(): void {
		open = false;
		// Return focus to the trigger — but only if it still exists (a modal
		// teardown can unmount it while the panel closes).
		if (browser && trigger && document.contains(trigger)) {
			trigger.focus({ preventScroll: true });
		}
	}

	function pick(opt: SelectOption): void {
		if (opt.disabled) return;
		if (!controlled) value = opt.value;
		close();
		onchange?.(opt.value, opt);
	}

	function move(dir: 1 | -1): void {
		const n = filtered.length;
		if (!n) return;
		let i = Math.min(Math.max(activeIndex, 0), n - 1);
		for (let step = 0; step < n; step++) {
			i = (i + dir + n) % n;
			if (!filtered[i].disabled) break;
		}
		activeIndex = i;
	}

	function handlePanelKeydown(event: KeyboardEvent): void {
		if (event.key === "ArrowDown") {
			event.preventDefault();
			move(1);
		} else if (event.key === "ArrowUp") {
			event.preventDefault();
			move(-1);
		} else if (event.key === "Home") {
			event.preventDefault();
			activeIndex = filtered.findIndex((o) => !o.disabled);
		} else if (event.key === "End") {
			event.preventDefault();
			for (let i = filtered.length - 1; i >= 0; i--) {
				if (!filtered[i].disabled) {
					activeIndex = i;
					break;
				}
			}
		} else if (event.key === "Enter") {
			event.preventDefault();
			const opt = filtered[Math.min(Math.max(activeIndex, 0), filtered.length - 1)];
			if (opt) pick(opt);
		} else if (
			!searchable &&
			event.key.length === 1 &&
			!event.ctrlKey &&
			!event.metaKey &&
			!event.altKey
		) {
			// Native-select type-ahead: cycle options starting with the typed run.
			const now = Date.now();
			if (now - typeAt > 600) typeBuffer = "";
			typeAt = now;
			typeBuffer += event.key.toLowerCase();
			const from = Math.max(activeIndex, 0);
			const n = filtered.length;
			for (let step = 0; step < n; step++) {
				const i = (from + step) % n;
				if (!filtered[i].disabled && filtered[i].label.toLowerCase().startsWith(typeBuffer)) {
					activeIndex = i;
					break;
				}
			}
		}
	}

	function iconIsClass(icon: string): boolean {
		return icon.startsWith("ph");
	}
</script>

<button
	bind:this={trigger}
	{id}
	{title}
	type="button"
	class="sf-select {variant} {size} {klass}"
	class:full={fullWidth}
	{disabled}
	aria-haspopup="listbox"
	aria-expanded={open}
	aria-label={ariaLabel}
	onclick={() => {
		if (!disabled) open = !open;
	}}
	onkeydown={(e) => {
		if (!disabled && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
			e.preventDefault();
			open = true;
		}
	}}
>
	<span class="sf-label" class:placeholder={!selected}>
		{#if selected?.color}
			<span class="sf-dot" style="background:{selected.color}"></span>
		{/if}
		{#if selected?.avatar}
			<UserAvatar name={selected.label} avatarUrl={selected.avatar} size={18} colorKey={String(selected.value)} />
		{:else if selected?.icon}
			{#if iconIsClass(selected.icon)}
				<span class="{selected.icon} sf-ic"></span>
			{:else}
				<span class="sf-ic">{selected.icon}</span>
			{/if}
		{/if}
		<span class="sf-text">{selected?.label ?? placeholder}</span>
	</span>
	<span class="ph ph-caret-down sf-caret" aria-hidden="true"></span>
</button>

{#if open}
	<Popover
		bind:open
		{trigger}
		{align}
		matchWidth={useMatchWidth}
		maxHeight={0}
		onclose={close}
	>
		<div
			class="sf-panel"
			style={maxHeight ? `--sf-panel-max: ${maxHeight}px` : ""}
		>
			{#if searchable}
				<input
					bind:this={searchEl}
					bind:value={query}
					class="sf-search"
					type="text"
					placeholder={searchPlaceholder}
					autocomplete="off"
					spellcheck="false"
					aria-label={searchPlaceholder}
					onkeydown={(event) => {
						if (["ArrowDown", "ArrowUp", "Enter"].includes(event.key)) handlePanelKeydown(event);
					}}
				/>
			{/if}
			<div
				bind:this={listEl}
				class="sf-list"
				role="listbox"
				tabindex="-1"
				aria-label={ariaLabel ?? placeholder}
				aria-activedescendant={`${uid}-opt-${activeIndex}`}
				onkeydown={handlePanelKeydown}
			>
				{#each filtered as opt, i (opt.value)}
					<button
						type="button"
						tabindex="-1"
						role="option"
						id={`${uid}-opt-${i}`}
						class="sf-option"
						class:selected={opt.value === value}
						class:disabled={opt.disabled}
						aria-selected={opt.value === value}
						data-active={i === activeIndex}
						disabled={opt.disabled}
						onclick={() => pick(opt)}
						onpointerenter={() => {
							if (!opt.disabled) activeIndex = i;
						}}
					>
						{#if opt.color}
							<span class="sf-dot" style="background:{opt.color}"></span>
						{/if}
						{#if opt.avatar}
							<UserAvatar name={opt.label} avatarUrl={opt.avatar} size={18} colorKey={String(opt.value)} />
						{:else if opt.icon}
							{#if iconIsClass(opt.icon)}
								<span class="{opt.icon} sf-ic"></span>
							{:else}
								<span class="sf-ic">{opt.icon}</span>
							{/if}
						{/if}
						<span class="sf-text">{opt.label}</span>
						{#if opt.hint}
							<span class="sf-hint">{opt.hint}</span>
						{/if}
						{#if opt.value === value}
							<span class="ph ph-check sf-check" aria-hidden="true"></span>
						{/if}
					</button>
				{:else}
					<div class="sf-empty">
						<span>{emptyText}</span>
						{@render empty?.(query.trim())}
					</div>
				{/each}
			</div>
		</div>
	</Popover>
{/if}

<style>
	/* ── Trigger ──────────────────────────────────────────────────── */
	.sf-select {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-family: inherit;
		font-size: 12px;
		line-height: 1;
		cursor: pointer;
		transition:
			border-color 0.15s,
			background 0.15s,
			color 0.15s;
		text-align: left;
	}

	.sf-select.md {
		height: 30px;
		padding: 0 8px;
	}

	.sf-select.sm {
		height: 24px;
		padding: 0 6px;
		font-size: 11px;
	}

	.sf-select.full {
		width: 100%;
	}

	.sf-select:hover:not(:disabled) {
		border-color: var(--border-focus, var(--accent));
	}

	.sf-select:focus-visible {
		outline: none;
		border-color: var(--border-focus, var(--accent));
	}

	.sf-select:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	/* Compact transparent chip (sidebar/toolbar sort selects). */
	.sf-select.ghost {
		background: transparent;
		border-color: transparent;
		height: auto;
		padding: 2px 4px;
		color: var(--text-secondary);
		gap: 2px;
	}

	.sf-select.ghost:hover:not(:disabled),
	.sf-select.ghost:focus-visible {
		background: var(--bg-highlight);
		border-color: transparent;
		color: var(--text-primary);
	}

	.sf-label {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		flex: 1;
		min-width: 0;
	}

	.sf-text {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.sf-label.placeholder .sf-text {
		color: var(--text-tertiary);
	}

	.sf-caret {
		flex-shrink: 0;
		font-size: 12px;
		color: var(--text-tertiary);
		transition: color 0.15s;
	}

	.sf-select:hover:not(:disabled) .sf-caret,
	.sf-select:focus-visible .sf-caret {
		color: var(--accent);
	}

	.sf-ic {
		flex-shrink: 0;
		font-style: normal;
	}

	.sf-dot {
		width: 8px;
		height: 8px;
		border-radius: 50%;
		flex-shrink: 0;
	}

	/* ── Panel (hosted by the Popover dialog — top layer) ─────────── */
	.sf-panel {
		display: flex;
		flex-direction: column;
		min-width: 150px;
		max-height: var(--sf-panel-max, 320px);
	}

	.sf-search {
		margin: 6px 6px 2px;
		padding: 5px 8px;
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 4px;
		color: var(--text-primary);
		font-family: inherit;
		font-size: 11.5px;
		outline: none;
		flex-shrink: 0;
	}

	.sf-search:focus {
		border-color: var(--border-focus, var(--accent));
	}

	.sf-search::placeholder {
		color: var(--text-tertiary);
	}

	.sf-list {
		display: flex;
		flex-direction: column;
		padding: 4px;
		overflow-y: auto;
		overscroll-behavior: contain;
		min-height: 0;
		outline: none;
	}

	.sf-option {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 6px 8px;
		border-radius: 4px;
		border: none;
		background: none;
		color: var(--text-secondary);
		font-family: inherit;
		font-size: 11.5px;
		line-height: 1.35;
		text-align: left;
		cursor: pointer;
		flex-shrink: 0;
	}

	.sf-option .sf-text {
		flex: 0 1 auto;
		white-space: nowrap;
	}

	.sf-option:hover,
	.sf-option[data-active="true"] {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.sf-option.selected {
		color: var(--text-primary);
		font-weight: 600;
	}

	.sf-option.disabled {
		opacity: 0.45;
		cursor: not-allowed;
	}

	.sf-hint {
		margin-left: auto;
		color: var(--text-tertiary);
		font-size: 10.5px;
	}

	@media (max-width: 767px) {
		.sf-select.input { height: auto; min-width: 0; max-width: 100%; padding-block: 6px; }
		.sf-select.input.md { min-height: 30px; }
		.sf-select.input.sm { min-height: 24px; }
		.sf-select.input .sf-text { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.sf-option .sf-text {
			flex: 1 1 0;
			min-width: 0;
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		.sf-hint { max-width: 40%; overflow-wrap: anywhere; }
	}

	.sf-check {
		margin-left: auto;
		color: var(--accent);
		flex-shrink: 0;
	}

	.sf-hint ~ .sf-check {
		margin-left: 6px;
	}

	.sf-empty {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 8px;
		padding: 12px 10px;
		color: var(--text-tertiary);
		font-size: 11px;
		text-align: center;
	}
</style>
