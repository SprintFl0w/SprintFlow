/**
 * Theme management service for SprintFlow.
 *
 * Themes:
 *  Classic: Linear, SprintFlow (formerly "Zulip" — renamed, it shares
 *  nothing with Zulip the product), GitHub Dark, One Dark, Zenburn,
 *  Dracula, Nord, Catppuccin Mocha, Tokyo Night, Monokai Pro, Neon
 *  Cyberpunk, Neon Pirate.
 *  Frost + animated: Aurora Frost (lava blobs), SprintFlow Frost
 *  (vanilla glass frost, no animation), Obsidian Hex (floating
 *  connecting hexagons), Lava Lamp (true gooey blobs), Star Field
 *  (stars around a central black hole), SprintFlow Flow (neon liquid
 *  in the brand's S-shaped tron trench, blue → red), Spice Flow
 *  (amber eclipse + wind-blown spice dust — "the spice must flow"),
 *  Ion Stream (three undulating plasma streams — cyan, indigo and
 *  violet — with traveling ion packets), Cherenkov Pond (the reactor
 *  cooling pool at night — electric-blue Cherenkov glow under
 *  expanding ripples), Photon Duality (yellow and blue photons
 *  cycling between collapsed points and spread wave packets), each
 *  also in a Obsidian brand variant (red ripple structure with a blue
 *  core; red/blue photons).
 *  SciFi: Void Tempest (a turbulent vortex storm around a dark maw)
 *  and Astral Beacon (a colossal column of golden light with
 *  expanding ripples) — neutral sci-fi names for the two surviving
 *  deep-space scenes (the franchise set was pruned for copyright).
 *  PixiJS Travel (the second engine, _pixi-engine.ts): Universe
 *  Travel (slow starflight with pixijs.com-style nebula glows) and
 *  Alien Clouds (dark alien nebula drift).
 *  Light & Bright (2026-10-28): eight paper-white themes in
 *  themes/light.css — SprintFlow Light, GitHub Light and Catppuccin
 *  Latte (inverted twins of dark themes here) plus unique Solarized
 *  Light, Paper & Ink, Dawn Mist, Matcha Cream and Sakura Bloom. All
 *  opaque (no frost, no ambient), contrast-audited, color-scheme: light.
 *
 * Frost themes share the structural stylesheet themes/frost-base.css,
 * which activates via a `data-frost` attribute on <html>; each frost
 * theme file only defines its palette variables.
 */

export type Theme =
	| "linear"
	| "sprintflow"
	| "github-dark"
	| "one-dark"
	| "zenburn"
	| "dracula"
	| "nord"
	| "catppuccin-mocha"
	| "tokyo-night"
	| "monokai-pro"
	| "neon-cyberpunk"
	| "neon-pirate"
	| "obsidian-dark"
	| "obsidian-vibrant"
	| "obsidian-blue"
	| "obsidian-dual"
	| "aurora-frost"
	| "sprintflow-frost"
	| "obsidian-hex"
	| "lava-lamp"
	| "nebula"
	| "obsidian-glass"
	| "nebula-glass"
	| "star-field"
	| "sprintflow-flow"
	| "spice-flow"
	| "ion-stream"
	| "cherenkov-pond"
	| "photon-duality"
	| "cherenkov-grid"
	| "photon-duality-grid"
	| "void-tempest"
	| "astral-beacon"
	| "universe-travel"
	| "alien-clouds"
	| "rainfall-glass"
	| "abyssal-glow"
	| "eventide"
	| "sunlit-shallows"
	| "firefly-hollow"
	| "kaleido-drift"
	| "silk-mesh"
	// Light & Bright — 2026-10-28 light set. Three are inverted twins of
	// existing dark themes (SprintFlow Light, GitHub Light, Catppuccin
	// Latte), five are unique light palettes (Solarized Light, Paper &
	// Ink, Dawn Mist, Matcha Cream, Sakura Bloom). Opaque classic-style
	// themes — NOT frost, NOT animated. Palettes live in themes/light.css
	// and are contrast-audited (see the file header).
	| "sprintflow-light"
	| "github-light"
	| "catppuccin-latte"
	| "solarized-light"
	| "paper-ink"
	| "dawn-mist"
	| "matcha-cream"
	| "sakura-bloom";

const THEME_STORAGE_KEY = "sprintflow-theme";

/** UI fonts offered in the theme dialog. Mono faces on the 0.6em metric
 *  grid family — swapping never reflows the layout — plus Iosevka, whose
 *  signature HALF-width 0.5em grid reads denser (documented in app.css). */
export type AppFont = "plex-mono" | "space-mono" | "jetbrains-mono" | "dm-mono" | "oxygen-mono" | "iosevka-mono";

const FONT_STORAGE_KEY = "sprintflow-font";

const FONTS: Record<AppFont, { label: string; stack: string }> = {
	"plex-mono": { label: "Plex Mono", stack: '"IBM Plex Mono", ui-monospace, monospace' },
	"space-mono": { label: "Space Mono", stack: '"Space Mono", ui-monospace, monospace' },
	"jetbrains-mono": { label: "JetBrains Mono", stack: '"JetBrains Mono", ui-monospace, monospace' },
	"dm-mono": { label: "DM Mono", stack: '"DM Mono", ui-monospace, monospace' },
	"oxygen-mono": { label: "Oxygen Mono", stack: '"Oxygen Mono", ui-monospace, monospace' },
	"iosevka-mono": { label: "Iosevka Mono", stack: '"Iosevka", "Iosevka Mono", ui-monospace, monospace' },
};

const DEFAULT_FONT: AppFont = "plex-mono";

const THEMES: Record<Theme, string> = {
	linear: "linear",
	sprintflow: "sprintflow",
	"github-dark": "github-dark",
	"one-dark": "one-dark",
	zenburn: "zenburn",
	dracula: "dracula",
	nord: "nord",
	"catppuccin-mocha": "catppuccin-mocha",
	"tokyo-night": "tokyo-night",
	"monokai-pro": "monokai-pro",
	"neon-cyberpunk": "neon-cyberpunk",
	"neon-pirate": "neon-pirate",
	"obsidian-dark": "obsidian-dark",
	"obsidian-vibrant": "obsidian-vibrant",
	"obsidian-blue": "obsidian-blue",
	"obsidian-dual": "obsidian-dual",
	"aurora-frost": "aurora-frost",
	"sprintflow-frost": "sprintflow-frost",
	"obsidian-hex": "obsidian-hex",
	"lava-lamp": "lava-lamp",
	nebula: "nebula",
	"obsidian-glass": "obsidian-glass",
	"nebula-glass": "nebula-glass",
	"star-field": "star-field",
	"sprintflow-flow": "sprintflow-flow",
	"spice-flow": "spice-flow",
	"ion-stream": "ion-stream",
	"cherenkov-pond": "cherenkov-pond",
	"photon-duality": "photon-duality",
	"cherenkov-grid": "cherenkov-grid",
	"photon-duality-grid": "photon-duality-grid",
	"void-tempest": "void-tempest",
	"astral-beacon": "astral-beacon",
	"universe-travel": "universe-travel",
	"alien-clouds": "alien-clouds",
	"rainfall-glass": "rainfall-glass",
	"abyssal-glow": "abyssal-glow",
	eventide: "eventide",
	"sunlit-shallows": "sunlit-shallows",
	"firefly-hollow": "firefly-hollow",
	"kaleido-drift": "kaleido-drift",
	"silk-mesh": "silk-mesh",
	"sprintflow-light": "sprintflow-light",
	"github-light": "github-light",
	"catppuccin-latte": "catppuccin-latte",
	"solarized-light": "solarized-light",
	"paper-ink": "paper-ink",
	"dawn-mist": "dawn-mist",
	"matcha-cream": "matcha-cream",
	"sakura-bloom": "sakura-bloom",
};

/** Themes rendered with the shared glass-frost structural stylesheet. */
export const FROST_THEMES: ReadonlySet<string> = new Set([
	"aurora-frost",
	"sprintflow-frost",
	"obsidian-hex",
	"lava-lamp",
	"nebula",
	"obsidian-glass",
	"nebula-glass",
	"star-field",
	"sprintflow-flow",
	"spice-flow",
	"ion-stream",
	"cherenkov-pond",
	"photon-duality",
	"cherenkov-grid",
	"photon-duality-grid",
	"void-tempest",
	"astral-beacon",
	"universe-travel",
	"alien-clouds",
	"eventide",
	"sunlit-shallows",
	"firefly-hollow",
	"kaleido-drift",
	"silk-mesh",
	"rainfall-glass",
	"abyssal-glow",
]);

export function isFrostTheme(theme: string | null | undefined): boolean {
	return !!theme && FROST_THEMES.has(theme);
}

class ThemeService {
	private currentTheme: Theme = "sprintflow";
	private currentFont: AppFont = DEFAULT_FONT;

	constructor() {
		if (typeof window !== "undefined") {
			this.loadSavedTheme();
			this.applyTheme();
			this.loadSavedFont();
			this.applyFont();
		}
	}

	private loadSavedTheme() {
		try {
			const saved = localStorage.getItem(THEME_STORAGE_KEY);
			// Validate against the THEMES map so every registered theme
			// (current and future) survives a reload.
			if (saved && saved in THEMES) {
				this.currentTheme = saved as Theme;
			}
		} catch (e) {
			console.warn("Failed to load saved theme:", e);
		}
	}

	private applyTheme() {
		if (typeof document === "undefined") return;
		document.documentElement.setAttribute("data-theme", this.currentTheme);
		if (isFrostTheme(this.currentTheme)) {
			document.documentElement.setAttribute("data-frost", "true");
		} else {
			document.documentElement.removeAttribute("data-frost");
		}
	}

	setTheme(theme: Theme) {
		this.currentTheme = theme;
		this.applyTheme();

		try {
			localStorage.setItem(THEME_STORAGE_KEY, theme);
		} catch (e) {
			console.warn("Failed to save theme:", e);
		}
	}

	getTheme(): Theme {
		return this.currentTheme;
	}

	// ── UI font (ThemeSelector → Font) ──────────────────────────────────

	private loadSavedFont() {
		try {
			const saved = localStorage.getItem(FONT_STORAGE_KEY);
			if (saved && saved in FONTS) {
				this.currentFont = saved as AppFont;
			}
		} catch (e) {
			console.warn("Failed to load saved font:", e);
		}
	}

	private applyFont() {
		if (typeof document === "undefined") return;
		if (this.currentFont === DEFAULT_FONT) {
			document.documentElement.removeAttribute("data-font");
		} else {
			document.documentElement.setAttribute("data-font", this.currentFont);
		}
	}

	setFont(font: AppFont) {
		if (!(font in FONTS)) return;
		this.currentFont = font;
		this.applyFont();
		try {
			localStorage.setItem(FONT_STORAGE_KEY, font);
		} catch (e) {
			console.warn("Failed to save font:", e);
		}
	}

	getFont(): AppFont {
		return this.currentFont;
	}

	getAvailableFonts(): { value: AppFont; label: string; stack: string }[] {
		return (Object.keys(FONTS) as AppFont[]).map((value) => ({
			value,
			label: FONTS[value].label,
			stack: FONTS[value].stack,
		}));
	}

	getAvailableThemes(): { value: Theme; label: string; category: string }[] {
		return [
			// Classic Themes
			{ value: "linear", label: "Linear Dark", category: "Classic" },
			{ value: "sprintflow", label: "SprintFlow", category: "Classic" },
			{ value: "github-dark", label: "GitHub Dark", category: "Classic" },
			{ value: "one-dark", label: "One Dark (Atom)", category: "Classic" },
			{ value: "zenburn", label: "Zenburn", category: "Classic" },

			// Light & Bright — paper-white themes, contrast-audited. The
			// first three are light twins of dark themes in this catalog.
			{
				value: "sprintflow-light",
				label: "SprintFlow Light ☀️",
				category: "Light & Bright",
			},
			{ value: "github-light", label: "GitHub Light", category: "Light & Bright" },
			{
				value: "catppuccin-latte",
				label: "Catppuccin Latte ☕",
				category: "Light & Bright",
			},
			{
				value: "solarized-light",
				label: "Solarized Light 🌤",
				category: "Light & Bright",
			},
			{ value: "paper-ink", label: "Paper & Ink 📜", category: "Light & Bright" },
			{ value: "dawn-mist", label: "Dawn Mist 🌫", category: "Light & Bright" },
			{
				value: "matcha-cream",
				label: "Matcha Cream 🍵",
				category: "Light & Bright",
			},
			{
				value: "sakura-bloom",
				label: "Sakura Bloom 🌸",
				category: "Light & Bright",
			},

			// Dark & Vibrant Themes
			{ value: "dracula", label: "Dracula", category: "Dark & Vibrant" },
			{ value: "nord", label: "Nord", category: "Dark & Vibrant" },
			{
				value: "catppuccin-mocha",
				label: "Catppuccin Mocha",
				category: "Dark & Vibrant",
			},
			{ value: "tokyo-night", label: "Tokyo Night", category: "Dark & Vibrant" },
			{ value: "monokai-pro", label: "Monokai Pro", category: "Dark & Vibrant" },

			// Glow & Neon Themes
			{
				value: "neon-cyberpunk",
				label: "Neon Cyberpunk",
				category: "Glow & Neon",
			},
			{
				value: "neon-pirate",
				label: "Neon Pirate ⚡",
				category: "Glow & Neon",
			},

			// Frost & Glass (shared frost-base structure; animated per registry)
			{
				value: "sprintflow-frost",
				label: "SprintFlow Frost ❄️",
				category: "Frost & Glass",
			},
			{
				value: "aurora-frost",
				label: "Aurora Frost 🧊",
				category: "Frost & Glass",
			},
			{
				value: "obsidian-hex",
				label: "Obsidian Hex ⬡",
				category: "Frost & Glass",
			},
			{
				value: "lava-lamp",
				label: "Lava Lamp 🌋",
				category: "Frost & Glass",
			},
			{
				value: "nebula",
				label: "Nebula Orbit 🛰",
				category: "Frost & Glass",
			},
			{
				value: "obsidian-glass",
				label: "Obsidian Glass ⬡",
				category: "Frost & Glass",
			},
			{
				value: "nebula-glass",
				label: "Nebula Glass 🛰",
				category: "Frost & Glass",
			},
			{
				value: "star-field",
				label: "Star Field 🌌",
				category: "Frost & Glass",
			},
			{
				value: "sprintflow-flow",
				label: "SprintFlow Flow ⚡",
				category: "Frost & Glass",
			},
			{
				value: "spice-flow",
				label: "Spice Flow 🌑",
				category: "Frost & Glass",
			},
			{
				value: "ion-stream",
				label: "Ion Stream ⚛️",
				category: "Frost & Glass",
			},
			{
				value: "cherenkov-pond",
				label: "Cherenkov Pond ☢️",
				category: "Frost & Glass",
			},
			{
				value: "photon-duality",
				label: "Photon Duality ✨",
				category: "Frost & Glass",
			},
			{
				value: "cherenkov-grid",
				label: "Obsidian Cherenkov ⬡",
				category: "Frost & Glass",
			},
			{
				value: "photon-duality-grid",
				label: "Obsidian Duality ⬡",
				category: "Frost & Glass",
			},

			// SciFi set — the two deep-space themes, under neutral
			// sci-fi names (no franchise references).
			{
				value: "void-tempest",
				label: "Void Tempest 🌀",
				category: "SciFi",
			},
			{
				value: "astral-beacon",
				label: "Astral Beacon 🌟",
				category: "SciFi",
			},

			// Sky & Atmosphere — the sky itself is the scene.
			{
				value: "eventide",
				label: "Eventide 🌅",
				category: "Sky & Atmosphere",
			},

			// Water & Fluid — light through liquid.
			{
				value: "sunlit-shallows",
				label: "Sunlit Shallows 🌊",
				category: "Water & Fluid",
			},

			// Particles & Motion — the motes are the story.
			{
				value: "firefly-hollow",
				label: "Firefly Hollow 🪰",
				category: "Particles & Motion",
			},

			// Geometry & Calm Abstraction — symmetry as the scene.
			{
				value: "kaleido-drift",
				label: "Kaleido Drift 🪞",
				category: "Geometry",
			},

			// Minimal UI Ambience — the gradient is the scene.
			{
				value: "silk-mesh",
				label: "Silk Mesh 🪟",
				category: "Minimal Ambience",
			},

			// PixiJS Travel — slow journeys rendered by the PixiJS engine
			// (the pixijs.com-style hero and a dark alien nebula).
			{
				value: "universe-travel",
				label: "Universe Travel 🚀",
				category: "PixiJS Travel",
			},
			{
				value: "alien-clouds",
				label: "Alien Clouds 👽",
				category: "PixiJS Travel",
			},

			// Urban / Indoor — the window pane is the scene.
			{
				value: "rainfall-glass",
				label: "Rainfall Glass 🌧",
				category: "Urban",
			},

			// Organic / Natural — the deep is the scene.
			{
				value: "abyssal-glow",
				label: "Abyssal Glow 🪼",
				category: "Organic",
			},

			// Obsidian Themes (Company Brand)
			{
				value: "obsidian-dark",
				label: "Obsidian Dark",
				category: "Obsidian Brand",
			},
			{
				value: "obsidian-vibrant",
				label: "Obsidian Vibrant",
				category: "Obsidian Brand",
			},
		];
	}
}

export const themeService = new ThemeService();
export { THEMES };
