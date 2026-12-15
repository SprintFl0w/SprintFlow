<!--
	TopicHeaderTaskState.svelte — the TASK STATE group of the bar cluster:
	blocker chip (Tier 1 relations) · sprint pick (quick-toggle on left
	click, full picker on right click) · due date (chip → inline editor).

	Rendered wherever the bar cluster snippet renders (bar + expanded
	accordion). Menu/edit state and the field-write action come from
	TopicHeader (shared TopicHeaderMenuState/TopicHeaderEditState
	instances + saveField); `openDueEditor()` on TopicHeader flips
	`edit.editingDue`, which shows the inline date input here.
-->
<script lang="ts">
	import { topicsApi, type TopicRelationEntry } from "$lib/services/api";
	import OptionMenu, { type OptionMenuItem } from "$lib/components/OptionMenu.svelte";
	import type { SprintStats, Topic } from "$lib/types";
	import type { TopicHeaderMenuState, TopicHeaderEditState } from "./topic-header-state.svelte";
	import { dueColor } from "./topic-header-helpers";
	import { isoChipTitle } from "$lib/utils/date-chip";

	interface Props {
		topic: Topic;
		menu: TopicHeaderMenuState;
		edit: TopicHeaderEditState;
		blockers: TopicRelationEntry[];
		/** The stream's active sprint (fetched once in TopicHeader). */
		streamSprint: SprintStats | null;
		/** The header's PATCH-a-field action (shared with the bar cluster). */
		saveField: (field: string, value: any) => Promise<void>;
	}

	let {
		topic,
		menu,
		edit,
		blockers,
		streamSprint,
		saveField,
	}: Props = $props();

	const inAnySprint = $derived(!!topic.sprint_id);

	async function assignSprint(sprintId: string | null) {
		try {
			const ok = await topicsApi.assignTopicToSprint(topic.id, sprintId);
			if (ok) {
				(topic as any).sprint_id = sprintId;
				menu.openMenu = null;
			}
		} catch (e) {
			console.error("Failed to update sprint:", e);
		}
	}

	/** Left-click on the sprint chip: toggle membership in the stream's
	    CURRENT (active) sprint — join when out, leave when in. Right-click
	    opens the full picker. */
	function quickToggleSprint() {
		if (edit.isSaving) return;
		if (!streamSprint) {
			menu.openMenu = menu.openMenu === "sprint" ? null : "sprint";
			return;
		}
		const inCurrent = topic.sprint_id === streamSprint.sprint_id;
		void assignSprint(inCurrent ? null : streamSprint.sprint_id);
	}

	const sprintChipTitle = $derived(
		streamSprint && topic.sprint_id === streamSprint.sprint_id
			? `In ${streamSprint.name} — click to leave sprint, right-click for options`
			: streamSprint
				? `Add to current sprint: ${streamSprint.name}`
				: "Add to sprint",
	);

	const sprintMenuItems = $derived.by(() => {
		const items: OptionMenuItem[] = [];
		if (streamSprint) {
			items.push({
				value: streamSprint.sprint_id,
				label: streamSprint.name,
				emoji: "ph ph-person-simple-run",
				selected: topic.sprint_id === streamSprint.sprint_id,
			});
		}
		if (inAnySprint) {
			items.push({ value: "__none__", label: "— Remove from sprint" });
		}
		return items;
	});

	async function saveDueDate(event: Event) {
		const value = (event.currentTarget as HTMLInputElement).value;
		edit.editingDue = false;
		await saveField("due_date", value || null);
	}

	/** Focus the inline date input the moment it mounts so the picker is
	 *  one click away (it used to appear unfocused, reading as "broken"). */
	function autofocus(node: HTMLInputElement) {
		node.focus();
	}

	function closeMenus() {
		menu.openMenu = null;
	}
</script>

<div class="hdr-group">
      {#if blockers.length > 0}
        <span
          class="meta-chip blocker icon-chip"
          title="Blocked by: {blockers.map((b) => b.topic.subject).join(", ")}"
          data-testid="blocker-badge"
        ><span class="ph ph-prohibit"></span>{blockers.length}</span>
      {/if}

      <!-- Sprint pick (container first, then its deadline) -->
      <div class="menu-anchor" role="presentation" onclick={(e) => e.stopPropagation()}>
        <button
          bind:this={menu.sprintTrigger}
          class="meta-chip sprint icon-chip"
          class:in-sprint={inAnySprint}
          class:unset={!inAnySprint}
          onclick={quickToggleSprint}
          oncontextmenu={(e) => {
            e.preventDefault();
            menu.openMenu = menu.openMenu === "sprint" ? null : "sprint";
          }}
          title={sprintChipTitle}
        ><span class="ph ph-person-simple-run"></span></button>
        <OptionMenu
          open={menu.openMenu === "sprint"}
          trigger={menu.sprintTrigger}
          onclose={closeMenus}
          items={sprintMenuItems}
          onpick={(v) => assignSprint(v === "__none__" ? null : v)}
        >
          {#snippet empty()}No active sprint in this stream{/snippet}
        </OptionMenu>
      </div>

      <!-- Due date -->
      <div class="due-anchor" onclick={(e) => e.stopPropagation()}>
        {#if edit.editingDue}
          <input
            type="date"
            class="due-input"
            use:autofocus
            value={topic.due_date ? topic.due_date.slice(0, 10) : ""}
            onchange={saveDueDate}
            onblur={saveDueDate}
            onkeydown={(e) => { if (e.key === "Escape") edit.editingDue = false; }}
          />
        {:else}
          <button
            class="meta-chip due icon-chip"
            class:unset={!topic.due_date}
            style="color: {dueColor(topic)}"
            onclick={() => (edit.editingDue = true)}
            title={topic.due_date ? isoChipTitle(topic.due_date) : "Set due date"}
          ><span class="ph ph-calendar"></span></button>
        {/if}
      </div>
</div>

<style>
  /* Same layout contract as TopicHeader's .hdr-group — scoped CSS does
     not cross components, so the rule is duplicated here (see
     TopicHeaderCallControls' .topic-header-right for the same pattern). */
  .hdr-group {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }
  .menu-anchor { position: relative; display: inline-flex; }

  /* Meta chips (shared block with TopicHeader's ACTIVITY group — the
     base rules are duplicated per owner since selectors don't cross
     component boundaries). */
  .meta-chip {
    background: transparent;
    border: 1px solid var(--border-subtle);
    border-radius: 5px;
    padding: 2px 5px;
    font-size: 11px;
    cursor: pointer;
    color: var(--text-secondary);
    line-height: 1.3;
    transition: border-color 0.15s;
    white-space: nowrap;
  }
  /* icon-only chip variant (sprint / due / blocker): fixed tight
     square — the tooltip carries the text the chip used to show */
  .meta-chip.icon-chip {
    padding: 2px 4px;
    min-width: 22px;
    justify-content: center;
    text-align: center;
  }
  /* blocker chip keeps the glyph and count on one line */
  .meta-chip.blocker {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .meta-chip .ph {
    font-size: 11px;
  }
  .meta-chip:hover { border-color: var(--accent); }

  /* Empty pickers read as one family: dashed border + muted glyph, same
     language as the Assign button. Filled chips keep the solid border. */
  .meta-chip.unset {
    border-style: dashed;
    color: var(--text-tertiary);
  }
  .meta-chip.blocker {
    color: var(--status-blocked, #f43f5e);
    border: 1px solid var(--status-blocked, #f43f5e);
    background: rgba(244, 63, 94, 0.08);
    font-weight: 600;
    cursor: default;
  }

  .meta-chip.sprint.in-sprint {
    color: var(--text-primary);
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 10%, transparent);
  }

  /* Due */
  .due-input {
    background: var(--bg-deepest);
    border: 1px solid var(--accent);
    border-radius: 5px;
    color: var(--text-primary);
    font-size: 10px;
    padding: 2px 4px;
  }
  .due-anchor { position: relative; display: inline-flex; }
</style>
