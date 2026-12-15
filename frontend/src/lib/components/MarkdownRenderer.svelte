<script lang="ts">
	import { authenticateMarkdownImages } from "$lib/utils/attachment-image";
	import { renderMarkdown } from "$lib/utils/markdown";
	import { mermaidEnhance } from "$lib/utils/mermaid-action";

	interface Props {
		content: string;
		class?: string;
	}

	let { content, class: className = "" }: Props = $props();
	let container = $state<HTMLElement | null>(null);
	$effect(() => {
		void content;
		return authenticateMarkdownImages(container);
	});
</script>

<div class="markdown-content md-gfm {className}" bind:this={container} use:mermaidEnhance>
	{@html renderMarkdown(content)}
</div>

<style>
	.markdown-content {
		font-size: 11px;
		line-height: 1.6;
		color: var(--text-primary);
	}
	/* Body styling (headings, lists, task checkboxes, tables, alerts) comes
	   from the shared global .md-gfm sheet (lib/styles/markdown-gfm.css):
	   Svelte scopes component styles, so scoped descendant rules here NEVER
	   matched the {@html}-injected markup — they were dead code. */
</style>
