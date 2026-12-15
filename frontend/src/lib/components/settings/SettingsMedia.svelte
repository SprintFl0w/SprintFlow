<!--
	SettingsMedia — the "Motion & media" section (2026-10): tames animated
	uploads and avatars on busy channels. Reads/writes the settings store
	(lib/utils/sound.ts) like the Alerts section:

	  - Disable animated avatars   → every avatar freezes to its first frame
	  - Disable animated content   → chat gifs freeze behind a play button;
	                                 videos never play until clicked
	  - Pause between loops        → after each animation loop hold the still
	                                 frame for N seconds (avatars AND chat
	                                 gifs) — animated avatars default to one
	                                 loop, then a 25s rest, then repeat
-->
<script lang="ts">
	import Select from "$lib/components/Select.svelte";
	import { settingsStore, updateSettings } from "$lib/utils/sound";

	function setToggle(key: "disable_animated_avatars" | "disable_animated_content" | "animated_loop_pause", value: boolean) {
		updateSettings({ [key]: value });
	}

	const pauseOptions = [5, 10, 15, 25, 40, 60, 90, 120].map((s) => ({
		value: String(s),
		label: `${s}s`,
		hint: s === 25 ? "default" : "",
	}));

	function setPauseSeconds(value: string | number | null) {
		const secs = Math.min(120, Math.max(5, Math.round(Number(value) || 25)));
		updateSettings({ animated_loop_pause_seconds: secs });
	}
</script>

<p class="theme-subtitle">
	Animated avatars and GIF uploads can get noisy on busy channels. These
	settings calm every animated surface down — avatars, chat images and
	videos.
</p>

<div class="settings-group">
	<span class="pref-group-title">Avatars</span>
	<div class="pref-row">
		<label class="pref-toggle" title="Show every avatar as a still first frame — animated GIF/WebP avatars never move">
			<input
				type="checkbox"
				checked={$settingsStore.disable_animated_avatars}
				onchange={(e) => setToggle("disable_animated_avatars", e.currentTarget.checked)}
			/>
			<span>Disable animated avatars</span>
		</label>
		<span class="pref-hint">freeze avatars to a still frame</span>
	</div>
	<div class="pref-row" class:dim={$settingsStore.disable_animated_avatars}>
		<label class="pref-toggle" title="Animated avatars play ONE loop, then hold still before repeating">
			<input
				type="checkbox"
				checked={$settingsStore.animated_loop_pause}
				onchange={(e) => setToggle("animated_loop_pause", e.currentTarget.checked)}
			/>
			<span>Pause between animation loops</span>
		</label>
	</div>
	<div class="pref-row pref-sub" class:dim={!$settingsStore.animated_loop_pause || $settingsStore.disable_animated_avatars}>
		<span class="pref-name">Rest between loops</span>
		<span class="pause-combo">
			<Select
				variant="ghost"
				size="sm"
				value={String($settingsStore.animated_loop_pause_seconds)}
				controlled
				ariaLabel="Seconds to pause between animation loops"
				options={pauseOptions}
				onchange={(v) => setPauseSeconds(v)}
			/>
		</span>
		<span class="pref-hint">default 25s — one loop, then rest, then repeat</span>
	</div>
</div>

<div class="settings-group">
	<span class="pref-group-title">Chat content</span>
	<div class="pref-row">
		<label class="pref-toggle" title="GIF/animated WebP attachments render as a static first frame with a play button; videos only play when clicked">
			<input
				type="checkbox"
				checked={$settingsStore.disable_animated_content}
				onchange={(e) => setToggle("disable_animated_content", e.currentTarget.checked)}
			/>
			<span>Disable animated content & video autoplay</span>
		</label>
	</div>
	<p class="pref-hint block-hint">
		GIFs and animated WebP attachments show a static play-icon frame — click
		the ▶ button to play, again to pause. Videos keep their first frame as a
		poster and only play on click. Markdown-embedded GIFs freeze the same way.
	</p>
	<div class="pref-row pref-sub" class:dim={$settingsStore.disable_animated_content}>
		<label class="pref-toggle" title="Also applies to animated chat content: each loop is followed by the rest pause">
			<input
				type="checkbox"
				checked={$settingsStore.animated_loop_pause}
				onchange={(e) => setToggle("animated_loop_pause", e.currentTarget.checked)}
			/>
			<span>Pause between loops for chat animations too</span>
		</label>
	</div>
</div>

<style>
	.settings-group {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 14px;
		border: 1px solid var(--border-subtle);
		border-radius: var(--rounded-md, 8px);
		background: var(--bg-surface);
		margin-bottom: 14px;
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

	.pref-row {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 12px;
	}

	.pref-row.dim {
		opacity: 0.45;
	}

	.pref-toggle,
	.pref-name {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		font-size: 12px;
		color: var(--text-secondary);
		cursor: pointer;
		user-select: none;
	}

	.pref-name {
		cursor: default;
	}

	.pref-toggle input {
		appearance: none;
		-webkit-appearance: none;
		width: 26px;
		height: 15px;
		border-radius: 999px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		position: relative;
		cursor: pointer;
		margin: 0;
		flex-shrink: 0;
		transition:
			background 0.15s,
			border-color 0.15s;
	}

	.pref-toggle input::after {
		content: "";
		position: absolute;
		top: 1px;
		left: 1px;
		width: 11px;
		height: 11px;
		border-radius: 999px;
		background: var(--text-tertiary);
		transition:
			transform 0.15s,
			background 0.15s;
	}

	.pref-toggle input:checked {
		background: var(--accent);
		border-color: var(--accent);
	}

	.pref-toggle input:checked::after {
		transform: translateX(11px);
		background: #fff;
	}

	.pref-sub {
		padding-left: 18px;
	}

	.pref-hint {
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	.pref-hint.block-hint {
		margin: -4px 0 0;
		line-height: 1.5;
		max-width: 480px;
	}

	.pause-combo {
		display: inline-flex;
		border: 1px solid var(--border-default);
		border-radius: 6px;
		background: var(--bg-deep);
		width: 90px;
	}
</style>
