<!--
	MarkdownEditor.svelte — Svelte wrapper around the CodeMirror 6 markdown
	engine (codemirror-markdown.ts). Same contract as a bound textarea:
	`bind:value`, placeholder, disabled — plus file paste/drop hooks so the
	shared attachment staging works unchanged, and an onBlur for
	save-on-blur surfaces (TaskFullView).
-->
<script lang="ts">
	import { onMount } from "svelte";
	import {
		createMarkdownEditor,
		type MarkdownEditorHandle,
	} from "$lib/utils/codemirror-markdown";

	interface Props {
		value?: string;
		placeholder?: string;
		disabled?: boolean;
		/** Textarea `rows` parity — minimum content height. */
		rows?: number;
		ariaLabel?: string;
		onPasteFiles?: (files: File[]) => void;
		onDropFiles?: (files: File[]) => void;
		onBlur?: () => void;
		/** The USER typed (never fires for programmatic setDoc) — dirty flags. */
		onInput?: () => void;
	}

	let {
		value = $bindable(""),
		placeholder = "Describe this…",
		disabled = false,
		rows = 4,
		ariaLabel = "Description",
		onPasteFiles,
		onDropFiles,
		onBlur,
		onInput,
	}: Props = $props();

	let host = $state<HTMLDivElement | null>(null);
	let handle: MarkdownEditorHandle | null = null;

	onMount(() => {
		if (!host) return;
		handle = createMarkdownEditor({
			parent: host,
			value,
			placeholder,
			disabled,
			minHeight: rows * 18 + 16,
			onChange: (v) => {
				value = v;
			},
			onPasteFiles,
			onDropFiles,
			onBlur,
			onInput,
		});
		handle.view.contentDOM.setAttribute("aria-label", ariaLabel);
		return () => {
			handle?.destroy();
			handle = null;
		};
	});

	// External value writes (attachment snippet splices, resets, parent
	// loads) — push into the doc unless it already matches (a doc-driven
	// onChange round-trips here and must be a no-op).
	$effect(() => {
		const v = value;
		handle?.setDoc(v);
	});

	$effect(() => {
		handle?.setDisabled(disabled);
	});

	/** Parents focus the editor (edit-mode entry). */
	export function focus() {
		handle?.focus();
	}

	/** Attachment markdown reference at the caret. */
	export function insertSnippet(snippet: string) {
		handle?.insertSnippet(snippet);
	}
</script>

<div bind:this={host} class="cm-markdown-host" aria-label={ariaLabel}></div>

<style>
	.cm-markdown-host :global(.cm-editor) {
		width: 100%;
	}
</style>
