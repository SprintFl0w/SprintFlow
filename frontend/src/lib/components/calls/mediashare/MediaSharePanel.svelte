<!--
	MediaSharePanel — presenter controls for in-call media share
	(pick files → stream via the call room; NO upload, NO screen capture).

	════════ MOUNT — for the lead (they own the wiring files) ════════

	1. DockControls.svelte (import { mediaShareStore } from
	   "$lib/services/calls/media-share.svelte") — add a button to the
	   .call-controls row (meeting mode, disabled while !callStore.active):

	     <button
	       class="ctl"
	       class:active={mediaShareStore.panelOpen || mediaShareStore.isPresenter}
	       onclick={() => (mediaShareStore.panelOpen = !mediaShareStore.panelOpen)}
	       disabled={!callStore.active}
	       title="Share media — stream a video/audio/image/HTML file to everyone (no screen share)"
	     >
	       <span class="ph ph-broadcast"></span>
	     </button>

	2. CallDock.svelte — inside `.dock-main`, directly AFTER
	   `<OtherCallsList />` and BEFORE `<DockControls />`:

	     {#if mediaShareStore.panelOpen && callStore.active}
	       <MediaSharePanel />
	     {/if}

	3. Viewer status strip (same import): dock-main, above DockControls —

	     {#if !mediaShareStore.isPresenter && mediaShareStore.viewerState}
	       <MediaShareStatus />
	     {/if}
-->
<script lang="ts">
	/**
	 * MediaSharePanel — the presenter card: file picker, playlist
	 * (icon per kind, click to switch, current highlighted), play/pause,
	 * prev/next, seek + clock, rate, presenter monitor volume, stop.
	 *
	 * Compact dock styling: 13px/11px type, 8–10px radii, Phosphor
	 * `ph-*` icons, var(--…) tokens, OPAQUE surface (dock contract —
	 * `rgb(from var(--bg-surface) r g b / 1)`, no translucency).
	 * Controls are pure store calls; the engine manipulates the hidden
	 * source elements and the published captureStream follows.
	 */
	import { callStore } from "$lib/services/calls.svelte";
	import { mediaShareStore } from "$lib/services/calls/media-share.svelte";
	import { formatMediaTime, type MediaKind } from "$lib/services/calls/media-share-protocol";

	/** Playback-rate menu (viewers hear time-stretched captured audio). */
	const RATES: readonly number[] = [0.5, 1, 1.25, 1.5, 2];

	/** Phosphor glyph per media kind (strip + playlist rows). */
	const KIND_ICON: Record<MediaKind, string> = {
		video: "ph-video-camera",
		audio: "ph-music-notes",
		image: "ph-image",
		html: "ph-file-html",
		pdf: "ph-file-pdf",
	};

	function onPick(e: Event): void {
		const input = e.currentTarget as HTMLInputElement;
		if (!input.files || input.files.length === 0) return;
		void mediaShareStore.pickAndShare(input.files);
		input.value = ""; // allow re-picking the same file later
	}

	function onSeek(e: Event): void {
		mediaShareStore.seek(Number((e.currentTarget as HTMLInputElement).value));
	}

	function onRate(e: Event): void {
		mediaShareStore.setRate(Number((e.currentTarget as HTMLSelectElement).value));
	}

	function onVolume(e: Event): void {
		mediaShareStore.setVolume(Number((e.currentTarget as HTMLInputElement).value));
	}

	function togglePlay(): void {
		if (mediaShareStore.playing) {
			mediaShareStore.pause();
		} else {
			void mediaShareStore.play();
		}
	}

	/** The streaming item is a PDF — page navigation renders instead of seek. */
	const currentIsPdf = $derived(mediaShareStore.currentItem?.kind === "pdf");
</script>

<section class="ms-panel" aria-label="Media share presenter controls">
	<header class="ms-head">
		<span class="ph ph-broadcast ms-glyph" aria-hidden="true"></span>
		<span class="ms-title">Share media</span>
		<span class="ms-sub">
			{mediaShareStore.sharing ? "streaming · no upload" : "no upload · rides the call"}
		</span>
	</header>

	<label class="ms-pick">
		<span class="ph ph-plus-circle" aria-hidden="true"></span>
		{mediaShareStore.playlist.length > 0 ? "Replace files…" : "Choose files…"}
		<input
			class="ms-file"
			type="file"
			accept="video/*,audio/*,image/*,application/pdf,.pdf,text/html,.html,.htm"
			multiple
			onchange={onPick}
		/>
	</label>

	{#if mediaShareStore.error}
		<div class="ms-error" role="alert">
			<span class="ph ph-warning-circle" aria-hidden="true"></span>
			<span>{mediaShareStore.error}</span>
		</div>
	{/if}

	{#if mediaShareStore.playlist.length > 0}
		<div class="ms-list" role="listbox" aria-label="Playlist">
			{#each mediaShareStore.playlist as item (item.id)}
				<button
					class="ms-row"
					class:current={item.id === mediaShareStore.currentId}
					role="option"
					aria-selected={item.id === mediaShareStore.currentId}
					title="Stream “{item.name}”"
					onclick={() => void mediaShareStore.switchTo(item.id)}
				>
					<span class="ph {KIND_ICON[item.kind]}" aria-hidden="true"></span>
					<span class="ms-row-name">{item.name}</span>
					{#if item.id === mediaShareStore.currentId}
						<span class="ms-live">live</span>
					{/if}
				</button>
			{/each}
		</div>

		{#if currentIsPdf}
			<!-- PDF page navigation — re-renders the shared canvas; viewers
			     follow the published track. -->
			<div class="ms-pdf">
				<button
					class="ms-btn"
					onclick={() => void mediaShareStore.setPdfPage(mediaShareStore.pdfPage - 1)}
					disabled={mediaShareStore.pdfPage <= 1}
					title="Previous page"
					aria-label="Previous page"
				>
					<span class="ph ph-caret-left"></span>
				</button>
				<span class="ms-pdf-pos">
					page {mediaShareStore.pdfPage} / {mediaShareStore.pdfNumPages}
					· {Math.round(mediaShareStore.pdfZoom * 100)}%
				</span>
				<button
					class="ms-btn"
					onclick={() => void mediaShareStore.setPdfZoom(mediaShareStore.pdfZoom - 0.5)}
					disabled={mediaShareStore.pdfZoom <= 1}
					title="Zoom out (scroll at top edge goes to the previous page)"
					aria-label="Zoom out"
				>
					<span class="ph ph-magnifying-glass-minus"></span>
				</button>
				<button
					class="ms-btn"
					onclick={() => void mediaShareStore.setPdfZoom(mediaShareStore.pdfZoom + 0.5)}
					disabled={mediaShareStore.pdfZoom >= 4}
					title="Zoom in (then scroll / drag to pan)"
					aria-label="Zoom in"
				>
					<span class="ph ph-magnifying-glass-plus"></span>
				</button>
				<button
					class="ms-btn"
					onclick={() => void mediaShareStore.setPdfPage(mediaShareStore.pdfPage + 1)}
					disabled={mediaShareStore.pdfPage >= mediaShareStore.pdfNumPages}
					title="Next page"
					aria-label="Next page"
				>
					<span class="ph ph-caret-right"></span>
				</button>
			</div>
		{/if}

		<div class="ms-controls">
			<button
				class="ms-btn"
				onclick={() => void mediaShareStore.prev()}
				disabled={!mediaShareStore.canPrev}
				title="Previous"
				aria-label="Previous item"
			>
				<span class="ph ph-skip-back"></span>
			</button>
			<button
				class="ms-btn ms-play"
				onclick={togglePlay}
				disabled={!mediaShareStore.sharing}
				title={mediaShareStore.playing ? "Pause" : "Play"}
				aria-label={mediaShareStore.playing ? "Pause" : "Play"}
			>
				<span class={mediaShareStore.playing ? "ph ph-pause" : "ph ph-play"}></span>
			</button>
			<button
				class="ms-btn"
				onclick={() => void mediaShareStore.next()}
				disabled={!mediaShareStore.canNext}
				title="Next"
				aria-label="Next item"
			>
				<span class="ph ph-skip-forward"></span>
			</button>
			<span class="ms-clock">{formatMediaTime(mediaShareStore.t)} / {formatMediaTime(mediaShareStore.duration)}</span>
			<button
				class="ms-btn ms-stop"
				onclick={() => void mediaShareStore.stop()}
				disabled={!mediaShareStore.sharing}
				title="Stop sharing"
				aria-label="Stop sharing"
			>
				<span class="ph ph-x"></span>
			</button>
		</div>

		{#if !currentIsPdf}
		<input
			class="ms-seek"
			type="range"
			min="0"
			max={mediaShareStore.duration > 0 ? mediaShareStore.duration : 0}
			step="0.1"
			value={Math.min(mediaShareStore.t, mediaShareStore.duration || 0)}
			oninput={onSeek}
			disabled={mediaShareStore.duration === 0}
			aria-label="Seek"
		/>
		{/if}

		<div class="ms-extra">
			<label class="ms-knob" title="Playback speed — viewers hear the same rate">
				<span>speed</span>
				<select
					class="ms-rate"
					value={mediaShareStore.rate}
					onchange={onRate}
					disabled={mediaShareStore.duration === 0}
					aria-label="Playback speed"
				>
					{#each RATES as r (r)}
						<option value={r}>{r}×</option>
					{/each}
				</select>
			</label>
			<label
				class="ms-knob"
				title="Presenter monitor volume — viewers always hear the shared audio"
			>
				<span class="ph ph-speaker-high" aria-hidden="true"></span>
				<input
					class="ms-vol"
					type="range"
					min="0"
					max="1"
					step="0.05"
					value={mediaShareStore.volume}
					oninput={onVolume}
					aria-label="Presenter monitor volume"
				/>
			</label>
		</div>
	{:else}
		<p class="ms-hint">
			Pick a video, audio, image or self-contained HTML file — it streams to
			everyone in this call through the room itself (no upload, no screen-share
			dialog). PDFs need page rendering and are refused for now.
		</p>
	{/if}
</section>

<style>
	/* Dock surface → OPAQUE (user mandate; no frost behind a card that
	   sits on the already-opaque dock). 13px/11px type, 8–10px radii. */
	.ms-panel {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 10px 12px;
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		background: rgb(from var(--bg-surface) r g b / 1);
		color: var(--text-primary);
		font-size: 13px;
	}

	.ms-head {
		display: flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
	}
	.ms-glyph {
		color: var(--accent);
		font-size: 15px;
		flex-shrink: 0;
	}
	.ms-title {
		font-weight: 700;
		white-space: nowrap;
	}
	.ms-sub {
		font-size: 11px;
		color: var(--text-secondary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		margin-left: auto;
	}

	.ms-pick {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 6px 9px;
		border: 1px dashed var(--border-subtle);
		border-radius: 8px;
		color: var(--text-secondary);
		font-size: 12px;
		cursor: pointer;
		transition: border-color 0.12s, color 0.12s;
	}
	.ms-pick:hover {
		border-color: var(--accent);
		color: var(--text-primary);
	}
	.ms-file {
		/* the input itself stays out of sight; the label is the affordance */
		position: absolute;
		width: 1px;
		height: 1px;
		opacity: 0;
		pointer-events: none;
	}

	.ms-error {
		display: flex;
		align-items: flex-start;
		gap: 5px;
		padding: 6px 8px;
		border-radius: 8px;
		border: 1px solid rgba(244, 63, 94, 0.35);
		background: rgba(244, 63, 94, 0.08);
		color: #f43f5e;
		font-size: 11px;
		line-height: 1.45;
	}
	.ms-error .ph {
		flex-shrink: 0;
	}

	.ms-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
		max-height: 132px;
		overflow-y: auto;
	}
	.ms-row {
		display: flex;
		align-items: center;
		gap: 6px;
		width: 100%;
		padding: 5px 7px;
		border: 1px solid transparent;
		border-radius: 8px;
		background: transparent;
		color: var(--text-secondary);
		font-size: 12px;
		text-align: left;
		cursor: pointer;
	}
	.ms-row:hover {
		background: var(--bg-highlight, rgba(127, 127, 127, 0.12));
		color: var(--text-primary);
	}
	.ms-row.current {
		border-color: var(--accent);
		color: var(--text-primary);
		background: color-mix(in srgb, var(--accent) 14%, transparent);
	}
	.ms-row .ph {
		flex-shrink: 0;
		font-size: 14px;
		color: var(--accent);
	}
	.ms-row-name {
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.ms-live {
		margin-left: auto;
		flex-shrink: 0;
		font-size: 10px;
		font-weight: 700;
		letter-spacing: 0.04em;
		text-transform: uppercase;
		color: var(--accent);
	}

	.ms-controls {
		display: flex;
		align-items: center;
		gap: 4px;
	}
	.ms-btn {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 28px;
		height: 28px;
		padding: 0;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		background: var(--bg-highlight);
		color: var(--text-secondary);
		font-size: 14px;
		cursor: pointer;
		transition: color 0.12s, border-color 0.12s;
	}
	.ms-btn:hover:not(:disabled) {
		color: var(--text-primary);
		border-color: var(--border-default, var(--border-subtle));
	}
	.ms-btn:disabled {
		opacity: 0.4;
		cursor: default;
	}
	.ms-play {
		color: var(--accent);
		border-color: color-mix(in srgb, var(--accent) 45%, transparent);
	}
	.ms-stop:hover:not(:disabled) {
		color: #f43f5e;
		border-color: rgba(244, 63, 94, 0.45);
	}
	.ms-clock {
		margin-left: auto;
		font-size: 11px;
		color: var(--text-secondary);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}

	.ms-pdf {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 8px;
	}

	.ms-pdf-pos {
		font-size: 11px;
		color: var(--text-secondary);
		font-variant-numeric: tabular-nums;
	}

	.ms-seek {
		width: 100%;
		accent-color: var(--accent);
		cursor: pointer;
	}
	.ms-seek:disabled {
		cursor: default;
	}

	.ms-extra {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
	}
	.ms-knob {
		display: flex;
		align-items: center;
		gap: 5px;
		font-size: 11px;
		color: var(--text-secondary);
	}
	.ms-rate {
		max-width: 76px;
		padding: 2px 4px;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		background: var(--bg-highlight);
		color: var(--text-primary);
		font-size: 11px;
		cursor: pointer;
	}
	.ms-vol {
		width: 84px;
		accent-color: var(--accent);
		cursor: pointer;
	}

	.ms-hint {
		font-size: 11px;
		line-height: 1.5;
		color: var(--text-secondary);
	}
</style>
