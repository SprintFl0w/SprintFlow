/**
 * Stream icons — Phosphor everywhere (2026-11-21).
 *
 * Stream icons used to be picked from a 20-emoji pool and stored as raw
 * emoji in `stream.icon` (16-char column). Admin surfaces now ban emoji
 * chrome, so:
 *   - the pickers offer PHOSPHOR icon names (stored as "ph-<name>",
 *     fits the column)
 *   - every render site goes through `streamIconClass()`, which maps
 *     legacy stored emojis to their phosphor twin at render time
 *     (no data migration needed — stored emoji keep working)
 *
 * The mapping covers the picker pool plus the emojis observed in
 * multi-host instance data; anything unknown falls back to ph-hash.
 */

/** Picker pool — phosphor names (complete class form, ≤16 chars: the
 *  stream.icon column is String(16)). */
export const STREAM_ICON_CHOICES: string[] = [
	"ph-folder",
	"ph-rocket-launch",
	"ph-lightbulb",
	"ph-bug",
	"ph-books",
	"ph-gear-six",
	"ph-palette",
	"ph-chart-line-up",
	"ph-lock-simple",
	"ph-star",
	"ph-wrench",
	"ph-clipboard",
	"ph-target",
	"ph-briefcase",
	"ph-flask",
	"ph-plug",
	"ph-tree",
	"ph-binoculars",
	"ph-compass",
	"ph-chats-circle",
];

/** The default icon for new streams (stored in the column). */
export const STREAM_ICON_DEFAULT = "ph-folder";

/** Legacy stored emoji → phosphor name (without prefix). */
const EMOJI_TO_PH: Record<string, string> = {
	"📁": "folder",
	"🚀": "rocket-launch",
	"💡": "lightbulb",
	"🐞": "bug",
	"📚": "books",
	"⚙️": "gear-six",
	"⚙": "gear-six",
	"🎨": "palette",
	"📈": "chart-line-up",
	"🔒": "lock-simple",
	"⭐": "star",
	"🔨": "wrench",
	"📋": "clipboard-text",
	"🎯": "target",
	"💼": "briefcase",
	"🧪": "flask",
	"🛠️": "wrench",
	"🛠": "wrench",
	"🌱": "tree",
	"🔭": "binoculars",
	"🧭": "compass",
	"💬": "chats-circle",
	// observed in instance data beyond the picker pool
	"📞": "phone",
	"🐦": "bird",
	"✈️": "airplane",
	"✈": "airplane",
	"🔍": "magnifying-glass",
	"🎮": "game-controller",
	"🏆": "trophy",
	"🔧": "wrench",
	"📌": "map-pin",
	"🤖": "robot",
	"🧠": "brain",
	"❄️": "snowflake",
	"❄": "snowflake",
	"🌋": "fire",
	"🛰️": "broadcast",
	"🛰": "broadcast",
	"🌌": "planet",
	"⚡": "lightning",
	"🧊": "cube",
};

/**
 * CSS class for a stored stream icon: "ph-<name>" strings pass through,
 * legacy emojis map to their phosphor twin, empty → null (caller renders
 * initials), unknown emoji → generic hash.
 */
export function streamIconClass(icon: string | null | undefined): string | null {
	const value = (icon ?? "").trim();
	if (!value) return null;
	if (value.startsWith("ph")) return value.startsWith("ph-") ? value : `ph-${value}`;
	return `ph ph-${EMOJI_TO_PH[value] ?? "hash"}`;
}

/** The icon to show when none is stored — callers may prefer initials. */
export function streamIconFallbackClass(): string {
	return "ph ph-hash";
}
