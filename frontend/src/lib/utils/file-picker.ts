/**
 * file-picker.ts — the mobile file-intake registry (ATT-008).
 *
 * One place that says what each mobile source MEANS, so no surface invents its
 * own `accept` string:
 *
 * | source    | accept    | capture       | multi | What the OS does                 |
 * | --------- | --------- | ------------- | ----- | -------------------------------- |
 * | `camera`  | image/*   | environment   | no    | straight into the back camera    |
 * | `gallery` | image/*   | —             | yes   | the photo library only           |
 * | `files`   | (unset)   | —             | yes   | document picker (Files, Drive…)  |
 *
 * `files` deliberately leaves `accept` UNSET — that is what today's composer
 * input does, and the OS sheet it produces already offers gallery + camera on
 * both Android and iOS. The two extra sources exist because that sheet is not
 * guaranteed everywhere (Android WebView shells, Firefox on Android) and because
 * camera capture is the most-requested mobile affordance.
 *
 * Desktop renders ONE input (the `files` one, in markup, exactly as before); the
 * camera/gallery inputs are created imperatively and only on touch-first
 * devices. `doc` is injectable so the wiring is provable without a browser
 * (`bun scripts/mobile-attachment-check.tmp.ts`).
 */
import { supportsCameraCapture, supportsMultipleSelection } from "./mobile";

export type AttachmentSource = "camera" | "gallery" | "files";

export interface SourceSpec {
	/** The `accept` value; "" means "leave the attribute off — anything goes". */
	accept: string;
	/** The `capture` value; null = no capture attribute (never on desktop). */
	capture: string | null;
	/** Whether multi-selection is requested (the OS picker has the last word). */
	multiple: boolean;
}

export interface SourceMeta extends SourceSpec {
	label: string;
	icon: string;
}

/** Ordered camera-first: on a phone that is what the thumb reaches for. */
export const ATTACHMENT_SOURCES: Record<AttachmentSource, SourceMeta> = {
	camera: { label: "Take a photo", icon: "ph-camera", accept: "image/*", capture: "environment", multiple: false },
	gallery: { label: "Photo library", icon: "ph-photo-film", accept: "image/*", capture: null, multiple: true },
	files: { label: "Choose files", icon: "ph-folder-open", accept: "", capture: null, multiple: true },
};

/** The spec for one source. `multipleAllowed` defaults to the engine probe;
 *  pass it explicitly to ask what a given engine would get. Camera capture
 *  yields exactly one frame wherever it runs, so it is never multi. */
export function sourceSpec(source: AttachmentSource, multipleAllowed = supportsMultipleSelection()): SourceSpec {
	const meta = ATTACHMENT_SOURCES[source];
	return {
		accept: meta.accept,
		capture: meta.capture,
		multiple: source !== "camera" && meta.multiple && multipleAllowed,
	};
}

/** Sources a device can actually be offered, in menu order. Camera and the
 *  photo library are touch-only entry points — desktop reaches everything
 *  through the document sheet the `files` input already opens. */
export function availableSources(touchFirst = supportsCameraCapture()): AttachmentSource[] {
	if (!touchFirst) return ["files"];
	return ["camera", "gallery", "files"];
}

/** Push a source's spec onto a real input element (markup or created). */
export function applySourceSpec(input: PickerInput, source: AttachmentSource): void {
	const spec = sourceSpec(source);
	input.type = "file";
	if (spec.accept) input.accept = spec.accept;
	input.multiple = spec.multiple;
	if (spec.capture) input.setAttribute("capture", spec.capture);
}

/** One `<input>`'s behaviour, handed back to the caller. */
export interface FilePickerHandle {
	/** Must run inside a user gesture — that is what unlocks the picker. */
	open: () => void;
	/** Take the input out of the document again. */
	destroy: () => void;
}

/** The DOM surface a picker input needs; a stub satisfies it in tests. */
export interface PickerInput {
	type: string;
	accept: string;
	multiple: boolean;
	value: string;
	files: ArrayLike<File> | null;
	style: { display?: string };
	setAttribute: (name: string, value: string) => void;
	addEventListener: (type: string, fn: () => void) => void;
	removeEventListener: (type: string, fn: () => void) => void;
	click: () => void;
}

export interface PickerDoc {
	createElement: (tag: string) => unknown;
	body: { appendChild: (node: unknown) => unknown; removeChild: (node: unknown) => unknown } | null;
}

export interface FilePickerOptions {
	/** Force multi-select off for a surface that only wants one file. */
	multiple?: boolean;
	/** Injectable document (tests run without a browser). */
	doc?: PickerDoc;
}

function liveDoc(): PickerDoc | null {
	if (typeof document === "undefined") return null;
	const body = document.body;
	return {
		createElement: (tag) => document.createElement(tag),
		body: body
			? {
					appendChild: (node) => body.appendChild(node as Node),
					removeChild: (node) => body.removeChild(node as Node),
				}
			: null,
	};
}

/**
 * A ready-to-open hidden `<input>` for one source. `onFiles` receives plain
 * `File[]` — the shared `AttachmentManager.stageFiles` entry point, never a
 * per-surface copy of the pipeline. The value is cleared before every open (so
 * re-picking the same file still fires `change`) and after every change (so no
 * stale selection lingers).
 */
export function createFilePicker(
	source: AttachmentSource,
	onFiles: (files: File[]) => void,
	options: FilePickerOptions = {},
): FilePickerHandle {
	const doc = options.doc ?? liveDoc();
	if (!doc) return { open: () => {}, destroy: () => {} };
	const input = doc.createElement("input") as PickerInput;
	applySourceSpec(input, source);
	if (options.multiple === false) input.multiple = false;
	input.setAttribute("aria-hidden", "true");
	input.style.display = "none";

	const onChange = (): void => {
		const files = Array.from(input.files ?? []);
		input.value = "";
		if (files.length > 0) onFiles(files);
	};
	input.addEventListener("change", onChange);
	doc.body?.appendChild(input);

	return {
		open() {
			input.value = "";
			input.click();
		},
		destroy() {
			input.removeEventListener("change", onChange);
			input.value = "";
			doc.body?.removeChild(input);
		},
	};
}
