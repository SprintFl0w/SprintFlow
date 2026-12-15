/**
 * message-grouping.svelte.ts — "Merge consecutive messages" (chat display
 * preference, Settings → Appearance).
 *
 * Three levels for consecutive chat lines from the SAME sender:
 *
 *   off      separate lines — every message keeps its full row; the
 *            avatar column is HIDDEN entirely (2026-12 user ask: the
 *            repeated icon read as noise — every line still carries its
 *            own name/timestamp header)
 *   merged   merge consecutive — the avatar shows on the FIRST line only
 *            and following lines sit closer together; every line keeps its
 *            own meta (name, timestamp, #shortid), actions and body
 *   inline   tight merge — like `merged`, plus the NAME also shows only on
 *            the first line of a run, and every line carries its own
 *            timestamp + #shortid inline at the END of the message
 *
 * DEFAULT is `inline` (user request 2026-10-31) — the feature stays
 * optional/changeable, but fresh profiles start on the tightest level.
 *
 * NOTHING structural changes at any level — ids/anchors, hover actions,
 * reactions and bodies stay per-line.
 *
 * Persisted under `sprintflow.ui.messageGrouping` (the same namespaced
 * localStorage as the other UI toggles). Legacy boolean values from the
 * first release keep their explicit meaning ("1" → merged, "0" → off);
 * users who never chose anything land on the new default.
 * A run breaks at a date divider, a Sprinty session header, a collapsed
 * call-announce row, or any other sender — enforced in ChatMessageList,
 * which owns the rendered-row sequence.
 */
import { uiPrefGet, uiPrefSet } from "$lib/utils/ui-prefs";

const KEY = "messageGrouping";

export const MESSAGE_GROUPING_MODES = ["off", "merged", "inline"] as const;
export type MessageGroupingMode = (typeof MESSAGE_GROUPING_MODES)[number];

export const DEFAULT_MESSAGE_GROUPING: MessageGroupingMode = "inline";

function normalizeMode(raw: string): MessageGroupingMode {
	// Legacy boolean values from the first release keep their explicit
	// meaning — only NEVER-SET profiles move to the new default.
	if (raw === "1") return "merged";
	if (raw === "0") return "off";
	return (MESSAGE_GROUPING_MODES as readonly string[]).includes(raw)
		? (raw as MessageGroupingMode)
		: DEFAULT_MESSAGE_GROUPING;
}

/** Reactive holder (mutate `.mode`, never reassign the export). */
export const messageGrouping = $state<{ mode: MessageGroupingMode }>({
	mode: DEFAULT_MESSAGE_GROUPING,
});

if (typeof window !== "undefined") {
	messageGrouping.mode = normalizeMode(uiPrefGet(KEY, DEFAULT_MESSAGE_GROUPING));
}

/** Persist + publish in one call (Settings selector). */
export function setMessageGrouping(mode: MessageGroupingMode): void {
	messageGrouping.mode = mode;
	uiPrefSet(KEY, mode);
}
