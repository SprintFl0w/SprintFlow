<!--
	SettingsAppearance — the Appearance section (desktop mode + font +
	theme catalog). Presentational: current values + selection callbacks
	come from the dialog. Message layout + name colors moved to
	SettingsChat (with live demo snippets).
-->
<script lang="ts">
	import type { AppFont, Theme } from "$lib/services/theme";
	import type { AmbientRendererSetting } from "$lib/services/ambient-renderer.svelte";
	import { ambientRendererOptions, fontOptions, themeOptions, type ThemeOption } from "./settings-options";
	import {
		DESKTOP_UI_MODES,
		DESKTOP_UI_MODE_DESCRIPTIONS,
		DESKTOP_UI_MODE_LABELS,
		type DesktopUiMode,
	} from "$lib/utils/ui-mode.svelte";

	interface Props {
		currentTheme: Theme;
		currentFont: AppFont;
		currentRenderer: AmbientRendererSetting;
		currentDesktopMode: DesktopUiMode;
		onSelectTheme: (theme: Theme) => void;
		onSelectFont: (font: AppFont) => void;
		onSelectRenderer: (renderer: AmbientRendererSetting) => void;
		onSelectDesktopMode: (mode: DesktopUiMode) => void;
	}

	let {
		currentTheme,
		currentFont,
		currentRenderer,
		currentDesktopMode,
		onSelectTheme,
		onSelectFont,
		onSelectRenderer,
		onSelectDesktopMode,
	}: Props = $props();

	// Group themes by category (same partition the dialog always used).
	const themesByCategory = $derived<Record<string, ThemeOption[]>>({
		"Classic": themeOptions.filter((t) => ["linear", "sprintflow", "github-dark", "one-dark", "zenburn"].includes(t.value)),
		"Light & Bright": themeOptions.filter((t) => ["sprintflow-light", "github-light", "catppuccin-latte", "solarized-light", "paper-ink", "dawn-mist", "matcha-cream", "sakura-bloom"].includes(t.value)),
		"Dark & Vibrant": themeOptions.filter((t) => ["dracula", "nord", "catppuccin-mocha", "tokyo-night", "monokai-pro"].includes(t.value)),
		"Glow & Neon": themeOptions.filter((t) => ["neon-cyberpunk", "neon-pirate"].includes(t.value)),
		"Obsidian Brand": themeOptions.filter((t) => ["obsidian-dark", "obsidian-vibrant", "obsidian-blue", "obsidian-dual"].includes(t.value)),
		"Frost & Glass": themeOptions.filter((t) => ["sprintflow-frost", "aurora-frost", "obsidian-hex", "lava-lamp", "nebula", "obsidian-glass", "nebula-glass", "star-field", "sprintflow-flow", "spice-flow", "ion-stream", "cherenkov-pond", "photon-duality", "cherenkov-grid", "photon-duality-grid"].includes(t.value)),
		"SciFi": themeOptions.filter((t) => ["void-tempest", "astral-beacon"].includes(t.value)),
		"Sky & Atmosphere": themeOptions.filter((t) => ["eventide"].includes(t.value)),
		"Water & Fluid": themeOptions.filter((t) => ["sunlit-shallows"].includes(t.value)),
		"Particles & Motion": themeOptions.filter((t) => ["firefly-hollow"].includes(t.value)),
		"Geometry": themeOptions.filter((t) => ["kaleido-drift"].includes(t.value)),
		"Minimal Ambience": themeOptions.filter((t) => ["silk-mesh"].includes(t.value)),
		"PixiJS Travel": themeOptions.filter((t) => ["universe-travel", "alien-clouds", "rainfall-glass"].includes(t.value)),
		"Urban": themeOptions.filter((t) => ["rainfall-glass"].includes(t.value)),
		"Organic": themeOptions.filter((t) => ["abyssal-glow"].includes(t.value)),
	});

	// Category display order — unknown categories append after these, so
	// adding a theme category never needs a template change again. The
	// one per-category extra (neon glow on Glow & Neon cards) is data too.
	const CATEGORY_ORDER = [
		"Classic",
		"Light & Bright",
		"Dark & Vibrant",
		"Glow & Neon",
		"Frost & Glass",
		"SciFi",
		"PixiJS Travel",
		"Obsidian Brand",
	];
	const CATEGORY_CARD_CLASS: Record<string, string> = { "Glow & Neon": "neon-card" };
	const orderedCategories = $derived(
		[
			...CATEGORY_ORDER.filter((name) => themesByCategory[name]?.length),
			...Object.keys(themesByCategory).filter(
				(name) => !CATEGORY_ORDER.includes(name) && themesByCategory[name]?.length,
			),
		].map((name) => ({
			name,
			cardClass: CATEGORY_CARD_CLASS[name] ?? "",
			options: themesByCategory[name],
		})),
	);
</script>

        <p class="theme-subtitle">
          Pick a color theme that suits your style. Changes apply instantly.
        </p>

        <!-- Desktop UI mode — Expert (full chrome) / Compact (dense) /
             Minimal (decluttered). Mobile (≤767px) always uses the mobile
             layout and ignores this. -->
        <div class="theme-category">
          <h3 class="category-title">Desktop mode</h3>
          <div class="mode-grid" role="radiogroup" aria-label="Desktop mode">
            {#each DESKTOP_UI_MODES as mode (mode)}
              <button
                class="mode-card {currentDesktopMode === mode ? 'selected' : ''}"
                role="radio"
                aria-checked={currentDesktopMode === mode}
                onclick={() => onSelectDesktopMode(mode)}
                aria-label="{DESKTOP_UI_MODE_LABELS[mode]} desktop mode — {DESKTOP_UI_MODE_DESCRIPTIONS[mode]}"
                title={DESKTOP_UI_MODE_DESCRIPTIONS[mode]}
              >
                <span class="mode-name">{DESKTOP_UI_MODE_LABELS[mode]}</span>
                <span class="mode-desc">{DESKTOP_UI_MODE_DESCRIPTIONS[mode]}</span>
                {#if currentDesktopMode === mode}
                  <span class="theme-active-badge">Active</span>
                {/if}
              </button>
            {/each}
          </div>
        </div>

        <!-- UI font — mono metric grid family (Iosevka runs a narrower
             half-width grid), six faces with their full weight ramps -->
        <div class="theme-category">
          <h3 class="category-title">Font</h3>
          <div class="font-grid">
            {#each fontOptions as option (option.value)}
              <button
                class="font-card {currentFont === option.value ? 'selected' : ''}"
                style="font-family: {option.stack}"
                onclick={() => onSelectFont(option.value)}
                aria-label="Select {option.label} as the UI font"
                title={option.note}
              >
                <span class="font-sample">Aa</span>
                <span class="font-meta">
                  <span class="font-name">{option.label}</span>
                  <span class="font-note">{option.note}</span>
                </span>
                {#if currentFont === option.value}
                  <span class="theme-active-badge">Active</span>
                {/if}
              </button>
            {/each}
          </div>
        </div>

        <!-- Ambient background renderer — global backend override -->
        <div class="theme-category">
          <h3 class="category-title">Ambient renderer</h3>
          <p class="renderer-note">
            Backend for the animated theme backgrounds. Auto probes WebGPU →
            WebGL → Canvas 2D; a forced backend steps down gracefully when the
            browser can't provide it.
          </p>
          <div class="renderer-grid" role="radiogroup" aria-label="Ambient background renderer">
            {#each ambientRendererOptions as option (option.value)}
              <button
                class="renderer-card {currentRenderer === option.value ? 'selected' : ''}"
                onclick={() => onSelectRenderer(option.value)}
                role="radio"
                aria-checked={currentRenderer === option.value}
                aria-label="Use {option.label} for ambient backgrounds"
                title={option.hint}
              >
                <span class="renderer-name">{option.label}</span>
                <span class="renderer-hint">{option.hint}</span>
                {#if currentRenderer === option.value}
                  <span class="theme-active-badge">Active</span>
                {/if}
              </button>
            {/each}
          </div>
        </div>

        {#each orderedCategories as category (category.name)}
          <div class="theme-category">
            <h3 class="category-title">{category.name}</h3>
            <div class="theme-grid">
              {#each category.options as option (option.value)}
                <button
                  class="theme-card {currentTheme === option.value ? 'selected' : ''} {category.cardClass}"
                  onclick={() => onSelectTheme(option.value)}
                  aria-label="Select {option.label} theme"
                >
                  <div class="theme-preview">
                    <div class="preview-swatch bg-swatch" style="background: {option.colors.bg}"></div>
                    <div class="preview-swatch elevated-swatch" style="background: {option.colors.bgElevated}"></div>
                    <div class="preview-swatch surface-swatch" style="background: {option.colors.bgSurface}"></div>
                  </div>

                  <div class="theme-info">
                    <div class="theme-name-row">
                      <span class="theme-name">{option.label}</span>
                      {#if currentTheme === option.value}
                        <span class="theme-active-badge">Active</span>
                      {/if}
                    </div>
                    <p class="theme-desc">{option.description}</p>
                  </div>

                  <div class="accent-strip">
                    <span class="accent-swatch" style="background: {option.colors.accent}"></span>
                    <span class="accent-swatch" style="background: {option.colors.accentHover}"></span>
                    <span class="accent-swatch" style="background: {option.colors.textPrimary}"></span>
                    <span class="accent-swatch" style="background: {option.colors.textSecondary}"></span>
                  </div>
                </button>
              {/each}
            </div>
          </div>
        {/each}

<style>
  .theme-subtitle {
    color: var(--text-secondary);
    font-size: 12px;
    margin: 0 0 20px 0;
    line-height: 1.5;
  }

  .theme-category {
    margin-bottom: 24px;
  }

  .category-title {
    font-size: 10px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-tertiary);
    margin: 0 0 10px 0;
  }

  .theme-grid {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  /* Font cards: 2×2 compact grid; each label + sample renders in its
     own face so the picker previews the real thing. */
  .font-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
  }

  /* Desktop mode cards: 3-up row, same visual language as the font
     cards (elevated surface, hairline border, accent when selected). */
  .mode-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }

  .mode-card {
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 3px;
    background: var(--bg-elevated);
    border: 2px solid var(--border-default);
    border-radius: 8px;
    padding: 10px 12px;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
    text-align: left;
    color: inherit;
  }

  .mode-card:hover {
    border-color: var(--accent);
    background: var(--bg-highlight);
  }

  .mode-card.selected {
    border-color: var(--accent);
    background: var(--accent-dim);
  }

  .mode-name {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
  }

  .mode-desc {
    font-size: 11px;
    line-height: 1.4;
    color: var(--text-tertiary);
  }

  @media (max-width: 767px) {
    .mode-grid { grid-template-columns: minmax(0, 1fr); }
    .mode-card { display: grid; grid-template-columns: minmax(0, 38%) minmax(0, 1fr); column-gap: 10px; align-items: start; }
    .mode-name { min-width: 0; overflow-wrap: anywhere; }
    .mode-desc { grid-column: 2; grid-row: 1 / span 2; overflow-wrap: anywhere; }
    .theme-active-badge { grid-column: 1; }
    .font-grid { grid-template-columns: minmax(0, 1fr); }
    .font-note { white-space: normal; overflow-wrap: anywhere; }
  }

  .font-card {
    display: flex;
    align-items: center;
    gap: 10px;
    background: var(--bg-elevated);
    border: 2px solid var(--border-default);
    border-radius: 8px;
    padding: 8px 12px;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
    text-align: left;
    color: inherit;
  }

  .font-card:hover {
    border-color: var(--accent);
    background: var(--bg-highlight);
  }

  .renderer-note {
    margin: 0 0 10px;
    font-size: 12px;
    color: var(--text-tertiary);
  }

  .renderer-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 8px;
  }

  .renderer-card {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 10px 12px;
    text-align: left;
    border-radius: 10px;
    border: 1px solid var(--border-default);
    background: var(--bg-elevated);
    color: var(--text-primary);
    cursor: pointer;
    transition: border-color 120ms ease, background 120ms ease;
  }

  .renderer-card:hover {
    background: var(--bg-hover);
  }

  .renderer-card.selected {
    border-color: var(--accent);
    box-shadow: var(--shadow-glow);
  }

  .renderer-name {
    font-size: 13px;
    font-weight: 600;
  }

  .renderer-hint {
    font-size: 11px;
    color: var(--text-tertiary);
  }

  .font-card.selected {
    border-color: var(--accent);
    background: var(--accent-dim);
  }

  .font-sample {
    font-size: 20px;
    line-height: 1;
    color: var(--text-primary);
    width: 34px;
    text-align: center;
    flex-shrink: 0;
  }

  .font-meta {
    display: flex;
    flex-direction: column;
    gap: 1px;
    flex: 1;
    min-width: 0;
  }

  .font-name {
    font-size: 12px;
    font-weight: 600;
    color: var(--text-primary);
  }

  .font-note {
    font-size: 9.5px;
    color: var(--text-tertiary);
    /* notes stay in the DEFAULT face so they read as UI chrome */
    font-family: var(--font);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .neon-card {
    border-color: var(--accent);
    box-shadow: 0 0 12px rgba(0, 243, 255, 0.3);
  }

  .neon-card:hover {
    box-shadow: 0 0 16px rgba(0, 243, 255, 0.5);
  }

  .theme-card {
    display: flex;
    align-items: center;
    gap: 14px;
    background: var(--bg-elevated);
    border: 2px solid var(--border-default);
    border-radius: 10px;
    padding: 14px;
    cursor: pointer;
    transition: all 0.15s;
    text-align: left;
    width: 100%;
    color: inherit;
    font-family: inherit;
  }

  .theme-card:hover {
    border-color: var(--accent);
    background: var(--bg-highlight);
  }

  .theme-card.selected {
    border-color: var(--accent);
    background: var(--accent-dim);
  }

  .theme-preview {
    display: flex;
    gap: 3px;
    flex-shrink: 0;
    align-items: flex-end;
    height: 48px;
  }

  .preview-swatch {
    width: 14px;
    height: 14px;
    border-radius: 3px;
    border: 1px solid rgba(255, 255, 255, 0.1);
  }

  .bg-swatch {
    width: 36px;
    height: 48px;
  }

  .elevated-swatch {
    width: 22px;
    height: 28px;
    margin-top: 14px;
  }

  .surface-swatch {
    width: 22px;
    height: 28px;
    margin-top: 14px;
  }

  .theme-info {
    flex: 1;
    min-width: 0;
  }

  .theme-name-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 2px;
  }

  .theme-name {
    font-weight: 600;
    font-size: 13px;
    color: var(--text-primary);
  }

  .theme-active-badge {
    font-size: 9.5px;
    font-weight: 600;
    color: var(--accent);
    background: var(--accent-dim);
    padding: 2px 6px;
    border-radius: 4px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }

  .theme-desc {
    color: var(--text-secondary);
    font-size: 11px;
    margin: 0;
    line-height: 1.4;
  }

  .accent-strip {
    display: flex;
    gap: 3px;
    flex-shrink: 0;
    align-items: center;
  }

  .accent-swatch {
    width: 16px;
    height: 16px;
    border-radius: 50%;
    border: 1px solid rgba(255, 255, 255, 0.1);
  }
  /* ── Settings layout: section nav + content (2026-10) ── */
</style>
