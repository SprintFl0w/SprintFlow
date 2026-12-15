/**
 * Static settings-dialog option data — fonts + the theme catalog.
 * Extracted from SettingsDialog.svelte (pure data, keeps the dialog slim).
 */
import type { AppFont, Theme } from "$lib/services/theme";

export interface FontOption {
	value: AppFont;
	label: string;
	stack: string;
	note: string;
}

// Order mirrors the product requests: Space Mono, JetBrains Mono,
// Plex Mono (default), DM Mono — then the 2026-10-15 additions
// (Oxygen Mono, Iosevka Mono).
export { AMBIENT_RENDERER_OPTIONS as ambientRendererOptions } from "$lib/services/ambient-renderer.svelte";
export type { AmbientRendererSetting } from "$lib/services/ambient-renderer.svelte";

export const fontOptions: FontOption[] = [
	{ value: "space-mono", label: "Space Mono", stack: '"Space Mono", ui-monospace, monospace', note: "400 · 700 — the retro original" },
	{ value: "jetbrains-mono", label: "JetBrains Mono", stack: '"JetBrains Mono", ui-monospace, monospace', note: "300–800 — tallest x-height" },
	{ value: "plex-mono", label: "Plex Mono", stack: '"IBM Plex Mono", ui-monospace, monospace', note: "300–700 — default" },
	{ value: "dm-mono", label: "DM Mono", stack: '"DM Mono", ui-monospace, monospace', note: "300–500 — softest curves" },
	{ value: "oxygen-mono", label: "Oxygen Mono", stack: '"Oxygen Mono", ui-monospace, monospace', note: "400 — the family's only cut; wide and airy" },
	{ value: "iosevka-mono", label: "Iosevka Mono", stack: '"Iosevka", "Iosevka Mono", ui-monospace, monospace', note: "100–900 + italics — the narrow half-width grid" },
];

export interface ThemeOption {
	value: Theme;
	label: string;
	description: string;
	colors: {
		bg: string;
		bgElevated: string;
		bgSurface: string;
		bgHighlight: string;
		textPrimary: string;
		textSecondary: string;
		accent: string;
		accentHover: string;
	};
}

export const themeOptions: ThemeOption[] = [
	// Classic Themes
	{
		value: "linear",
		label: "Linear Dark",
		description: "Deep indigo base with purple accents. Sleek and modern.",
		colors: {
			bg: "#0E0E12",
			bgElevated: "#1A1A23",
			bgSurface: "#13131A",
			bgHighlight: "#22222D",
			textPrimary: "#F0F0F3",
			textSecondary: "#8B8FA3",
			accent: "#6E56CF",
			accentHover: "#7B65E0",
		},
	},
	{
		value: "sprintflow",
		label: "SprintFlow",
		description: "SprintFlow's own steel-blue tones with cyan accents. Calm and focused.",
		colors: {
			bg: "#2b333f",
			bgElevated: "#3f4958",
			bgSurface: "#36404f",
			bgHighlight: "#4a5463",
			textPrimary: "#fff",
			textSecondary: "#c9d1d9",
			accent: "#5fb3d6",
			accentHover: "#7ec3e3",
		},
	},
	{
		value: "github-dark",
		label: "GitHub Dark",
		description:
			"Blue-gray palette with light blue accents. Familiar and clean.",
		colors: {
			bg: "#161b22",
			bgElevated: "#2d333b",
			bgSurface: "#21262d",
			bgHighlight: "#363d47",
			textPrimary: "#f0f6fc",
			textSecondary: "#c9d1d9",
			accent: "#58a6ff",
			accentHover: "#79b8ff",
		},
	},
	{
		value: "one-dark",
		label: "One Dark (Atom)",
		description: "Neutral slate with purple accents. Editor-perfect contrast.",
		colors: {
			bg: "#282c34",
			bgElevated: "#383d47",
			bgSurface: "#30353f",
			bgHighlight: "#3f4551",
			textPrimary: "#abb2bf",
			textSecondary: "#828997",
			accent: "#c678dd",
			accentHover: "#d490e8",
		},
	},
	{
		value: "zenburn",
		label: "Zenburn",
		description: "Warm olive-green tones with soft green accents. Low-stray.",
		colors: {
			bg: "#3f3f3f",
			bgElevated: "#545454",
			bgSurface: "#4a4a4a",
			bgHighlight: "#5e5e5e",
			textPrimary: "#dcdccc",
			textSecondary: "#bcbd88",
			accent: "#7f9f7f",
			accentHover: "#93b393",
		},
	},
	// Dark & Vibrant Themes
	{
		value: "dracula",
		label: "Dracula",
		description: "Purple/pink neon accents on dark background. Bold and vivid.",
		colors: {
			bg: "#282a36",
			bgElevated: "#6272a4",
			bgSurface: "#44475a",
			bgHighlight: "#6272a4",
			textPrimary: "#f8f8f2",
			textSecondary: "#bfbfbf",
			accent: "#ff79c6",
			accentHover: "#ff92d0",
		},
	},
	{
		value: "nord",
		label: "Nord",
		description: "Cool blue-gray palette with soft contrast. Arctic serenity.",
		colors: {
			bg: "#3b4252",
			bgElevated: "#4c566a",
			bgSurface: "#434c5e",
			bgHighlight: "#4c566a",
			textPrimary: "#d8dee9",
			textSecondary: "#c7cdd8",
			accent: "#88c0d0",
			accentHover: "#8fbcbb",
		},
	},
	{
		value: "catppuccin-mocha",
		label: "Catppuccin Mocha",
		description: "Warm pastel colors on dark background. Soft and delightful.",
		colors: {
			bg: "#181825",
			bgElevated: "#45475a",
			bgSurface: "#313244",
			bgHighlight: "#45475a",
			textPrimary: "#cdd6f4",
			textSecondary: "#a6adc8",
			accent: "#f5c2e7",
			accentHover: "#f5c2e7",
		},
	},
	{
		value: "tokyo-night",
		label: "Tokyo Night",
		description: "Deep purple/blue with vibrant accents. Cyberpunk elegance.",
		colors: {
			bg: "#16161e",
			bgElevated: "#2d324e",
			bgSurface: "#24283b",
			bgHighlight: "#2d324e",
			textPrimary: "#c0caf5",
			textSecondary: "#a9b1d6",
			accent: "#7aa2f7",
			accentHover: "#7aa2f7",
		},
	},
	{
		value: "monokai-pro",
		label: "Monokai Pro",
		description: "High contrast with vibrant orange accents. Classic power.",
		colors: {
			bg: "#1e1f1c",
			bgElevated: "#4e4e42",
			bgSurface: "#3e3d32",
			bgHighlight: "#4e4e42",
			textPrimary: "#f8f8f2",
			textSecondary: "#d6d6d6",
			accent: "#fd971f",
			accentHover: "#fca028",
		},
	},
	// Glow & Neon Themes
	{
		value: "neon-cyberpunk",
		label: "Neon Cyberpunk",
		description: "Glowing neon colors with cyberpunk aesthetics. Striking and bold.",
		colors: {
			bg: "#12121a",
			bgElevated: "#242432",
			bgSurface: "#1a1a24",
			bgHighlight: "#2a2a3a",
			textPrimary: "#ffffff",
			textSecondary: "#e0e0e0",
			accent: "#00f3ff",
			accentHover: "#00ffff",
		},
	},
	{
		value: "neon-pirate",
		label: "Neon Pirate ⚡",
		description: "Rebellious multi-color neon with advanced glow effects. Pure pirate energy!",
		colors: {
			bg: "#0a0a12",
			bgElevated: "#151525",
			bgSurface: "#0f0f1a",
			bgHighlight: "#1a1a30",
			textPrimary: "#ffffff",
			textSecondary: "#e0e0f0",
			accent: "#00f3ff",
			accentHover: "#00ffff",
		},
	},
	// Obsidian Themes
	{
		value: "obsidian-dark",
		label: "Obsidian Dark",
		description: "Obsidian Technologies brand colors - Red and Blue with subtle glows.",
		colors: {
			bg: "#121212",
			bgElevated: "#2d2d2d",
			bgSurface: "#1e1e1e",
			bgHighlight: "#333333",
			textPrimary: "#ffffff",
			textSecondary: "#b0b0b0",
			accent: "#e53935",
			accentHover: "#d32f2f",
		},
	},
	{
		value: "obsidian-vibrant",
		label: "Obsidian Vibrant",
		description: "Bold Obsidian brand with intense glows and vibrant effects.",
		colors: {
			bg: "#0a0a0a",
			bgElevated: "#2a2a2a",
			bgSurface: "#1e1e1e",
			bgHighlight: "#333333",
			textPrimary: "#ffffff",
			textSecondary: "#c0c0c0",
			accent: "#e53935",
			accentHover: "#ff5252",
		},
	},
	{
		value: "obsidian-blue",
		label: "Obsidian Blue",
		description: "Blue-primary variant with cyan accents. Cool tech aesthetic.",
		colors: {
			bg: "#0a0a0f",
			bgElevated: "#232a3d",
			bgSurface: "#1a1f2e",
			bgHighlight: "#2d354a",
			textPrimary: "#ffffff",
			textSecondary: "#c0c8d8",
			accent: "#2962ff",
			accentHover: "#537bff",
		},
	},
	{
		value: "obsidian-dual",
		label: "Obsidian Dual",
		description: "Perfectly balanced Red & Blue with purple blend. Equal intensity.",
		colors: {
			bg: "#0a0a0a",
			bgElevated: "#2a2a2a",
			bgSurface: "#1e1e1e",
			bgHighlight: "#333333",
			textPrimary: "#ffffff",
			textSecondary: "#c0c0c0",
			accent: "#e53935",
			accentHover: "#2962ff",
		},
	},
	// Frost & Glass themes
	{
		value: "sprintflow-frost",
		label: "SprintFlow Frost ❄️",
		description: "Vanilla glass frost over the classic steel-blue palette. No animations.",
		colors: {
			bg: "#232932",
			bgElevated: "rgba(54, 63, 76, 0.85)",
			bgSurface: "rgba(43, 51, 63, 0.8)",
			bgHighlight: "rgba(74, 84, 99, 0.75)",
			textPrimary: "#ffffff",
			textSecondary: "#c9d1d9",
			accent: "#5fb3d6",
			accentHover: "#7ec3e3",
		},
	},
	{
		value: "aurora-frost",
		label: "Aurora Frost 🧊",
		description: "Apple-style frost glass over a living canvas lava lamp of neon aurora blobs.",
		colors: {
			bg: "#050a16",
			bgElevated: "rgba(16, 24, 44, 0.6)",
			bgSurface: "rgba(10, 16, 30, 0.55)",
			bgHighlight: "rgba(30, 42, 68, 0.55)",
			textPrimary: "#f2f6ff",
			textSecondary: "#a9b6d9",
			accent: "#38bdf8",
			accentHover: "#8b5cf6",
		},
	},
	{
		value: "obsidian-hex",
		label: "Obsidian Hex ⬡",
		description: "Brand hexagons floating and connecting over dark glass frost. Red & blue.",
		colors: {
			bg: "#0c0c11",
			bgElevated: "rgba(28, 28, 36, 0.85)",
			bgSurface: "rgba(22, 22, 29, 0.8)",
			bgHighlight: "rgba(40, 40, 50, 0.75)",
			textPrimary: "#ffffff",
			textSecondary: "#c3c6cf",
			accent: "#e53935",
			accentHover: "#1e88e5",
		},
	},
	{
		value: "lava-lamp",
		label: "Lava Lamp 🌋",
		description: "True gooey lava blobs in frosted glass. Hot wax over deep violet liquid.",
		colors: {
			bg: "#12041f",
			bgElevated: "rgba(40, 14, 62, 0.85)",
			bgSurface: "rgba(32, 10, 52, 0.8)",
			bgHighlight: "rgba(56, 20, 84, 0.75)",
			textPrimary: "#fdf6ff",
			textSecondary: "#d4c2e8",
			accent: "#ff6b35",
			accentHover: "#ff2e63",
		},
	},
	{
		value: "nebula",
		label: "Nebula Orbit 🛰",
		description: "Orbital neural links — glowing nodes, data pulses and orbiting satellites over navy frost.",
		colors: {
			bg: "#050810",
			bgElevated: "rgba(15, 24, 44, 0.85)",
			bgSurface: "rgba(11, 18, 34, 0.8)",
			bgHighlight: "rgba(24, 36, 62, 0.75)",
			textPrimary: "#eff6ff",
			textSecondary: "#bfdbfe",
			accent: "#3b82f6",
			accentHover: "#38bdf8",
		},
	},
	{
		value: "obsidian-glass",
		label: "Obsidian Glass ⬡",
		description: "Obsidian brand red & blue over dark glass frost. No animations.",
		colors: {
			bg: "#0c0c11",
			bgElevated: "rgba(28, 28, 36, 0.85)",
			bgSurface: "rgba(22, 22, 29, 0.8)",
			bgHighlight: "rgba(40, 40, 50, 0.75)",
			textPrimary: "#ffffff",
			textSecondary: "#c3c6cf",
			accent: "#e53935",
			accentHover: "#1e88e5",
		},
	},
	{
		value: "nebula-glass",
		label: "Nebula Glass 🛰",
		description: "Nebula blues over deep navy glass frost. No animations.",
		colors: {
			bg: "#050810",
			bgElevated: "rgba(15, 24, 44, 0.85)",
			bgSurface: "rgba(11, 18, 34, 0.8)",
			bgHighlight: "rgba(24, 36, 62, 0.75)",
			textPrimary: "#eff6ff",
			textSecondary: "#bfdbfe",
			accent: "#3b82f6",
			accentHover: "#38bdf8",
		},
	},
	{
		value: "star-field",
		label: "Star Field 🌌",
		description: "Drifting, twinkling stars around a central black hole with a smooth swirling accretion disk.",
		colors: {
			bg: "#020308",
			bgElevated: "rgba(12, 18, 38, 0.85)",
			bgSurface: "rgba(7, 11, 26, 0.8)",
			bgHighlight: "rgba(22, 30, 56, 0.75)",
			textPrimary: "#eef2ff",
			textSecondary: "#a5b0d6",
			accent: "#8ab8ff",
			accentHover: "#8b5cf6",
		},
	},
	{
		value: "sprintflow-flow",
		label: "SprintFlow Flow ⚡",
		description: "Neon liquid streaming through the brand's S-shaped tron trench. Blue head, red tail.",
		colors: {
			bg: "#05070d",
			bgElevated: "rgba(17, 24, 40, 0.85)",
			bgSurface: "rgba(12, 17, 30, 0.8)",
			bgHighlight: "rgba(26, 35, 58, 0.75)",
			textPrimary: "#f0f4ff",
			textSecondary: "#a8b4d4",
			accent: "#4f8df7",
			accentHover: "#ff2e4d",
		},
	},
	{
		value: "spice-flow",
		label: "Spice Flow 🌑",
		description: "The spice must flow — a black eclipse in a hot amber ring while melange dust drifts on the wind.",
		colors: {
			bg: "#060302",
			bgElevated: "rgba(24, 13, 7, 0.85)",
			bgSurface: "rgba(16, 9, 5, 0.8)",
			bgHighlight: "rgba(36, 20, 10, 0.75)",
			textPrimary: "#fdf3e3",
			textSecondary: "#d4b896",
			accent: "#ffa94d",
			accentHover: "#ff7a1a",
		},
	},
	{
		value: "ion-stream",
		label: "Ion Stream ⚛️",
		description: "Rivers of ionized plasma — cyan, indigo and violet streams with traveling ion packets over deep-space frost.",
		colors: {
			bg: "#04060f",
			bgElevated: "rgba(16, 24, 48, 0.85)",
			bgSurface: "rgba(10, 16, 34, 0.8)",
			bgHighlight: "rgba(24, 34, 62, 0.75)",
			textPrimary: "#ecf8ff",
			textSecondary: "#a3bcd8",
			accent: "#38bdf8",
			accentHover: "#22d3ee",
		},
	},
	{
		value: "cherenkov-pond",
		label: "Cherenkov Pond ☢️",
		description: "The reactor cooling pool at night — electric-blue Cherenkov glow under expanding ripples, mist over deep water.",
		colors: {
			bg: "#020610",
			bgElevated: "rgba(12, 22, 44, 0.85)",
			bgSurface: "rgba(7, 13, 28, 0.8)",
			bgHighlight: "rgba(18, 30, 56, 0.75)",
			textPrimary: "#e8f4ff",
			textSecondary: "#9fb8d0",
			accent: "#2ea8ff",
			accentHover: "#0090ff",
		},
	},
	{
		value: "photon-duality",
		label: "Photon Duality ✨",
		description: "Wave-particle duality — yellow and blue photons collapsing to points and swelling into standing-wave packets over the dark.",
		colors: {
			bg: "#07060c",
			bgElevated: "rgba(22, 20, 32, 0.85)",
			bgSurface: "rgba(14, 13, 22, 0.8)",
			bgHighlight: "rgba(30, 27, 42, 0.75)",
			textPrimary: "#f5f2ea",
			textSecondary: "#b9c0cf",
			accent: "#ffd65a",
			accentHover: "#60a5fa",
		},
	},
	{
		value: "cherenkov-grid",
		label: "Obsidian Cherenkov ⬡",
		description: "The reactor pool in brand colors — red ripple structure radiating from a blue hot core, red/blue mist over the dark.",
		colors: {
			bg: "#08060c",
			bgElevated: "rgba(22, 18, 32, 0.85)",
			bgSurface: "rgba(14, 12, 20, 0.8)",
			bgHighlight: "rgba(30, 25, 42, 0.75)",
			textPrimary: "#ffffff",
			textSecondary: "#c0c0c0",
			accent: "#e53935",
			accentHover: "#1e88e5",
		},
	},
	{
		value: "photon-duality-grid",
		label: "Obsidian Duality ⬡",
		description: "Wave-particle duality in brand colors — red and blue photons collapsing to points and swelling into wave packets.",
		colors: {
			bg: "#08070d",
			bgElevated: "rgba(22, 20, 32, 0.85)",
			bgSurface: "rgba(14, 13, 20, 0.8)",
			bgHighlight: "rgba(30, 27, 42, 0.75)",
			textPrimary: "#ffffff",
			textSecondary: "#c0c0c0",
			accent: "#e53935",
			accentHover: "#1e88e5",
		},
	},
	// Sky & Atmosphere — the sky itself is the scene
	{
		value: "eventide",
		label: "Eventide 🌅",
		description:
			"The sky is the scene — a slow dawn→noon→dusk→night cycle with a sun and moon on their arcs, twinkling stars at night and drifting clouds.",
		colors: {
			bg: "#0a1024",
			bgElevated: "rgba(20, 26, 48, 0.85)",
			bgSurface: "rgba(14, 19, 38, 0.8)",
			bgHighlight: "rgba(28, 34, 62, 0.75)",
			textPrimary: "#f2f5ff",
			textSecondary: "#aab3d4",
			accent: "#ffb27a",
			accentHover: "#8ab8ff",
		},
	},
	// SciFi themes — neutral names, deep-space scenes
	{
		value: "void-tempest",
		label: "Void Tempest 🌀",
		description: "A turbulent vortex storm of raw magenta and violet energy swirling around a dark maw.",
		colors: {
			bg: "#0a0112",
			bgElevated: "rgba(34, 10, 54, 0.85)",
			bgSurface: "rgba(24, 6, 40, 0.8)",
			bgHighlight: "rgba(46, 16, 70, 0.75)",
			textPrimary: "#f3e8ff",
			textSecondary: "#cda8e8",
			accent: "#e040fb",
			accentHover: "#f068ff",
		},
	},
	{
		value: "astral-beacon",
		label: "Astral Beacon 🌟",
		description: "A colossal column of golden light rises from the base, ripples of will expanding outward.",
		colors: {
			bg: "#0a0803",
			bgElevated: "rgba(36, 28, 12, 0.85)",
			bgSurface: "rgba(26, 20, 9, 0.8)",
			bgHighlight: "rgba(48, 38, 17, 0.75)",
			textPrimary: "#fdf3d8",
			textSecondary: "#d8c48e",
			accent: "#d4af37",
			accentHover: "#ecc45c",
		},
	},
	// PixiJS Travel themes — rendered by the PixiJS engine (slow journeys)
	{
		value: "universe-travel",
		label: "Universe Travel 🚀",
		description:
			"Slow starflight through layered parallax starfields under violet/magenta/cyan nebula glows — the pixijs.com hero, at background pace.",
		colors: {
			bg: "#030414",
			bgElevated: "rgba(14, 17, 40, 0.85)",
			bgSurface: "rgba(8, 10, 28, 0.8)",
			bgHighlight: "rgba(24, 28, 60, 0.75)",
			textPrimary: "#f0f2ff",
			textSecondary: "#a8add6",
			accent: "#a78bfa",
			accentHover: "#e040fb",
		},
	},
	{
		value: "alien-clouds",
		label: "Alien Clouds 👽",
		description:
			"Dark alien nebula travel — cloud masses drifting past, bioluminescent spore motes and faint glowing wisps in the abyss.",
		colors: {
			bg: "#020705",
			bgElevated: "rgba(8, 26, 21, 0.85)",
			bgSurface: "rgba(5, 18, 14, 0.8)",
			bgHighlight: "rgba(12, 36, 30, 0.75)",
			textPrimary: "#eafff5",
			textSecondary: "#9fc9b8",
			accent: "#4ade9d",
			accentHover: "#7dffb8",
		},
	},
	// Water & Fluid — light through liquid
	{
		value: "sunlit-shallows",
		label: "Sunlit Shallows 🌊",
		description:
			"Caustics on a pool floor — two octaves of refracted wave nets over a sandy-to-deep gradient, a drifting light column and suspended particulate.",
		colors: {
			bg: "#07222e",
			bgElevated: "rgba(13, 46, 58, 0.85)",
			bgSurface: "rgba(10, 36, 47, 0.8)",
			bgHighlight: "rgba(18, 58, 72, 0.75)",
			textPrimary: "#eefaff",
			textSecondary: "#9dc4d0",
			accent: "#7de3f4",
			accentHover: "#b8f3ff",
		},
	},
	// Particles & Motion — the motes are the story
	{
		value: "firefly-hollow",
		label: "Firefly Hollow 🪰",
		description:
			"A forest night where the only light is the fireflies — each drifts slowly and flashes on its own cycle, warm chartreuse over deep green black.",
		colors: {
			bg: "#050d08",
			bgElevated: "rgba(11, 26, 18, 0.85)",
			bgSurface: "rgba(8, 20, 14, 0.8)",
			bgHighlight: "rgba(15, 34, 24, 0.75)",
			textPrimary: "#f0fff0",
			textSecondary: "#a3c4a8",
			accent: "#d8ff9e",
			accentHover: "#ffe082",
		},
	},
	// Geometry & Calm Abstraction — symmetry as the scene
	{
		value: "kaleido-drift",
		label: "Kaleido Drift 🪞",
		description:
			"A slow mirror kaleidoscope — eight folded sectors, three soft petals orbiting through them, one revolution in about three and a half minutes.",
		colors: {
			bg: "#0a0710",
			bgElevated: "rgba(20, 12, 32, 0.85)",
			bgSurface: "rgba(16, 9, 26, 0.8)",
			bgHighlight: "rgba(28, 18, 44, 0.75)",
			textPrimary: "#f8f2ff",
			textSecondary: "#bfa8d6",
			accent: "#c084fc",
			accentHover: "#f0abfc",
		},
	},
	// Minimal UI Ambience — the gradient is the scene
	{
		value: "silk-mesh",
		label: "Silk Mesh 🪟",
		description:
			"The Stripe/Linear hero — pastel color anchors drifting on a deep dusk ground, blended into one smooth silk field by inverse-distance weighting.",
		colors: {
			bg: "#0c0a16",
			bgElevated: "rgba(20, 17, 34, 0.85)",
			bgSurface: "rgba(16, 13, 28, 0.8)",
			bgHighlight: "rgba(28, 24, 46, 0.75)",
			textPrimary: "#f8f5ff",
			textSecondary: "#b8aed0",
			accent: "#9c8af5",
			accentHover: "#d674c2",
		},
	},
	// Urban / Indoor — the window pane is the scene
	{
		value: "rainfall-glass",
		label: "Rainfall Glass 🌧",
		description:
			"A window pane in a neon night — droplets refract the blurred city behind them, drops trail down the glass, bokeh lights drift behind.",
		colors: {
			bg: "#0a0c15",
			bgElevated: "rgba(17, 19, 31, 0.85)",
			bgSurface: "rgba(13, 15, 25, 0.8)",
			bgHighlight: "rgba(22, 25, 40, 0.75)",
			textPrimary: "#f0f4ff",
			textSecondary: "#a8b2cc",
			accent: "#ff5f9e",
			accentHover: "#39d8ff",
		},
	},
	// Organic / Natural — the deep is the scene
	{
		value: "abyssal-glow",
		label: "Abyssal Glow 🪼",
		description:
			"Bioluminescence underwater — a depth gradient from surface teal to abyssal black, god-rays sweeping down, breathing jellyfish glows and pulsing plankton.",
		colors: {
			bg: "#030a12",
			bgElevated: "rgba(7, 22, 30, 0.85)",
			bgSurface: "rgba(5, 17, 24, 0.8)",
			bgHighlight: "rgba(10, 30, 40, 0.75)",
			textPrimary: "#eeffff",
			textSecondary: "#9cc4c4",
			accent: "#7dffc4",
			accentHover: "#a8ff9e",
		},
	},
	// Light & Bright — 2026-10-28 paper-white set (themes/light.css).
	// Contrast-audited: text ≥ 4.5:1, accents/statuses ≥ 4:1 on every
	// surface; the first three invert dark themes from this catalog.
	{
		value: "sprintflow-light",
		label: "SprintFlow Light ☀️",
		description:
			"The default steel-blue SprintFlow palette poured onto paper — same calm identity, daylight legibility.",
		colors: {
			bg: "#eef2f7",
			bgElevated: "#ffffff",
			bgSurface: "#fafbfd",
			bgHighlight: "#e9eef4",
			textPrimary: "#1f2a36",
			textSecondary: "#46586a",
			accent: "#1c72a6",
			accentHover: "#155f8d",
		},
	},
	{
		value: "github-light",
		label: "GitHub Light",
		description:
			"GitHub's official light palette — white canvas on #f6f8fa, #0969da links, the familiar daytime look.",
		colors: {
			bg: "#f6f8fa",
			bgElevated: "#ffffff",
			bgSurface: "#ffffff",
			bgHighlight: "#eaeef2",
			textPrimary: "#1f2328",
			textSecondary: "#57606a",
			accent: "#0969da",
			accentHover: "#0757b4",
		},
	},
	{
		value: "catppuccin-latte",
		label: "Catppuccin Latte ☕",
		description:
			"Catppuccin's official light flavor — soft latte surfaces, blue/mauve accents, pastel but readable.",
		colors: {
			bg: "#e0e4ec",
			bgElevated: "#f9fafc",
			bgSurface: "#eff1f5",
			bgHighlight: "#e4e7ee",
			textPrimary: "#424561",
			textSecondary: "#585b73",
			accent: "#1a5ce0",
			accentHover: "#0f4fc4",
		},
	},
	{
		value: "solarized-light",
		label: "Solarized Light 🌤",
		description:
			"The classic eye-friendly scheme — warm cream paper, de-saturated ink, the canonical Solarized blue.",
		colors: {
			bg: "#f2ebd8",
			bgElevated: "#fffdf4",
			bgSurface: "#fdf6e3",
			bgHighlight: "#eee8d5",
			textPrimary: "#073642",
			textSecondary: "#4d5f66",
			accent: "#1a6f9e",
			accentHover: "#155d84",
		},
	},
	{
		value: "paper-ink",
		label: "Paper & Ink 📜",
		description:
			"An e-reader for your tracker — unbleached paper, near-black fountain ink, one restrained pen-blue accent.",
		colors: {
			bg: "#f0eada",
			bgElevated: "#fdfaf3",
			bgSurface: "#f9f5ec",
			bgHighlight: "#ede5d2",
			textPrimary: "#29241b",
			textSecondary: "#55503f",
			accent: "#31577f",
			accentHover: "#274c6f",
		},
	},
	{
		value: "dawn-mist",
		label: "Dawn Mist 🌫",
		description:
			"First light through grey-lavender haze — cool desaturated neutrals with a periwinkle accent. Linear's calm, in daylight.",
		colors: {
			bg: "#f0f1f7",
			bgElevated: "#ffffff",
			bgSurface: "#f8f9fd",
			bgHighlight: "#ebeef6",
			textPrimary: "#232637",
			textSecondary: "#525770",
			accent: "#4f54c4",
			accentHover: "#3d42a8",
		},
	},
	{
		value: "matcha-cream",
		label: "Matcha Cream 🍵",
		description:
			"A whisper of green in the paper — sage surfaces, forest ink, the classic eye-comfort green cast done tastefully.",
		colors: {
			bg: "#ebefe4",
			bgElevated: "#fcfdf8",
			bgSurface: "#f6f8f0",
			bgHighlight: "#e8ecdd",
			textPrimary: "#26301f",
			textSecondary: "#4f5c44",
			accent: "#33703f",
			accentHover: "#2a5c36",
		},
	},
	{
		value: "sakura-bloom",
		label: "Sakura Bloom 🌸",
		description:
			"Pale rose paper, plum ink, raspberry accents — warm and soft without ever becoming pastel soup.",
		colors: {
			bg: "#f7eef0",
			bgElevated: "#fffdfd",
			bgSurface: "#fdf7f8",
			bgHighlight: "#f2e4e7",
			textPrimary: "#3a2530",
			textSecondary: "#68505c",
			accent: "#b03a60",
			accentHover: "#9c3354",
		},
	},
];
