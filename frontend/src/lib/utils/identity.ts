/**
 * identity.ts — the ONE source of truth for rendering a person's identity
 * text and chip color (initials, display names, deterministic colors).
 *
 * The pre-dedup codebase had 5 divergent initials algorithms and 7
 * divergent hash-color palettes — some keyed by user id, some by name, so
 * the same person rendered different colors on different screens. Every
 * surface routes through these helpers now (UserAvatar consumes
 * `avatarColor`/`initialsOf` internally via its `colorKey` prop).
 */

/**
 * Deterministic chip color for a stable key — a unique hue per UUID
 * (`hsl(H 58% 38%)`, white initials read on it), the SAME formula the
 * stream icon tiles use so people and projects share one color language.
 * Key by USER ID (stable across renames); surfaces without ids may key by
 * name — just pick ONE per surface so a person stays consistent within it.
 */
export function avatarColor(key: string | null | undefined): string {
	return `hsl(${hueFromId(key)} 58% 38%)`;
}

/**
 * Deterministic HUE (0-359) for a stable entity id — streams, topics, DMs.
 * Every "unique color per project/thread" surface routes through this so
 * the same entity renders the same color everywhere (rail chip, sidebar
 * icon, stream header badge). The algorithm matches the pre-dedup sidebar
 * hash so existing rail colors stay stable across deploys.
 */
export function hueFromId(id: string | null | undefined): number {
	if (!id) return 220; // neutral blue fallback
	let h = 0;
	for (let i = 0; i < id.length; i++) {
		h = (h * 31 + id.charCodeAt(i)) >>> 0;
	}
	return h % 360;
}

/** Inline style setting `--chip-h` for hue-based CSS
 *  (`background: hsl(var(--chip-h, 220) ...)` consumers). */
export function hueStyle(id: string | null | undefined): string {
	return `--chip-h: ${hueFromId(id)};`;
}

/**
 * Initials chip text: word initials ("Ada Lovelace" → "AL"), the first
 * character otherwise, "?" when there is nothing to render.
 */
export function initialsOf(name?: string | null, email?: string | null): string {
	const source = (name || email || "").trim();
	if (!source) return "?";
	const words = source.split(/\s+/).filter(Boolean);
	if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
	return source.slice(0, 1).toUpperCase();
}

/** The shared fallback rule: profile name, else email, else "Unknown". */
export function displayName(name?: string | null, email?: string | null): string {
	return name || email || "Unknown";
}

/** Display name for an id via a user lookup map (the TaskCard/TaskFullView/
    TopicHeader triplet, now single-sourced). */
export function displayNameFromId(
	id: string | null | undefined,
	byId: Map<string, { name?: string | null }>,
): string {
	if (!id) return "Unknown";
	return byId.get(id)?.name || "Unknown";
}
