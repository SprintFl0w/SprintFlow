/**
 * Small chat formatting helpers shared by ChatBox, StreamLobby and
 * ChatMessageBody (attachment chips + previews).
 */

/** Icon for staged/message attachment chips by preview kind. */
export function attachmentIcon(previewKind: string): string {
	switch (previewKind) {
		case "video":
			return "🎬";
		case "pdf":
			return "📕";
		case "audio":
			return "🎧";
		case "text":
			return "📝";
		default:
			return "📄";
	}
}

export function formatSize(bytes: number): string {
	if (!bytes) return "";
	if (bytes < 1024) return `${bytes} B`;
	if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
	return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
