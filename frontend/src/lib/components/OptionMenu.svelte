<!--
	OptionMenu.svelte — the shared option-list MENU panel (Select minus the
	trigger). Hosted by Popover (native <dialog>, top layer) exactly like
	Select's list, with the same keyboard navigation lifted from
	Select.svelte (↑/↓/Home/End/Enter, type-ahead, active row +
	aria-activedescendant + scrollIntoView).

	Why it exists: TopicHeader and TaskCard each carried 5 copy-pasted
	`<div class="menu">` menus (verbatim-duplicated CSS that had already
	drifted), and the board's bulk sprint menu reused the class names with
	NO styles anywhere — rendering unstyled. Triggers stay per-site (emoji
	chips, click-to-cycle, right-click, hotkey-open); this component only
	OWNS the panel.

	Usage:
		<button bind:this={statusTrigger} onclick={…}>{emoji}</button>
		<OptionMenu
			open={openMenu === "status"}
			trigger={statusTrigger}
			items={statusOptions}   // {value,label,color,selected}
			onclose={closeMenus}
			onpick={(v) => saveTopicField("status", v)}
		/>

		// rich rows (e.g. assignee avatars) — override the row renderer:
		<OptionMenu …>
			{#snippet item(opt, active)}
				<button class="sf-menu-item" …>…custom row…</button>
			{/snippet}
		</OptionMenu>
-->
<script lang="ts" module>
	export interface OptionMenuItem {
		value: string;
		label: string;
		/** Emoji or Phosphor class ("ph ph-…") shown before the label. */
		emoji?: string;
		/** Colored dot in front of the label (status swatch). */
		color?: string;
		/** Marks the current value (✓ at the row end). */
		selected?: boolean;
		disabled?: boolean;
	}
</script>

<script lang="ts">
	import { browser } from "$app/environment";
	import Popover from "./Popover.svelte";

	interface Props {
		open?: boolean;
		/** Element the menu anchors to (the site's existing trigger). */
		trigger?: HTMLElement | null;
		onclose?: () => void;
		items: OptionMenuItem[];
		onpick?: (value: string, item: OptionMenuItem) => void;
		align?: "left" | "right";
		/** Panel max-height in px before the list scrolls (default 260). */
		maxHeight?: number;
		/** Fixed panel width in px; default content-driven (min 150). */
		width?: number | null;
		/** Row renderer override (assignee avatars, …). */
		item?: import("svelte").Snippet<[OptionMenuItem, boolean]>;
		/** Empty-state content when `items` is empty (e.g. "No active sprint"). */
		empty?: import("svelte").Snippet;
	}

	let {
		open = $bindable(false),
		trigger = null,
		onclose,
		items = [],
		onpick,
		align = "left",
		maxHeight = 260,
		width = null,
		item,
		empty,
	}: Props = $props();

	let listEl: HTMLDivElement | null = $state(null);
	let activeIndex = $state(0);
	let typeBuffer = "";
	let typeAt = 0;

	/** Open with the highlight on the selected row (or the first). */
	$effect(() => {
		if (!open) return;
		const at = items.findIndex((o) => o.selected && !o.disabled);
		activeIndex = at >= 0 ? at : 0;
	});

	/* Focus the list so its keydown handler sees every key — one frame
	   deferred, the Popover dialog must showModal() first. */
	$effect(() => {
		if (!browser || !open) return;
		const raf = requestAnimationFrame(() => {
			listEl?.focus({ preventScroll: true });
		});
		return () => cancelAnimationFrame(raf);
	});

	/* Keep the highlighted row visible while arrowing. */
	$effect(() => {
		if (!open) return;
		void activeIndex;
		listEl
			?.querySelector('[data-active="true"]')
			?.scrollIntoView({ block: "nearest" });
	});

	function pick(opt: OptionMenuItem): void {
		if (opt.disabled) return;
		open = false;
		onpick?.(opt.value, opt);
	}

	function move(dir: 1 | -1): void {
		const n = items.length;
		if (!n) return;
		let i = Math.min(Math.max(activeIndex, 0), n - 1);
		for (let step = 0; step < n; step++) {
			i = (i + dir + n) % n;
			if (!items[i].disabled) break;
		}
		activeIndex = i;
	}

	function handleKeydown(event: KeyboardEvent): void {
		if (event.key === "ArrowDown") {
			event.preventDefault();
			move(1);
		} else if (event.key === "ArrowUp") {
			event.preventDefault();
			move(-1);
		} else if (event.key === "Home") {
			event.preventDefault();
			activeIndex = items.findIndex((o) => !o.disabled);
		} else if (event.key === "End") {
			event.preventDefault();
			for (let i = items.length - 1; i >= 0; i--) {
				if (!items[i].disabled) {
					activeIndex = i;
					break;
				}
			}
		} else if (event.key === "Enter") {
			event.preventDefault();
			const opt = items[Math.min(Math.max(activeIndex, 0), items.length - 1)];
			if (opt) pick(opt);
		} else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
			// type-ahead: cycle options starting with the typed run
			const now = Date.now();
			if (now - typeAt > 600) typeBuffer = "";
			typeAt = now;
			typeBuffer += event.key.toLowerCase();
			const from = Math.max(activeIndex, 0);
			const n = items.length;
			for (let step = 0; step < n; step++) {
				const i = (from + step) % n;
				if (!items[i].disabled && items[i].label.toLowerCase().startsWith(typeBuffer)) {
					activeIndex = i;
					break;
				}
			}
		}
	}
</script>

{#if open}
	<Popover bind:open {trigger} {align} {width} maxHeight={0} onclose={onclose}>
		<div class="sf-menu" role="menu" style="max-height:{maxHeight}px">
			<div
				bind:this={listEl}
				class="sf-menu-list"
				role="listbox"
				tabindex="-1"
				aria-activedescendant="sf-menu-opt-{activeIndex}"
				onkeydown={handleKeydown}
			>
				{#each items as opt, i (opt.value)}
					{#if item}
						<span
							class="sf-menu-row"
							id="sf-menu-opt-{i}"
							role="option"
							aria-selected={opt.selected}
							data-active={i === activeIndex}
							onpointerenter={() => {
								if (!opt.disabled) activeIndex = i;
							}}
						>
							{@render item(opt, i === activeIndex)}
						</span>
					{:else}
						<button
							type="button"
							id="sf-menu-opt-{i}"
							class="sf-menu-item"
							class:selected={opt.selected}
							role="option"
							aria-selected={opt.selected}
							data-active={i === activeIndex}
							disabled={opt.disabled}
							onclick={() => pick(opt)}
							onpointerenter={() => {
								if (!opt.disabled) activeIndex = i;
							}}
						>
							{#if opt.color}
								<span class="sf-menu-dot" style="background:{opt.color}"></span>
							{/if}
							{#if opt.emoji}
								{#if opt.emoji.startsWith("ph")}
									<span class="{opt.emoji}"></span>
								{:else}
									<span>{opt.emoji}</span>
								{/if}
							{/if}
							{opt.label}
							{#if opt.selected}
								<span class="check">✓</span>
							{/if}
						</button>
					{/if}
				{:else}
					<div class="sf-menu-empty">
						{@render empty?.()}
					</div>
				{/each}
			</div>
		</div>
	</Popover>
{/if}

<style>
	/* Row/menu styling lives GLOBALLY in app.css (.sf-menu*) so custom
	   `item` snippet rows in consumer components get the same look. */
</style>
