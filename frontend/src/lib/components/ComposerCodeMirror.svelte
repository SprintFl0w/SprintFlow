<!--
	ComposerCodeMirror — the composer INPUT for every surface (2026-12: CodeMirror
	everywhere). GFM markdown editing with the FULL existing composer contract:

	- @user / @team / #stream / #Stream>Topic / >>msg autocompletes
	  (MentionAutocomplete, capture-phase keydown BEFORE CM's keymap)
	- Enter sends / Shift+Enter newline / Tab completes — via the host's
	  capture-phase forwarder: surface handlers run first; anything they
	  preventDefault is stopped before CM sees it
	- paste/drop files → the surface's staging pipeline
	- value binding drives drafts, slash-command detection, upload-ref splices
	- expanded: the pill grows IN PLACE (cap lifts to 60vh)

	The editor itself is exposed as a ComposerTextInput adapter so all the
	caret-math helpers (trigger scan, insertion, meeting links, upload splices)
	keep their textarea-era code unchanged.
-->
<script lang="ts">
	import { onMount } from "svelte";
	import { EditorView, keymap, placeholder as cmPlaceholder } from "@codemirror/view";
	import { Compartment, EditorState, type Extension } from "@codemirror/state";
	import { markdown, markdownLanguage, insertNewlineContinueMarkupCommand, deleteMarkupBackward } from "@codemirror/lang-markdown";
	import { languages } from "@codemirror/language-data";
	import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
	import { syntaxHighlighting, HighlightStyle } from "@codemirror/language";
	import { tags as t } from "@lezer/highlight";
	import { createComposerTextInput, type ComposerTextInput } from "$lib/utils/composer-input";
	import MentionAutocomplete from "$lib/components/MentionAutocomplete.svelte";

	interface Props {
		value?: string;
		placeholder?: string;
		disabled?: boolean;
		/** ⤢ grown-in-place pill: cap lifts to 60vh, floor 200px. */
		expanded?: boolean;
		/** Textarea-rows parity — minimum content height floor. */
		rows?: number;
		ariaLabel?: string;
		/** Plain Enter (no shift) — the surface's send. */
		onEnter?: () => void;
		/** Every keydown, host-capture phase — slash nav, arrow-up reply-last,
		 * Escape. If it preventDefaults, CM is blocked for that key. */
		onKeyDown?: (e: KeyboardEvent) => void;
		onFiles?: (files: File[]) => void;
		/** The USER typed — surfaces clear stale suggestion state. */
		onInput?: () => void;
		/** Autocomplete feed context (the >> picker). */
		replyMessages?: () => Array<{
			id: string;
			content: string | null;
			sender?: { name?: string | null; email?: string | null } | null;
			sender_type?: string | null;
			created_at: string;
		}>;
		replyMaps?: () => import("$lib/utils/chat-refs").ShortIdMaps | null | undefined;
		onMentionInserted?: (mention: { name: string; type: string; id: string }) => void;
		/** The ComposerTextInput adapter — parents read caret/insert. */
		input?: ComposerTextInput | null;
	}

	let {
		value = $bindable(""),
		placeholder = "Write a message…",
		disabled = false,
		expanded = false,
		/** Multi-row floor (2026-12-18 user ask): the resting editor is a
		 *  real writing area (3 lines), grows with content to the cap, and
		 *  the WHOLE box catches focus like a textarea did. */
		rows = 3,
		ariaLabel = "Message",
		onEnter,
		onKeyDown,
		onFiles,
		onInput,
		replyMessages,
		replyMaps,
		onMentionInserted,
		input = $bindable(null),
	}: Props = $props();

	let host = $state<HTMLDivElement | null>(null);
		/** The compose pill (SharedComposer's .input-container) — mention popup
		 *  snaps OUT of it, base pinned to its top edge. */
		const anchor = $derived(host?.closest<HTMLElement>(".input-container") ?? null);
	let view: EditorView | null = null;
	let adapter = $state<ComposerTextInput | null>(null);

	const editable = new Compartment();

	/** The markdown-continuation command (list/task/quote markers carry to
	 *  the next line) — insertNewlineContinueMarkupCommand is a FACTORY. */
	const continueMarkupCommand = insertNewlineContinueMarkupCommand();

	/** Continuation + TASK-AWARE (user spec): stock lang-markdown carries
	 *  `- ` but drops the checkbox. When the old line was a task item, splice
	 *  `[ ] ` onto the fresh marker line. */
	function continueMarkdownLine() {
		if (!view) return;
		const head = view.state.selection.main.head;
		const prevLine = view.state.doc.lineAt(head);
		const wasTask = /^(\s*)(?:[-*+]|\d+[.)])\s+\[[ xX]\]\s/.test(prevLine.text);
		if (!continueMarkupCommand(view)) return;
		if (!wasTask) return;
		const nHead = view.state.selection.main.head;
		const newLine = view.state.doc.lineAt(nHead);
		const m = /^(\s*(?:[-*+]|\d+[.)])\s)(.*)$/.exec(newLine.text);
		if (!m || m[2] !== "") return; // only decorate a fresh empty marker
		view.dispatch({
			changes: { from: newLine.from, to: newLine.from + m[1].length, insert: `${m[1]}[ ] ` },
			selection: { anchor: newLine.from + m[1].length + 4 },
		});
	}

	/* Capture-phase key routing on the host — fires BEFORE CM's target-phase
	   keymap on contentDOM (capture descends first). Surface handlers may
	   preventDefault; that blocks CM for the key. */
	function hostKeydown(e: KeyboardEvent) {
		if (e.isComposing || e.keyCode === 229) return; // IME owns it
		// An OPEN mention picker owns the keyboard (nav/complete/esc). Its own
		// host-capture listener registered AFTER ours (its effect re-runs once
		// adapter+host exist), so ours must STEP ASIDE or Enter would send
		// instead of completing — and the POST resolve would then wipe the
		// inserted draft. The dialog is the picker's OWN markup (a sibling of
		// the editor host), so look in the DOCUMENT, not under host.
		if (document.querySelector("dialog.mention-autocomplete[open]")) return;
		// ⌘/Ctrl+Enter = MARKDOWN-CONTINUATION newline (list/task/quote markers
		// carry to the next line, like the CM demo's Enter). Runs BEFORE surface
		// handlers so chat-keyboard's plain-Enter send can never see it.
		if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey) {
			e.preventDefault();
			e.stopPropagation();
			continueMarkdownLine();
			return;
		}
		onKeyDown?.(e);
		if (e.defaultPrevented) {
			e.stopPropagation();
			return;
		}
		if (e.key === "Enter" && !e.shiftKey) {
			// Enter ALWAYS sends when a send hook exists (2026-12 user spec —
			// no context switching). Without one (description editors) it falls
			// through to CM's default newline.
			if (onEnter) {
				e.preventDefault();
				e.stopPropagation();
				onEnter();
				return;
			}
		}
	}

	/* Clicks on editor chrome (not the contentDOM) focus the editor. The
	   mention dialog lives OUTSIDE host, so its own clicks never get here. */
	function hostMousedown(e: MouseEvent) {
		if (!view || !host) return;
		const target = e.target as Node;
		if (view.contentDOM.contains(target)) return; // CM handles it natively
		e.preventDefault(); // keep the blur from stealing focus back
		view.focus();
	}

	const filterFiles = (dt: DataTransfer | null): File[] =>
		dt ? Array.from(dt.files ?? []).filter((f) => f.size > 0) : [];

	onMount(() => {
		if (!host) return;
		/* MARKDOWN MODE, VISIBLE: the parser alone renders as plain text —
		   the syntax tags need a HighlightStyle (themed to the app's
		   --hljs-* palette, same tokens the read-side renderer uses) and
		   fenced code needs codeLanguages (all of @codemirror/language-data).
		   markdownLanguage's base ALREADY carries GFM (tables, strikethrough,
		   task lists, autolinks). */
		const mdHighlight = HighlightStyle.define([
			{ tag: t.heading, class: "md-tok-heading" },
			{ tag: t.emphasis, class: "md-tok-em" },
			{ tag: t.strong, class: "md-tok-strong" },
			{ tag: t.strikethrough, class: "md-tok-strike" },
			{ tag: t.link, class: "md-tok-link" },
			{ tag: t.url, class: "md-tok-url" },
			{ tag: t.monospace, class: "md-tok-code" },
			{ tag: t.quote, class: "md-tok-quote" },
			{ tag: t.list, class: "md-tok-list" },
			{ tag: t.contentSeparator, class: "md-tok-hr" },
			// nested fenced-code languages — the app's --hljs-* token palette
			{ tag: t.keyword, class: "md-tok-keyword" },
			{ tag: [t.typeName, t.className], class: "md-tok-type" },
			{ tag: [t.string, t.special(t.string)], class: "md-tok-string" },
			{ tag: [t.number, t.bool], class: "md-tok-number" },
			{ tag: [t.comment, t.meta], class: "md-tok-comment" },
			{ tag: [t.function(t.variableName), t.function(t.propertyName)], class: "md-tok-fn" },
		]);
		const theme = EditorView.theme({
			"&": {
				background: "transparent",
				border: "none",
				fontSize: "13px",
				fontFamily: "inherit",
			},
			"&.cm-focused": { outline: "none" },
			".cm-content": {
				padding: "2px 4px",
				/* FILL THE BOX (2026-12-18): the content must cover the whole
				   scroller so a click anywhere inside the editor lands on the
				   contentDOM → focuses + places the cursor (a textarea's
				   behavior). Without this, only the text line is clickable. */
				minHeight: "100%",
				boxSizing: "border-box",
				caretColor: "var(--accent)",
				fontFamily: "inherit",
				fontSize: "13px",
				lineHeight: "1.45",
				letterSpacing: "0.01em",
			},
			".cm-line": { padding: "0" },
			".cm-scroller": {
				overflowY: "auto",
				overflowX: "hidden",
				maxHeight: "240px",
				minHeight: `${rows * 18 + 16}px`,
				fontFamily: "inherit",
			},
			".cm-placeholder": { color: "var(--text-tertiary)" },
			".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--accent)" },
			".cm-selectionBackground, &.cm-focused .cm-selectionBackground": {
				background: "color-mix(in srgb, var(--accent) 22%, transparent) !important",
			},
			".cm-activeLine": { background: "transparent" },
			".cm-gutters": { display: "none" },
			".cm-activeLineGutter": { background: "transparent" },
		});

		view = new EditorView({
			state: EditorState.create({
				doc: value,
				extensions: [
					history(),
					markdown({ base: markdownLanguage, codeLanguages: languages }),
					syntaxHighlighting(mdHighlight),
					EditorView.lineWrapping,
					// markdown input bindings: Backspace removes markup; Ctrl/Cmd+
					// Enter continuation is routed by the HOST handler above (before
					// surface handlers) — not via a keymap
					keymap.of([{ key: "Backspace", run: deleteMarkupBackward }]),
					keymap.of([...defaultKeymap, ...historyKeymap]),
					cmPlaceholder(placeholder),
					theme,
					editable.of([EditorView.editable.of(!disabled), EditorState.readOnly.of(disabled)]),
					EditorView.updateListener.of((update) => {
						if (update.docChanged) {
							value = update.state.doc.toString();
							onInput?.();
							// The autocomplete scans ride input events (textarea
							// contract). CM applies DOM changes asynchronously
							// (MutationObserver), so the NATIVE input event can
							// reach the scanners with STALE state — re-dispatch
							// here, where the doc is guaranteed current.
							update.view.contentDOM.dispatchEvent(
								new Event("input", { bubbles: true }),
							);
						}
					}),
					EditorView.domEventHandlers({
						paste: (event) => {
							const files = filterFiles(event.clipboardData);
							if (files.length > 0 && onFiles) {
								event.preventDefault();
								onFiles(files);
								return true;
							}
							return false;
						},
						drop: (event) => {
							const files = filterFiles(event.dataTransfer);
							if (files.length > 0 && onFiles) {
								event.preventDefault();
								onFiles(files);
								return true;
							}
							return false;
						},
						dragover: (event) => {
							if (event.dataTransfer?.types?.includes("Files")) {
								event.preventDefault();
								return true;
							}
							return false;
						},
					}),
				] as Extension[],
			}),
			parent: host,
		});
		view.contentDOM.setAttribute("aria-label", ariaLabel);
		view.contentDOM.setAttribute("data-cm-composer", "true");

		adapter = createComposerTextInput(view);
		input = adapter;

		host.addEventListener("keydown", hostKeydown, true);

		/* CATCH FOCUS (2026-12-18 user ask): a click on the editor BOX but
		   off the text (padding below the last line, the scrollbar gutter)
		   must focus like a textarea did — CM only focuses via contentDOM. */
		host.addEventListener("mousedown", hostMousedown);

		return () => {
			host?.removeEventListener("keydown", hostKeydown, true);
			host?.removeEventListener("mousedown", hostMousedown);
			adapter?.destroy();
			adapter = null;
			view?.destroy();
			view = null;
			input = null;
		};
	});

	// external value writes (draft restore, snippet splices, reply refs)
	$effect(() => {
		const v = value;
		if (adapter && adapter.value !== v) adapter.value = v;
	});

	$effect(() => {
		if (!view) return;
		view.dispatch({
			effects: editable.reconfigure([
				EditorView.editable.of(!disabled),
				EditorState.readOnly.of(disabled),
			]),
		});
	});

	export function focus() {
		adapter?.focus();
	}
</script>

<div
	bind:this={host}
	class="cm-composer-host"
	class:expanded
	class:disabled
	aria-label={ariaLabel}
></div>

{#if adapter}
	<MentionAutocomplete
		textarea={adapter}
		eventTarget={host}
		anchorEl={anchor}
		{replyMessages}
		{replyMaps}
		{onMentionInserted}
	/>
{/if}

<style>
	.cm-composer-host {
		width: 100%;
		min-width: 0;
	}
	.cm-composer-host :global(.cm-editor) {
		width: 100%;
	}
	/* ⤢ grown-in-place: the cap lifts, the floor shows a real writing area */
	.cm-composer-host.expanded :global(.cm-scroller) {
		max-height: 60vh;
		min-height: 200px;
	}
	.cm-composer-host.disabled {
		opacity: 0.6;
		cursor: not-allowed;
	}
	/* ── markdown-mode token colors — the --hljs-* palette the read-side
	   renderer uses, so editing looks like the message will post ── */
	.cm-composer-host :global(.md-tok-heading) {
		color: var(--text-primary);
		font-weight: 700;
		font-size: 1.12em;
	}
	.cm-composer-host :global(.md-tok-strong) {
		color: var(--text-primary);
		font-weight: 700;
	}
	.cm-composer-host :global(.md-tok-em) {
		color: var(--text-primary);
		font-style: italic;
	}
	.cm-composer-host :global(.md-tok-strike) {
		text-decoration: line-through;
		color: var(--text-tertiary);
	}
	.cm-composer-host :global(.md-tok-link) {
		color: var(--accent);
	}
	.cm-composer-host :global(.md-tok-url) {
		color: var(--hljs-string, #34d399);
		opacity: 0.85;
	}
	.cm-composer-host :global(.md-tok-code) {
		font-family: var(--font-mono, ui-monospace, monospace);
		color: var(--hljs-string, #34d399);
	}
	.cm-composer-host :global(.md-tok-quote) {
		color: var(--hljs-comment, #5c5f73);
		font-style: italic;
	}
	.cm-composer-host :global(.md-tok-list) {
		color: var(--accent);
		font-weight: 700;
	}
	.cm-composer-host :global(.md-tok-hr) {
		color: var(--hljs-punctuation, #8b8fa3);
	}
	.cm-composer-host :global(.md-tok-keyword) {
		color: var(--hljs-keyword, #a78bfa);
	}
	.cm-composer-host :global(.md-tok-type) {
		color: var(--hljs-type, #60a5fa);
	}
	.cm-composer-host :global(.md-tok-string) {
		color: var(--hljs-string, #34d399);
	}
	.cm-composer-host :global(.md-tok-number) {
		color: var(--hljs-number, #fb923c);
	}
	.cm-composer-host :global(.md-tok-comment) {
		color: var(--hljs-comment, #5c5f73);
		font-style: italic;
	}
	.cm-composer-host :global(.md-tok-fn) {
		color: var(--hljs-function, #818cf8);
	}
</style>
