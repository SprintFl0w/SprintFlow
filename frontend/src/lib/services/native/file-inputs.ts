import { Capacitor } from "@capacitor/core";
import { requireMediaPermission } from "./permissions";

/** Keep the same accept contract as the existing browser upload control. */
export function acceptsFile(accept: string, name: string, mime: string): boolean {
	const types = accept.toLowerCase().split(",").map((s) => s.trim()).filter(Boolean);
	return types.length === 0 || types.some((type) => {
		if (type.startsWith(".")) return name.toLowerCase().endsWith(type);
		if (type === "*/*") return true;
		if (type.endsWith("/*")) return (mime || "").toLowerCase().startsWith(type.slice(0, -1));
		return type === (mime || "").toLowerCase();
	});
}

function isCancellation(error: unknown): boolean {
	const e = error as { code?: string; message?: string };
	return e?.code === "OS-PLUG-CAMR-0006" || /\bcancel(?:led|ed)?\b/i.test(e?.message ?? "");
}

async function loadFile(path: string, name: string, mime: string, webPath?: string): Promise<File> {
	const response = await fetch(webPath || Capacitor.convertFileSrc(path));
	if (!response.ok) throw new Error("Could not read the selected file. Please select it again.");
	return new File([await response.blob()], name, { type: mime });
}

async function pickFiles(input: HTMLInputElement): Promise<File[]> {
	const { ActionSheet, ActionSheetButtonStyle } = await import("@capacitor/action-sheet");
	const { FilePicker } = await import("@capawesome/capacitor-file-picker");
	const jpeg = acceptsFile(input.accept, "photo.jpg", "image/jpeg");
	const png = acceptsFile(input.accept, "photo.png", "image/png");
	const images = !input.accept || /image\/|\.(?:jpe?g|png|gif|webp|heic)\b/i.test(input.accept);
	const videos = !input.accept || /video\/|\.(?:mp4|mov|webm)\b/i.test(input.accept);
	const choices: { title: string; kind: "camera" | "media" | "files" | "cancel" }[] = [];
	if (jpeg || png) choices.push({ title: "Take photo", kind: "camera" });
	if (images || videos) choices.push({ title: images && videos ? "Photos and videos" : images ? "Photos" : "Videos", kind: "media" });
	choices.push({ title: "Choose files", kind: "files" }, { title: "Cancel", kind: "cancel" });
	const { index } = await ActionSheet.showActions({
		title: "Add attachment",
		options: choices.map(({ title, kind }) => ({
			title,
			style: kind === "cancel" ? ActionSheetButtonStyle.Cancel : ActionSheetButtonStyle.Default,
		})),
	});
	const choice = choices[index]?.kind;
	if (!choice || choice === "cancel") return [];
	if (choice === "camera") {
		await requireMediaPermission("camera");
		const { Camera, EncodingType } = await import("@capacitor/camera");
		const photo = await Camera.takePhoto({
			quality: 90,
			encodingType: jpeg ? EncodingType.JPEG : EncodingType.PNG,
			saveToGallery: false,
		});
		const path = photo.uri ?? photo.webPath;
		if (!path) throw new Error("The camera did not return a photo. Please try again.");
		return [await loadFile(path, `photo-${Date.now()}.${jpeg ? "jpg" : "png"}`, jpeg ? "image/jpeg" : "image/png")];
	}

	const options = { limit: input.multiple ? 0 : 1, readData: false };
	// Do not request broad storage/library access. The system picker grants
	// access to only the files the user chooses, including limited iOS photos.
	const acceptedTypes = input.accept.split(",").map((s) => s.trim()).filter(Boolean);
	// Extension-only accept entries cannot be passed as native MIME types.
	// Leave the picker unrestricted in that case, then validate the result.
	const types = acceptedTypes.every((s) => s.includes("/")) ? acceptedTypes : [];
	const result = choice === "media"
		? await (images && videos ? FilePicker.pickMedia : images ? FilePicker.pickImages : FilePicker.pickVideos)({ ...options, skipTranscoding: false })
		: await FilePicker.pickFiles({ ...options, types: types.length ? types : undefined });
	const files: File[] = [];
	// Read sequentially to avoid simultaneous large blob allocations. Existing
	// upload handlers still enforce their own size/type limits and crop flows.
	for (const picked of result.files) {
		if (!acceptsFile(input.accept, picked.name, picked.mimeType || "")) {
			throw new Error(`Choose a file matching ${input.accept}.`);
		}
		if (picked.size > 150 * 1024 * 1024) throw new Error("Files must be 150 MB or smaller.");
		if (picked.blob) files.push(new File([picked.blob], picked.name, { type: picked.mimeType }));
		else if (picked.path || picked.webPath) files.push(await loadFile(picked.path || "", picked.name, picked.mimeType || "", picked.webPath));
		else throw new Error("Could not read the selected file. Please select it again.");
	}
	return files;
}

/**
 * One delegated listener covers every current and dynamically mounted upload
 * input (chat, descriptions, avatars, logos, reading room, payroll). It feeds
 * native Files into the same change handlers as the web picker.
 */
export function installNativeFileInputs(onError: (message: string) => void): () => void {
	if (!Capacitor.isNativePlatform()) return () => {};
	let busy = false;
	let disposed = false;
	const onClick = (event: MouseEvent) => {
		const input = event.composedPath().find((node) => node instanceof HTMLInputElement) as HTMLInputElement | undefined;
		if (!input || input.type !== "file" || input.disabled || event.defaultPrevented) return;
		event.preventDefault();
		if (busy) return;
		busy = true;
		void pickFiles(input).then((files) => {
			if (disposed || !input.isConnected || !files.length) return;
			const transfer = new DataTransfer();
			for (const file of files) transfer.items.add(file);
			input.files = transfer.files;
			input.dispatchEvent(new Event("change", { bubbles: true }));
		}).catch((error: unknown) => {
			if (!disposed && !isCancellation(error)) {
				onError(error instanceof Error ? error.message : (error as { message?: string })?.message || "Could not open the native picker.");
			}
		}).finally(() => { busy = false; });
	};
	document.addEventListener("click", onClick, true);
	return () => {
		disposed = true;
		document.removeEventListener("click", onClick, true);
	};
}
