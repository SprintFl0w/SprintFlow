<!--
	ChatCommandHelp — the "/help" command reference panel that opens above
	the composer (not a native dialog: it is a composer-anchored overlay).

	ChatBox owns the state (showCommandHelp/commandError); this child renders
	the reference list, the parse-error block with "did you mean" chips, and
	reports clicks back through onDismiss/onPick.
-->
<script lang="ts">
	import SprintyAvatar from "$lib/components/SprintyAvatar.svelte";
	import { chatCommands, groupCommands } from "$lib/utils/chat-commands";

	interface Props {
		/** Parse/send error line, if any. */
		error: { command: string; message: string } | null;
		onDismiss: () => void;
		/** A "did you mean" chip was clicked (fills the composer). */
		onPick: (name: string) => void;
	}

	let { error, onDismiss, onPick }: Props = $props();

	/** Grouped reference — mirrors the "/" menu's sections exactly. */
	const sections = $derived(groupCommands(chatCommands));
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="command-help-modal" onclick={onDismiss}>
	<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
	<div class="command-help-content" onclick={(e) => e.stopPropagation()}>
		<div class="help-header">
			<div class="help-header-left">
				<SprintyAvatar size={36} badge title="Sprinty — system bot" />
				<div class="help-header-text">
					<h3>Available Commands</h3>
					<p class="help-tagline">Woof! I'm <strong>Sprinty</strong> 🐾⚡ — here's my bag of tricks:</p>
				</div>
			</div>
			<!-- svelte-ignore a11y_consider_explicit_label -->
			<button class="help-close" onclick={onDismiss}>
				<span class="ph ph-x"></span>
			</button>
		</div>

		{#if error}
			{@const cmdErr = error}
			<div class="command-error">
				<strong>Error:</strong> {cmdErr.message}
				<div class="command-suggestion">
					Did you mean:
					{#each chatCommands.filter(c => c.name.startsWith(cmdErr.command.substring(1))).slice(0, 3) as cmd}
						<button class="suggestion-btn" onclick={() => onPick(cmd.name)}>{cmd.name}</button>
					{/each}
				</div>
			</div>
		{/if}

		<div class="help-list">
			{#each sections as section (section.key)}
				<div class="help-group">
					<div class="help-group-head">
						<i class="ph {section.icon}"></i>
						<span>{section.label}</span>
					</div>
					<div class="help-group-items">
						{#each section.items as cmd (cmd.name)}
							<div class="help-item" class:sprinty={cmd.name === "/ask"}>
								<div class="help-command">
									{#if cmd.name === "/ask"}
										<span class="cmd-avatar"><SprintyAvatar size={16} title="Sprinty — system assistant" /></span>
									{/if}
									<span class="cmd-name">{cmd.name}</span>
									{#if cmd.params}
										<span class="cmd-params">{cmd.params}</span>
									{/if}
								</div>
								<div class="help-desc">{cmd.description}</div>
								{#if cmd.example}
									<div class="help-example">Example: <code>{cmd.example}</code></div>
								{/if}
							</div>
						{/each}
					</div>
				</div>
			{/each}
		</div>

		<div class="help-footer">
			<p>💡 Tip: Press <kbd>↑</kbd> <kbd>↓</kbd> to navigate, <kbd>Enter</kbd> to select, <kbd>Esc</kbd> to close</p>
		</div>
	</div>
</div>

<style>
	/* Command Help Modal */
	.command-help-modal {
		position: absolute;
		bottom: calc(100% + 12px);
		left: 0;
		right: 0;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 12px;
		box-shadow: 0 -8px 32px rgba(0, 0, 0, 0.5);
		max-height: 500px;
		overflow-y: auto;
		z-index: 200;
		animation: slideUp 0.2s ease-out;
	}

	@keyframes slideUp {
		from {
			opacity: 0;
			transform: translateY(10px);
		}
		to {
			opacity: 1;
			transform: translateY(0);
		}
	}

	.command-help-content {
		padding: 16px;
	}

	.help-header {
		display: flex;
		align-items: center;
		justify-content: space-between;
		margin-bottom: 16px;
		padding-bottom: 12px;
		border-bottom: 1px solid var(--border-subtle);
	}

	.help-header-left {
		display: flex;
		align-items: center;
		gap: 10px;
	}

	.help-header-text h3 {
		margin: 0;
	}

	.help-tagline {
		margin: 2px 0 0;
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.help-tagline strong {
		color: var(--accent);
	}

	.help-header h3 {
		font-size: 14px;
		font-weight: 600;
		color: var(--text-primary);
		margin: 0;
	}

	.help-close {
		background: none;
		border: none;
		color: var(--text-tertiary);
		font-size: 17px;
		cursor: pointer;
		padding: 4px 8px;
		border-radius: 4px;
		transition: all 0.15s;
	}

	.help-close:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.command-error {
		background: rgba(248, 113, 113, 0.1);
		border: 1px solid rgba(248, 113, 113, 0.3);
		border-radius: 8px;
		padding: 12px;
		margin-bottom: 16px;
		color: var(--status-blocked);
		font-size: 12px;
	}

	.command-suggestion {
		margin-top: 8px;
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}

	.suggestion-btn {
		background: var(--accent);
		color: white;
		border: none;
		border-radius: 4px;
		padding: 4px 10px;
		font-size: 11px;
		cursor: pointer;
		transition: background 0.15s;
	}

	.suggestion-btn:hover {
		background: var(--accent-hover);
	}

	.help-list {
		display: flex;
		flex-direction: column;
		gap: 16px;
	}

	/* Grouped reference — one labeled section per command family, two columns
	   on wide panels so the whole vocabulary fits without endless scrolling */
	.help-group-head {
		display: flex;
		align-items: center;
		gap: 6px;
		font-size: 10px;
		font-weight: 600;
		letter-spacing: 0.07em;
		text-transform: uppercase;
		color: var(--text-tertiary);
		margin-bottom: 8px;
	}

	.help-group-head .ph {
		color: var(--accent);
		font-size: 12px;
	}

	.help-group-items {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(260px, 100%), 1fr));
		gap: 8px;
	}

	.help-item {
		padding: 10px;
		background: var(--bg-surface);
		border-radius: 8px;
		transition: background 0.15s;
	}

	.help-item:hover {
		background: var(--bg-highlight);
	}

	/* The Ask Sprinty entry gets the paw treatment, like its menu row */
	.help-item.sprinty {
		background: color-mix(in srgb, var(--accent) 8%, var(--bg-surface));
	}

	.cmd-avatar {
		display: inline-flex;
		align-items: center;
	}

	.help-command {
		display: flex;
		align-items: center;
		gap: 8px;
		margin-bottom: 4px;
	}

	.cmd-name {
		font-weight: 600;
		color: var(--accent);
		font-size: 12px;
	}

	.cmd-params {
		color: var(--text-tertiary);
		font-size: 11px;
	}

	.help-desc {
		color: var(--text-secondary);
		font-size: 12px;
		margin-bottom: 4px;
	}

	.help-example {
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.help-example code {
		background: var(--bg-deep);
		padding: 2px 6px;
		border-radius: 4px;
		color: var(--text-secondary);
	}

	.help-footer {
		margin-top: 16px;
		padding-top: 12px;
		border-top: 1px solid var(--border-subtle);
		font-size: 10px;
		color: var(--text-tertiary);
		text-align: center;
	}

	.help-footer kbd {
		background: var(--bg-deep);
		padding: 2px 6px;
		border-radius: 4px;
		font-size: 9.5px;
		border: 1px solid var(--border-default);
	}
</style>
