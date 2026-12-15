<!--
	ModeBadge.svelte — the vim-style mode indicator pill.

	Shows `-- NORMAL --` (read-only) or `-- INSERT --` (caret in a text
	field). Dropped into the chat/lobby composer toolbars and the taskboard
	toolbar so the active keyboard mode is always visible.
-->
<script lang="ts">
	import { getKeyboardMode } from "$lib/utils/keyboard-mode.svelte";

	const mode = $derived(getKeyboardMode());
</script>

<span
	class="mode-badge"
	class:insert={mode === "insert"}
	data-testid="kb-mode"
	title={mode === "insert"
		? "Insert mode — Esc returns to read-only (normal) mode"
		: "Normal mode — i focuses the composer, ↑/↓ move in lists, ? shows all keys"}
>{mode === "insert" ? "-- INSERT --" : "-- NORMAL --"}</span>

<style>
	.mode-badge {
		display: inline-flex;
		align-items: center;
		padding: 1px 8px;
		border-radius: 6px;
		font-size: 10px;
		font-weight: 700;
		letter-spacing: 0.5px;
		font-family: var(--font-mono, ui-monospace, monospace);
		color: var(--text-muted, #8b8b9e);
		background: var(--bg-highlight, rgba(255, 255, 255, 0.06));
		border: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.1));
		user-select: none;
		white-space: nowrap;
	}
	.mode-badge.insert {
		color: var(--accent, #6e56cf);
		border-color: var(--accent, #6e56cf);
	}
</style>
