<!--
	TaskCardMenus.svelte — TaskCard's front cluster: the progress /
	status / priority triggers with their shared OptionMenu panels.

	Row order is a PRODUCT DECISION (2026-09-29): PROGRESS -> STATUS ->
	PRIORITY — progress first (click cycles, right-click opens the
	picker), status kept as its own menu, priority ball last. Do NOT
	reorder.

	The triggers are local here; the open-menu state (and `saving`) lives
	in the shared TaskCardState instance so the card's keyboard verbs and
	post-save cleanup can drive the same menus.
-->
<script lang="ts">
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import OptionMenu from "$lib/components/OptionMenu.svelte";
	import { normalizePriority, normalizeStatus, PRIORITY_META, PROGRESS_META } from "$lib/utils/emoji-utils";
	import type { Topic } from "$lib/types";
	import type { TaskCardState } from "./taskcard-state.svelte";
	import {
		buildPriorityItems,
		buildProgressItems,
		buildStatusItems,
		nextProgressValue,
		resolveStatusInfo,
		resolveStatusOptions,
	} from "./taskcard-helpers";

	interface Props {
		topic: Topic;
		ui: TaskCardState;
		/** Optimistic patch flow — saveField({ progress | priority: v }). */
		onPick: (patch: Partial<Topic>) => void;
		/** Status changes run saveStatus (completed ⇒ progress complete). */
		onStatusPick: (status: string) => void;
	}

	let { topic, ui, onPick, onStatusPick }: Props = $props();

	// Custom per-stream workflow: options + labels come from the stream's
	// vocabulary when it defines one; global STATUS_META otherwise
	// (TaskCard runs the streamStatuses.ensure() effect).
	const customStatuses = $derived(streamStatuses.get(topic.stream_id));
	const statusInfo = $derived.by(() => resolveStatusInfo(customStatuses, topic.status));
	const statusMenuItems = $derived(
		buildStatusItems(resolveStatusOptions(customStatuses), topic.status),
	);
	const progressInfo = $derived(
		PROGRESS_META[topic.progress || "empty"] ?? PROGRESS_META.empty,
	);
	const priorityInfo = $derived(
		PRIORITY_META[topic.priority || "normal"] ?? PRIORITY_META.normal,
	);
	// Mobile (≤767px): the 🔵 default priority dot is low-priority chrome —
	// it hides from the phone row and reappears the moment the priority is
	// raised/lowered (urgent/high/low/trivial still show).
	const priorityIsDefault = $derived(normalizePriority(topic.priority) === "normal");
	const progressItems = $derived(
		// checked-in locks progress: the picker rows disable too, so the
		// menu can't write around the disabled button (belt and braces).
		buildProgressItems(topic.progress).map((it) =>
			progressLocked ? { ...it, disabled: true } : it,
		),
	);
	const priorityItems = $derived(buildPriorityItems(topic.priority));

	// Business rule (2026-10 user mandate): a CHECKED-IN task's progress is
	// locked — the progress button can't cycle or open the picker.
	const progressLocked = $derived(normalizeStatus(topic.status) === "checked-in");

	let progressTrigger = $state<HTMLButtonElement | null>(null);
	let statusTrigger = $state<HTMLButtonElement | null>(null);
	let priorityTrigger = $state<HTMLButtonElement | null>(null);
</script>

<!-- Front cluster: state emojis, tight spacing.
     Row order: PROGRESS -> STATUS -> PRIORITY (product decision
     2026-09-29) — progress first, status kept as its own menu. -->
<div class="front-cluster">
	<!-- Progress (single click = CYCLE to next; right-click = picker).
	     CHECKED-IN locks progress — the button disables (user mandate). -->
	<div class="menu-anchor" onclick={(e) => e.stopPropagation()}>
		<button
			bind:this={progressTrigger}
			class="status-emoji"
			class:locked={progressLocked}
			onclick={() => onPick({ progress: nextProgressValue(topic.progress) })}
			oncontextmenu={(e) => {
				e.preventDefault();
				if (progressLocked) return;
				ui.toggleMenu("progress");
			}}
			title={progressLocked
				? `Progress: ${progressInfo.label} — locked while the task is checked in`
				: `Progress: ${progressInfo.label} — click to advance, right-click for options`}
			disabled={ui.saving || progressLocked}
		>
			{progressInfo.emoji}
		</button>
		<OptionMenu
			open={ui.openMenu === "progress"}
			trigger={progressTrigger}
			onclose={ui.closeMenus}
			items={progressItems}
			onpick={(v) => onPick({ progress: v })}
		/>
	</div>

	<!-- Status (click for the status menu) -->
	<div class="menu-anchor" onclick={(e) => e.stopPropagation()}>
		<button
			bind:this={statusTrigger}
			class="status-emoji"
			class:status-in-progress={topic.status === "in_progress"}
			class:status-completed={topic.status === "completed"}
			class:status-blocked={topic.status === "blocked"}
			onclick={() => ui.toggleMenu("status")}
			title="Status: {statusInfo.label} — click to change"
			disabled={ui.saving}
		>
			{statusInfo.emoji}
		</button>
		<OptionMenu
			open={ui.openMenu === "status"}
			trigger={statusTrigger}
			onclose={ui.closeMenus}
			items={statusMenuItems}
			onpick={(v) => onStatusPick(v)}
		/>
	</div>

	<!-- Priority -->
	<div class="menu-anchor front-meta" class:priority-default={priorityIsDefault} onclick={(e) => e.stopPropagation()}>
		<button
			bind:this={priorityTrigger}
			class="meta-chip front-chip"
			onclick={() => ui.toggleMenu("priority")}
			title="Priority: {priorityInfo.label}"
		>
			{priorityInfo.emoji}
		</button>
		<OptionMenu
			open={ui.openMenu === "priority"}
			trigger={priorityTrigger}
			onclose={ui.closeMenus}
			items={priorityItems}
			onpick={(v) => onPick({ priority: v })}
		/>
	</div>
</div>

<style>
	/* Dropdown menus are the shared OptionMenu panel (app.css .sf-menu*);
	   only the trigger anchors stay local. */
	.menu-anchor {
		position: relative;
		display: inline-flex;
	}

	/* Front cluster: progress / status / priority emojis, sidebar-style */
	.front-cluster {
		display: flex;
		align-items: center;
		gap: 2px;
		flex-shrink: 0;
	}

	/* Base chip look for the priority ball (mirror of TaskCard's
	   .meta-chip — scoped CSS does not cross component boundaries). */
	.meta-chip {
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 5px;
		padding: 2px 6px;
		font-size: 11px;
		cursor: pointer;
		color: var(--text-secondary);
		line-height: 1.3;
		transition: border-color 0.15s;
		white-space: nowrap;
	}

	.front-meta .meta-chip.front-chip {
		background: transparent;
		border: none;
		padding: 2px 1px;
		font-size: 12.5px;
		line-height: 1;
	}

	.front-meta .meta-chip.front-chip:hover {
		background: var(--bg-highlight);
		border-radius: 4px;
	}

	/* Status emoji trigger (--status-color is set on the card root and
	   inherits through the component boundary). */
	.status-emoji {
		background: transparent;
		border: 1px solid transparent;
		border-radius: 4px;
		font-size: 12.5px;
		line-height: 1;
		padding: 2px 1px;
		flex-shrink: 0;
		cursor: pointer;
		transition: background 0.15s, border-color 0.15s;
	}
	.status-emoji:hover {
		background: color-mix(in srgb, var(--status-color) 14%, transparent);
		border-color: color-mix(in srgb, var(--status-color) 40%, transparent);
	}
	.status-emoji:disabled {
		opacity: 0.55;
		cursor: default;
	}
	/* checked-in progress lock — explicit "no" cursor */
	.status-emoji.locked:disabled {
		cursor: not-allowed;
	}

	@media (max-width: 767px) {
		/* Phone row: the two real controls — progress cycle + status menu —
		   keep touch HEIGHT but hug their glyphs horizontally (2026-10
		   user ask: "too much gap between status" — 34px-wide boxes
		   centered 14px glyphs left ~10px dead space per trigger).
		   Long-press still opens the progress picker via contextmenu.
		   The priority trigger is hidden ENTIRELY on phones: priority
		   reads as ROW COLOR there (TaskCard's .priority-urgent/
		   .priority-high accent bars) — raised included. */
		.front-cluster { gap: 0; }
		.status-emoji {
			display: inline-flex;
			align-items: center;
			justify-content: center;
			min-width: 26px;
			min-height: 34px;
			font-size: 14px;
		}
		.front-meta { display: none; }
	}
</style>
