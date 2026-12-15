/**
 * name-colors.svelte.ts — "Sender name colors" (chat display preference,
 * Settings → Appearance → Name colors).
 *
 * Three modes for how chat names are painted (both chat surfaces —
 * ChatBox and the stream lobby — plus the flat single-line rows):
 *
 *   multi    (default — the current look) every name gets its own
 *            deterministic per-id hue (the avatar-chip hash, light
 *            variant readable as text); YOUR name stays the accent —
 *            consistent everywhere.
 *   duotone  exactly two colors — YOUR name stays the bright accent,
 *            everyone else shares ONE muted color.
 *   single   one color for everyone (the theme's default name color);
 *            YOUR name is BOLD to stand out instead.
 *
 * Bots keep their muted demotion in every mode (never hued).
 *
 * Persisted under `sprintflow.ui.nameColors` (the same namespaced
 * localStorage as the other UI toggles). Consumers: ChatMessageMeta
 * (full/header variants), LobbyFeed meta rows and buildFlatLeadingMeta
 * (the injected single-line meta) — all route through senderNameStyle,
 * so the mode applies atomically across surfaces.
 */
import { uiPrefGet, uiPrefSet } from "$lib/utils/ui-prefs";
import { hueFromId } from "$lib/utils/identity";

const KEY = "nameColors";

export const NAME_COLOR_MODES = ["multi", "duotone", "single"] as const;
export type NameColorMode = (typeof NAME_COLOR_MODES)[number];

export const DEFAULT_NAME_COLORS: NameColorMode = "multi";

function normalizeMode(raw: string): NameColorMode {
	return (NAME_COLOR_MODES as readonly string[]).includes(raw)
		? (raw as NameColorMode)
		: DEFAULT_NAME_COLORS;
}

/** Reactive holder (mutate `.mode`, never reassign the export). */
export const nameColors = $state<{ mode: NameColorMode }>({
	mode: DEFAULT_NAME_COLORS,
});

if (typeof window !== "undefined") {
	nameColors.mode = normalizeMode(uiPrefGet(KEY, DEFAULT_NAME_COLORS));
}

/** Persist + publish in one call (Settings selector). */
export function setNameColorMode(mode: NameColorMode): void {
	nameColors.mode = mode;
	uiPrefSet(KEY, mode);
}

/**
 * ONE home for the sender-name inline style — every name-rendering site
 * (ChatMessageMeta variants, LobbyFeed rows, buildFlatLeadingMeta) calls
 * this so the preference lands everywhere at once.
 *
 * Returns an inline style string, or undefined to leave the element to
 * its classes (`.own-sender` accent / `.bot-name` muted).
 */
export function senderNameStyle(
	senderId: string | null | undefined,
	isOwn: boolean,
	isBot = false,
): string | undefined {
	if (isBot) return undefined; // .bot-name keeps its demotion in every mode
	const mode = nameColors.mode;
	if (mode === "single") {
		// One color for all — the theme's default name color. Self stands
		// out by WEIGHT only; the explicit color beats the .own-sender
		// accent class (inline style wins over the class rule).
		return isOwn ? "font-weight: 700; color: var(--text-primary);" : undefined;
	}
	if (mode === "duotone") {
		// Two colors: self stays bright (the .own-sender accent class),
		// everyone else shares ONE muted color.
		return isOwn ? undefined : "color: var(--text-secondary);";
	}
	// multi (default): everyone else carries their deterministic per-id
	// hue; self rides the .own-sender accent (consistent by definition).
	return isOwn || !senderId
		? undefined
		: `color: hsl(${hueFromId(senderId)} 65% 70%);`;
}
