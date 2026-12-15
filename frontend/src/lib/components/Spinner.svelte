<!--
	Spinner.svelte — THE shared loading spinner.

	Replaces the 5 hand-rolled border spinners (each with its own
	@keyframes spin) and the 6 local icon-spin classes. Colors default to
	theme tokens; pass color="white" for on-accent surfaces.

	Usage:
		<Spinner />                        inline 16px ring
		<Spinner size={40} stroke={3} />   page-level loader
		<Spinner color="white" size={14} /> inside an accent button
-->
<script lang="ts">
	interface Props {
		/** Ring diameter in px. */
		size?: number;
		/** Border thickness in px. Defaults to size-proportional. */
		stroke?: number;
		/** CSS color or "white" for on-accent surfaces. */
		color?: string;
		/** Speed in seconds. */
		duration?: number;
	}

	let { size = 16, stroke, color, duration = 0.8 }: Props = $props();

	const ring = $derived(stroke ?? Math.max(2, Math.round(size / 14)));
	const ringColor = $derived(color === "white" ? "white" : (color ?? "var(--accent)"));
	const track = $derived(color === "white" ? "rgba(255,255,255,0.35)" : "var(--border-default)");
</script>

<span
	class="sf-spinner"
	style="width:{size}px;height:{size}px;border-width:{ring}px;border-color:{track};border-top-color:{ringColor};animation-duration:{duration}s"
	role="status"
	aria-label="Loading"
></span>

<style>
	.sf-spinner {
		display: inline-block;
		flex-shrink: 0;
		border-style: solid;
		border-radius: 50%;
		animation: sf-rotate 0.8s linear infinite;
	}

	@keyframes sf-rotate {
		to {
			transform: rotate(360deg);
		}
	}
</style>
