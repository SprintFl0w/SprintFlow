<!--
	KeyboardCheatSheet.svelte — the `?` help modal.

	Listens for the `open-keyboard-help` DOM event dispatched by the
	keyboard router and renders every surface's keymap from one place.
	Built on Dialog.svelte (native showModal → top layer, native Esc).
-->
<script lang="ts">
	import Dialog from "$lib/components/Dialog.svelte";
	import { KEYBOARD_HELP_EVENT } from "$lib/utils/keyboard-mode.svelte";
	import { browser } from "$app/environment";

	let open = $state(false);

	$effect(() => {
		if (!browser) return;
		const handler = () => (open = true);
		document.addEventListener(KEYBOARD_HELP_EVENT, handler);
		return () => document.removeEventListener(KEYBOARD_HELP_EVENT, handler);
	});
</script>

<Dialog bind:open onClose={() => (open = false)} title="Keyboard shortcuts" width="lg">
	<div class="cheatsheet" data-testid="kb-cheatsheet">
		<section>
			<h3>Everywhere (normal mode)</h3>
			<table>
				<tbody>
					<tr><td><kbd>Esc</kbd></td><td>cancel edit → leave pane/composer (read-only) → clear selection</td></tr>
					<tr><td><kbd>i</kbd></td><td>focus the composer (insert mode)</td></tr>
					<tr><td><kbd>↑</kbd> <kbd>↓</kbd> / <kbd>j</kbd> <kbd>k</kbd></td><td>move between items — CYCLES both ends</td></tr>
					<tr><td><kbd>gg</kbd> / <kbd>G</kbd></td><td>jump to first / last item</td></tr>
					<tr><td><kbd>5j</kbd> / <kbd>3k</kbd> / <kbd>3gg</kbd></td><td>counted moves</td></tr>
					<tr><td><kbd>Enter</kbd></td><td>open the selected item</td></tr>
					<tr><td><kbd>/</kbd></td><td>focus omnibar search</td></tr>
					<tr><td><kbd>?</kbd></td><td>this cheat sheet</td></tr>
					<tr><td><kbd>Ctrl/Cmd+K</kbd></td><td>command palette</td></tr>
				</tbody>
			</table>
		</section>

		<section>
			<h3>Panes &amp; views</h3>
			<table>
				<tbody>
					<tr><td><kbd>[</kbd></td><td>toggle keyboard → left sidebar (arrows walk rows, Enter opens)</td></tr>
					<tr><td><kbd>]</kbd></td><td>toggle keyboard → right panel (j/k cycles live calls, Enter joins)</td></tr>
					<tr><td><kbd>gt</kbd></td><td>go to the task board</td></tr>
					<tr><td><kbd>gl</kbd></td><td>go to the stream lobby</td></tr>
					<tr><td><kbd>gb</kbd></td><td>back to the task board (from topic chat)</td></tr>
				</tbody>
			</table>
		</section>

		<section>
			<h3>Quick calls</h3>
			<table>
				<tbody>
					<tr><td><kbd>c</kbd> / <kbd>C</kbd></td><td>join/start a call — meeting mode: mic + camera + screen share (topic chat → topic · lobby/board → stream)</td></tr>
				</tbody>
			</table>
		</section>

		<section>
			<h3>Topic chat — messages (selected)</h3>
			<table>
				<tbody>
					<tr><td><kbd>e</kbd></td><td>edit your message</td></tr>
					<tr><td><kbd>d</kbd></td><td>delete your message</td></tr>
					<tr><td><kbd>r</kbd></td><td>reply</td></tr>
					<tr><td><kbd>q</kbd></td><td>quote</td></tr>
					<tr><td><kbd>p</kbd></td><td>pin / unpin</td></tr>
					<tr><td><kbd>s</kbd></td><td>save / unsave</td></tr>
					<tr><td><kbd>R</kbd></td><td>add reaction</td></tr>
					<tr><td><kbd>x</kbd></td><td>attach a file</td></tr>
					<tr><td><kbd>i</kbd> / <kbd>Enter</kbd></td><td>back to the composer</td></tr>
				</tbody>
			</table>
		</section>

		<section>
			<h3>Topic chat — the task itself (nothing selected)</h3>
			<table>
				<tbody>
					<tr><td><kbd>s</kbd> / <kbd>S</kbd></td><td>cycle task status forward / back</td></tr>
					<tr><td><kbd>P</kbd></td><td>cycle task priority</td></tr>
					<tr><td><kbd>=</kbd></td><td>cycle task progress</td></tr>
					<tr><td><kbd>a</kbd></td><td>assign the task to you / unassign</td></tr>
					<tr><td><kbd>d</kbd></td><td>due date editor</td></tr>
				</tbody>
			</table>
		</section>

		<section>
			<h3>Stream lobby</h3>
			<table>
				<tbody>
					<tr><td><kbd>r</kbd></td><td>quick reply to the newest message</td></tr>
					<tr><td><kbd>R</kbd></td><td>toggle auto-reply to last thread — sends follow the newest thread instead of the lobby</td></tr>
					<tr><td><kbd>Enter</kbd></td><td>jump into the selected item's topic</td></tr>
					<tr><td><kbd>f</kbd></td><td>narrow the feed to that topic</td></tr>
				</tbody>
			</table>
		</section>

		<section>
			<h3>Taskboard</h3>
			<table>
				<tbody>
					<tr><td><kbd>e</kbd></td><td>rename task</td></tr>
					<tr><td><kbd>E</kbd></td><td>edit description</td></tr>
					<tr><td><kbd>d</kbd></td><td>due date</td></tr>
					<tr><td><kbd>s</kbd></td><td>status menu</td></tr>
					<tr><td><kbd>P</kbd></td><td>priority menu</td></tr>
					<tr><td><kbd>=</kbd></td><td>progress menu</td></tr>
					<tr><td><kbd>a</kbd></td><td>assignee menu</td></tr>
					<tr><td><kbd>p</kbd></td><td>pin / unpin to top</td></tr>
					<tr><td><kbd>o</kbd></td><td>quick-add a task</td></tr>
					<tr><td><kbd>Enter</kbd></td><td>open the task's chat</td></tr>
				</tbody>
			</table>
		</section>

		<section>
			<h3>Lists (search · inbox · saved)</h3>
			<table>
				<tbody>
					<tr><td><kbd>↑</kbd> <kbd>↓</kbd> / <kbd>j</kbd> <kbd>k</kbd></td><td>move between items (cycling)</td></tr>
					<tr><td><kbd>x</kbd></td><td>mark read / remove (inbox · saved)</td></tr>
					<tr><td><kbd>Enter</kbd></td><td>open the selected item</td></tr>
				</tbody>
			</table>
		</section>
	</div>
</Dialog>

<style>
	.cheatsheet {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 18px 28px;
		padding: 4px 6px 10px;
	}
	section h3 {
		margin: 0 0 8px;
		font-size: 12px;
		text-transform: uppercase;
		letter-spacing: 0.6px;
		color: var(--text-muted, #8b8b9e);
	}
	table {
		width: 100%;
		border-collapse: collapse;
	}
	td {
		padding: 3px 0;
		font-size: 12px;
		vertical-align: top;
	}
	td:first-child {
		white-space: nowrap;
		padding-right: 12px;
	}
	td:last-child {
		color: var(--text-secondary, #b6b6c4);
	}
	kbd {
		display: inline-block;
		min-width: 18px;
		padding: 1px 6px;
		border-radius: 5px;
		border: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.12));
		background: var(--bg-highlight, rgba(255, 255, 255, 0.06));
		font-family: var(--font-mono, ui-monospace, monospace);
		font-size: 11px;
		text-align: center;
	}
	section:last-child {
		grid-column: 1 / -1;
	}
	@media (max-width: 720px) {
		.cheatsheet {
			grid-template-columns: 1fr;
		}
	}
</style>
