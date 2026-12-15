<!--
	SettingsDialog — slim shell: section nav + five section components.
	Appearance/Media/Alerts/Sidebar/Account sections live in ./settings/*
	siblings; static option data lives in settings-options.ts.
-->
<script lang="ts">
	import Dialog from "./Dialog.svelte";
	import type { AppFont, Theme } from "$lib/services/theme";
	import { themeService } from "$lib/services/theme";
	import SettingsAppearance from "./settings/SettingsAppearance.svelte";
	import {
		ambientRenderer,
		setAmbientRendererSetting,
		type AmbientRendererSetting,
	} from "$lib/services/ambient-renderer.svelte";
	import SettingsMedia from "./settings/SettingsMedia.svelte";
	import SettingsAlerts from "./settings/SettingsAlerts.svelte";
	import SettingsSidebarSection from "./settings/SettingsSidebarSection.svelte";
	import SettingsAccount from "./settings/SettingsAccount.svelte";
	import SettingsChat from "./settings/SettingsChat.svelte";
	import {
		getDesktopUiMode,
		setDesktopUiMode,
		type DesktopUiMode,
	} from "$lib/utils/ui-mode.svelte";
	import { messageGrouping, setMessageGrouping, type MessageGroupingMode } from "$lib/components/chat/message-grouping.svelte";
	import { nameColors, setNameColorMode, type NameColorMode } from "$lib/components/chat/name-colors.svelte";

	interface Props {
		isOpen: boolean;
		onClose: () => void;
		/** Which section to land on when opened (defaults to Appearance). */
		section?: SettingsSection;
	}

	type SettingsSection = "account" | "appearance" | "chat" | "media" | "alerts" | "sidebar";

	const SECTIONS: { key: SettingsSection; label: string; icon: string }[] = [
		{ key: "account", label: "Account", icon: "ph-user-circle" },
		{ key: "appearance", label: "Appearance", icon: "ph-palette" },
		{ key: "chat", label: "Chat", icon: "ph-chats-circle" },
		{ key: "media", label: "Media", icon: "ph-film-strip" },
		{ key: "alerts", label: "Alerts", icon: "ph-bell-ringing" },
		{ key: "sidebar", label: "Sidebar", icon: "ph-sidebar-simple" },
	];

	let { isOpen, onClose, section = "appearance" }: Props = $props();

	// synced from `section` every time the dialog opens (see the isOpen effect)
	let active = $state<SettingsSection>("appearance");

	let currentTheme = $state<Theme>(themeService.getTheme());
	let currentFont = $state<AppFont>(themeService.getFont());
	let currentRenderer = $state<AmbientRendererSetting>(ambientRenderer.setting);
	let currentDesktopMode = $state<DesktopUiMode>(getDesktopUiMode());
	let currentMessageGrouping = $state<MessageGroupingMode>("inline");
	let currentNameColors = $state<NameColorMode>("multi");

	function selectMessageGrouping(mode: MessageGroupingMode) {
		currentMessageGrouping = mode;
		setMessageGrouping(mode);
	}

	function selectNameColors(mode: NameColorMode) {
		currentNameColors = mode;
		setNameColorMode(mode);
	}

	function selectDesktopMode(mode: DesktopUiMode) {
		currentDesktopMode = mode;
		setDesktopUiMode(mode);
	}

	function selectFont(font: AppFont) {
		currentFont = font;
		themeService.setFont(font);
	}

	function selectRenderer(renderer: AmbientRendererSetting) {
		currentRenderer = renderer;
		setAmbientRendererSetting(renderer);
	}

	function selectTheme(theme: Theme) {
		currentTheme = theme;
		themeService.setTheme(theme);
	}

	// Sync when modal opens
	$effect(() => {
		if (isOpen) {
			active = section;
			currentTheme = themeService.getTheme();
			currentFont = themeService.getFont();
			currentRenderer = ambientRenderer.setting;
			currentDesktopMode = getDesktopUiMode();
			currentMessageGrouping = messageGrouping.mode;
			currentNameColors = nameColors.mode;
		}
	});
</script>

{#if isOpen}
  <Dialog open={isOpen} title="Settings" onClose={onClose} width="xl">
    <div class="settings-layout">
      <nav class="settings-nav" aria-label="Settings sections">
        {#each SECTIONS as s (s.key)}
          <button
            class="settings-nav-btn {active === s.key ? 'active' : ''}"
            onclick={() => (active = s.key)}
            aria-current={active === s.key ? "page" : undefined}
          >
            <span class="ph {s.icon}" aria-hidden="true"></span>
            <span>{s.label}</span>
          </button>
        {/each}
      </nav>

		<div class="settings-content">
		{#if active === "account"}
		<SettingsAccount />
{:else if active === "appearance"}
		<SettingsAppearance
			currentTheme={currentTheme}
			currentFont={currentFont}
			currentRenderer={currentRenderer}
			currentDesktopMode={currentDesktopMode}
			onSelectTheme={selectTheme}
			onSelectFont={selectFont}
			onSelectRenderer={selectRenderer}
			onSelectDesktopMode={selectDesktopMode}
		/>
{:else if active === "chat"}
		<SettingsChat
			currentMessageGrouping={currentMessageGrouping}
			onSelectMessageGrouping={selectMessageGrouping}
			currentNameColors={currentNameColors}
			onSelectNameColors={selectNameColors}
		/>
{:else if active === "media"}
		<SettingsMedia />
{:else if active === "alerts"}
		<SettingsAlerts />
{:else if active === "sidebar"}
		<SettingsSidebarSection />
{/if}
      </div>
    </div>
  {#snippet footer()}
    <button class="btn btn-secondary" onclick={onClose}>Done</button>
  {/snippet}
  </Dialog>
{/if}

<style>
  .modal-body {
    flex: 1;
    padding: 20px;
    overflow-y: auto;
  }

  .settings-layout {
    display: grid;
    grid-template-columns: 150px 1fr;
    gap: 20px;
    /* ONE height for EVERY settings page (2026-10): switching sections
       must never resize the dialog (pages used to jump in height as the
       dialog grew/shrunk with content). Long pages scroll inside
       .settings-content; short pages hold the frame. */
    height: clamp(430px, 62vh, 680px);
    min-height: 0;
  }

  .settings-nav {
    display: flex;
    flex-direction: column;
    gap: 4px;
    position: sticky;
    top: 0;
    align-self: start;
  }

  .settings-nav-btn {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    border: none;
    border-radius: var(--rounded-sm, 6px);
    background: transparent;
    color: var(--text-secondary);
    font-family: inherit;
    font-size: 12.5px;
    text-align: left;
    cursor: pointer;
    transition: background 0.15s, color 0.15s;
  }

  .settings-nav-btn .ph {
    font-size: 14px;
  }

  .settings-nav-btn:hover {
    background: var(--bg-elevated);
    color: var(--text-primary);
  }

  .settings-nav-btn.active {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  .settings-nav-btn.active .ph {
    color: var(--accent);
  }

  .settings-content {
    min-height: 0;
    overflow-y: auto;
    /* keep every page's inner edge aligned — no per-page shift */
    align-content: start;
  }
  .settings-content :global(.theme-subtitle) {
    color: var(--text-secondary);
    font-size: 12px;
    line-height: 1.5;
    margin: 0 0 20px;
  }

  @media (max-width: 720px) {
    .settings-layout {
      grid-template-columns: 1fr;
      grid-template-rows: auto minmax(0, 1fr);
      height: 100%;
    }
    .settings-nav {
      flex-direction: row;
      flex-wrap: wrap;
      position: static;
    }
    .settings-nav-btn { padding: 6px 7px; }
  }
</style>
