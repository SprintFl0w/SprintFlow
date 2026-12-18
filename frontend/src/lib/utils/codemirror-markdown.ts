/**
 * codemirror-markdown.ts — the advanced markdown editing engine for every
 * description box. CodeMirror 6 with the GFM flavor (tables, strikethrough,
 * task lists, autolinks) plus fenced-code language highlighting via
 * @codemirror/language-data.
 *
 * Chrome-free by design: the editor rides the app's CSS variables on a
 * transparent background so it drops into frost panes, dialogs and cards
 * without a theme of its own. File paste/drop integrates with the shared
 * attachment staging (same pipeline as the textarea composer), and the
 * window-level file-drop guard is honored via `data-file-drop`.
 */
import { EditorView, keymap, placeholder as cmPlaceholder } from "@codemirror/view";
import { Compartment, EditorState, type Extension } from "@codemirror/state";
import { markdown, markdownLanguage } from "@codemirror/lang-markdown";
import { languages } from "@codemirror/language-data";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { syntaxHighlighting, defaultHighlightStyle } from "@codemirror/language";

export interface MarkdownEditorHandle {
	view: EditorView;
	/** Replace the whole document (external value sync / snippet splices). */
	setDoc(value: string): void;
	/** Insert at the caret (or append) — attachment markdown references. */
	insertSnippet(snippet: string): void;
	focus(): void;
	setDisabled(disabled: boolean): void;
	destroy(): void;
}

export interface MarkdownEditorOptions {
	parent: HTMLElement;
	value: string;
	placeholder?: string;
	disabled?: boolean;
	/** Minimum content height in px (textarea `rows` parity). */
	minHeight?: number;
	onChange: (value: string) => void;
	/** File paste — routes into the shared attachment staging. */
	onPasteFiles?: (files: File[]) => void;
	/** File drop — routes into the shared attachment staging. */
	onDropFiles?: (files: File[]) => void;
	/** Focus left the editor (TaskFullView's save-on-blur). */
	onBlur?: () => void;
	/** The USER typed (never fires for programmatic setDoc) — dirty flags. */
	onInput?: () => void;
}

const editable = new Compartment();

/** The app's look — CSS variables only, no hardcoded colors. */
const theme = EditorView.theme({
	"&": {
		background: "var(--bg-deepest, var(--bg))",
		color: "var(--text-primary)",
		fontSize: "11.5px",
		fontFamily: "inherit",
		border: "1px solid var(--border-default)",
		borderRadius: "6px",
	},
	"&:focus-within": { borderColor: "var(--accent)" },
	"&.cm-focused": { outline: "none", borderColor: "var(--accent)" },
	"&.cm-editor-disabled": { opacity: 0.6, cursor: "not-allowed" },
	".cm-content": {
		padding: "8px",
		caretColor: "var(--accent)",
		fontFamily: "var(--font-mono, ui-monospace, monospace)",
		lineHeight: "1.55",
	},
	".cm-line": { padding: "0 2px" },
	".cm-scroller": { overflow: "auto", fontFamily: "inherit" },
	".cm-placeholder": { color: "var(--text-tertiary)" },
	".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--accent)" },
	".cm-selectionBackground, &.cm-focused .cm-selectionBackground": {
		background: "color-mix(in srgb, var(--accent) 22%, transparent) !important",
	},
	".cm-activeLine": { background: "transparent" },
	".cm-gutters": { display: "none" },
	".cm-activeLineGutter": { background: "transparent" },
	".cm-panels": { background: "var(--bg-surface)", color: "var(--text-primary)" },
});

const filterFiles = (dt: DataTransfer | null): File[] =>
	dt ? Array.from(dt.files ?? []).filter((f) => f.size > 0) : [];

export function createMarkdownEditor(opts: MarkdownEditorOptions): MarkdownEditorHandle {
	const extensions: Extension[] = [
		history(),
		markdown({ base: markdownLanguage, codeLanguages: languages }),
		EditorView.lineWrapping,
		keymap.of([...defaultKeymap, ...historyKeymap, indentWithTab]),
		cmPlaceholder(opts.placeholder ?? ""),
		theme,
		syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
		EditorView.updateListener.of((update) => {
			if (update.docChanged) opts.onChange(update.state.doc.toString());
		}),
		editable.of([EditorView.editable.of(!opts.disabled), EditorState.readOnly.of(!!opts.disabled)]),
		EditorView.domEventHandlers({
			paste: (event) => {
				const files = filterFiles(event.clipboardData);
				if (files.length > 0 && opts.onPasteFiles) {
					event.preventDefault();
					opts.onPasteFiles(files);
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
			drop: (event) => {
				const files = filterFiles(event.dataTransfer);
				if (files.length > 0 && opts.onDropFiles) {
					event.preventDefault();
					opts.onDropFiles(files);
					return true;
				}
				return false;
			},
			blur: () => {
				opts.onBlur?.();
				return false;
			},
			input: () => {
				opts.onInput?.();
				return false;
			},
		}),
	];

	const view = new EditorView({
		state: EditorState.create({ doc: opts.value, extensions }),
		parent: opts.parent,
	});
	if (opts.minHeight && opts.minHeight > 0) {
		view.contentDOM.style.minHeight = `${opts.minHeight}px`;
	}
	view.contentDOM.setAttribute("data-cm-markdown", "true");

	return {
		view,
		setDoc(value: string) {
			if (view.state.doc.toString() === value) return;
			view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: value } });
		},
		insertSnippet(snippet: string) {
			const { state } = view;
			const pos = state.selection.main.head;
			const doc = state.doc.toString();
			// textarea parity: a space before the snippet when gluing onto
			// non-whitespace keeps `word![img](…)` from eating the link
			const needsSpace = pos > 0 && !/\s/.test(doc[pos - 1] ?? "");
			const text = `${needsSpace ? " " : ""}${snippet}`;
			view.dispatch({
				changes: { from: pos, insert: text },
				selection: { anchor: pos + text.length },
			});
			view.focus();
		},
		focus() {
			view.focus();
		},
		setDisabled(disabled: boolean) {
			view.dispatch({
				effects: editable.reconfigure([
					EditorView.editable.of(!disabled),
					EditorState.readOnly.of(disabled),
				]),
			});
			view.contentDOM.parentElement?.classList.toggle("cm-editor-disabled", disabled);
		},
		destroy() {
			view.destroy();
		},
	};
}
