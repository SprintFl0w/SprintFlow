<!--
	UploadJobRow — ONE file's upload row on a composer (ATT-010/011).

	Both composers (chat + lobby) stage through the same `AttachmentManager`, so
	they show the same board: real bytes moved while the request runs, Cancel
	while it is live, Retry when a failure could still be rescued, Dismiss when
	it cannot. The rules themselves live in `utils/upload-jobs`; this component
	only renders them, and the chip language matches `.pending-chip` so the row
	reads as part of the composer rather than a table dropped into it.
-->
<script lang="ts">
	import { jobPercent, type UploadJob } from "$lib/utils/upload-jobs";

	interface Props {
		job: UploadJob;
		oncancel: () => void;
		onretry: () => void;
		ondismiss: () => void;
	}

	let { job, oncancel, onretry, ondismiss }: Props = $props();

	/** Still waiting or in flight — cancellable, worth a bar. */
	const live = $derived(job.state === "queued" || job.state === "uploading");
	/** A network/5xx failure: another attempt could actually help. */
	const retryable = $derived(job.state === "error" && job.retryable);
	/** Nothing left to try: the row only goes away by hand. */
	const dismissible = $derived(
		job.state === "cancelled" || (job.state === "error" && !job.retryable),
	);
	const percent = $derived(jobPercent(job));
	const stateLabel = $derived(
		job.state === "done"
			? "100%"
			: job.state === "error"
				? "failed"
				: job.state === "cancelled"
					? "cancelled"
					: `${percent}%`,
	);
</script>

<div class="upload-job" data-state={job.state} role="status">
	<i
		class="ph {job.state === "error" ? "ph-warning" : "ph-cloud-arrow-up"} job-icon"
		class:spinning={live}
		aria-hidden="true"
	></i>
	<span class="job-name" title={job.error ?? job.name}>{job.name}</span>
	{#if live}
		<span
			class="job-bar"
			role="progressbar"
			aria-label="Upload progress for {job.name}"
			aria-valuemin={0}
			aria-valuemax={100}
			aria-valuenow={percent}
		>
			<span class="job-bar-fill" style={`width: ${percent}%`}></span>
		</span>
	{/if}
	<span class="job-state">{stateLabel}</span>
	{#if live}
		<button
			class="job-btn"
			type="button"
			title="Cancel upload"
			aria-label="Cancel {job.name}"
			onclick={oncancel}
		><i class="ph ph-x" aria-hidden="true"></i></button>
	{:else if retryable}
		<button
			class="job-btn"
			type="button"
			title="Retry upload"
			aria-label="Retry {job.name}"
			onclick={onretry}
		><i class="ph ph-arrows-clockwise" aria-hidden="true"></i></button>
	{:else if dismissible}
		<button
			class="job-btn"
			type="button"
			title="Dismiss"
			aria-label="Dismiss {job.name}"
			onclick={ondismiss}
		><i class="ph ph-x-circle" aria-hidden="true"></i></button>
	{/if}
</div>

<style>
	.upload-job {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 9.5px;
		color: var(--text-primary);
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 2px 9px;
		max-width: 300px;
		min-width: 0;
	}

	.upload-job[data-state="error"] {
		color: var(--status-blocked);
	}

	.upload-job[data-state="cancelled"],
	.upload-job[data-state="queued"] {
		color: var(--text-tertiary);
	}

	.job-icon {
		flex-shrink: 0;
		font-size: 12px;
	}

	.job-icon.spinning {
		animation: upload-job-spin 1.1s linear infinite;
	}

	@keyframes upload-job-spin {
		to {
			transform: rotate(360deg);
		}
	}

	.job-name {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		max-width: 150px;
	}

	/* Real bytes: the bar is the progress, the label is the number. */
	.job-bar {
		flex-shrink: 0;
		width: 42px;
		height: 3px;
		border-radius: 999px;
		background: var(--bg-highlight);
		overflow: hidden;
	}

	.job-bar-fill {
		display: block;
		height: 100%;
		border-radius: 999px;
		background: var(--accent);
		transition: width 0.2s ease-out;
	}

	.job-state {
		flex-shrink: 0;
		color: var(--text-tertiary);
		font-size: 8.5px;
	}

	.upload-job[data-state="error"] .job-state {
		color: var(--status-blocked);
	}

	.job-btn {
		flex-shrink: 0;
		display: flex;
		align-items: center;
		justify-content: center;
		width: 16px;
		height: 16px;
		padding: 0;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 10px;
		border-radius: 4px;
		cursor: pointer;
	}

	.job-btn:hover {
		color: var(--accent);
	}

	.upload-job[data-state="error"] .job-btn:hover {
		color: var(--status-blocked);
	}
	@media (max-width: 767px) {
		.upload-job {
			display: grid;
			grid-template-columns: 14px minmax(0, 1fr) auto 28px;
			width: 100%;
			max-width: min(300px, 100%);
			box-sizing: border-box;
			border-radius: 8px;
		}
		.job-icon { grid-column: 1; grid-row: 1 / 3; }
		.job-name { grid-column: 2 / 5; grid-row: 1; max-width: none; white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.job-bar { grid-column: 2; grid-row: 2; width: 100%; }
		.job-state { grid-column: 3; grid-row: 2; }
		.job-btn { grid-column: 4; grid-row: 2; width: 28px; height: 28px; }
	}
</style>
