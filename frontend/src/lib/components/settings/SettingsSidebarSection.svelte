<!--
	SettingsSidebar — the Sidebar section: what happens to the stream list
	when you open a stream (move-to-top vs expand-in-place).
-->
<script lang="ts">
	import { settingsStore, updateSettings } from "$lib/utils/sound";
	import { sidebarBadgeShape } from "$lib/components/sidebar/topic-badge-shape.svelte";
</script>

        <p class="theme-subtitle">
          What happens to the stream list when you open a stream.
        </p>
        <div class="settings-group">
          <div class="pref-row pref-col">
            <span class="pref-group-title">When opening a stream</span>
            <label class="pref-toggle pref-radio">
              <input
                type="radio"
                name="sidebar-open-behavior"
                checked={$settingsStore.sidebar_stream_open === "top"}
                onchange={() => updateSettings({ sidebar_stream_open: "top" })}
              />
              <span>Move to top · scroll to top</span>
            </label>
            <label class="pref-toggle pref-radio">
              <input
                type="radio"
                name="sidebar-open-behavior"
                checked={$settingsStore.sidebar_stream_open === "inplace"}
                onchange={() => updateSettings({ sidebar_stream_open: "inplace" })}
              />
              <span>Expand in place · scroll to the stream</span>
            </label>
          </div>
          <div class="pref-row pref-col">
            <span class="pref-group-title">Topic badge shape</span>
            <label class="pref-toggle pref-radio">
              <input
                type="radio"
                name="sidebar-badge-shape"
                checked={sidebarBadgeShape.shape === "square"}
                onchange={() => sidebarBadgeShape.set("square")}
              />
              <span>Square · progress traces the border sides</span>
            </label>
            <label class="pref-toggle pref-radio">
              <input
                type="radio"
                name="sidebar-badge-shape"
                checked={sidebarBadgeShape.shape === "circle"}
                onchange={() => sidebarBadgeShape.set("circle")}
              />
              <span>Circle · progress sweeps a ring</span>
            </label>
            <p class="pref-hint">Status emoji + progress dashes + priority color, on every topic row.</p>
          </div>
        </div>


<style>
  /* Shared pref controls — duplicated per section owner (Svelte scopes
     styles per component; the canonical definitions live in the alerts
     section which uses the full set). */
  .settings-group {
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding: 14px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--rounded-md, 8px);
    background: var(--bg-surface);
  }
  .pref-row.pref-col {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: 9px;
  }
  .pref-hint {
    margin: 0;
    font-size: 10.5px;
    color: var(--text-tertiary, var(--text-secondary));
  }
  .pref-group-title {
    font-size: 10px;
    font-weight: var(--font-semibold, 600);
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: var(--text-tertiary);
    cursor: default;
    user-select: none;
  }
  .pref-toggle {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-size: 12px;
    color: var(--text-secondary);
    cursor: pointer;
    user-select: none;
  }
  .pref-toggle input {
    appearance: none;
    -webkit-appearance: none;
    width: 13px;
    height: 13px;
    border-radius: 50%;
    border: 1.5px solid var(--border-default);
    position: relative;
    cursor: pointer;
    margin: 0;
    flex-shrink: 0;
    transition: background 0.15s, border-color 0.15s;
  }
  .pref-toggle.pref-radio input::after {
    content: none;
  }
  .pref-toggle.pref-radio input:checked {
    background: var(--bg-elevated);
    border-color: var(--accent);
  }
  .pref-toggle.pref-radio input:checked::after {
    content: "";
    inset: 2px;
    width: auto;
    height: auto;
    border-radius: 50%;
    background: var(--accent);
    transform: none;
    position: absolute;
  }
  .theme-subtitle {
    color: var(--text-secondary);
    font-size: 12px;
    margin: 0 0 20px 0;
    line-height: 1.5;
  }
</style>
