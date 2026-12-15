<!--
	Admin → Timesheets — community edition.

	Timesheets are part of the SprintFlow Enterprise edition: this route
	renders a locked state instead of the admin timesheet console. The
	nav entry stays visible (see routes/admin/+layout.svelte) so the
	upgrade path is discoverable.
-->
<script lang="ts">
	// No API calls — the enterprise endpoints do not exist in this edition.
</script>

<div class="locked-page">
	<div class="locked-card">
		<span class="locked-icon"><i class="ph ph-lock-simple" aria-hidden="true"></i></span>
		<h1>Timesheets</h1>
		<p>
			Timesheets are part of the <strong>SprintFlow Enterprise</strong> edition.
			Check-ins, work signals and the duty log are managed there.
		</p>
		<a class="locked-back" href="/admin">
			<i class="ph ph-arrow-left" aria-hidden="true"></i>
			Back to Admin
		</a>
	</div>
</div>

<style>
	.locked-page {
		height: 100%;
		display: grid;
		place-items: center;
		padding: 40px 24px;
		box-sizing: border-box;
	}

	.locked-card {
		max-width: 460px;
		width: 100%;
		text-align: center;
		background: var(--bg-surface, var(--bg-highlight));
		border: 1px solid var(--border-subtle);
		border-radius: var(--rounded-lg, 8px);
		padding: 36px 32px;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 10px;
	}

	.locked-icon {
		font-size: 26px;
		color: var(--text-tertiary);
	}

	.locked-card h1 {
		margin: 0;
		font-size: 17px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-primary);
		letter-spacing: -0.01em;
	}

	.locked-card p {
		margin: 0;
		font-size: 12.5px;
		line-height: 1.6;
		color: var(--text-tertiary);
	}

	.locked-back {
		margin-top: 10px;
		display: inline-flex;
		align-items: center;
		gap: 7px;
		font-size: 12px;
		font-weight: var(--font-medium, 500);
		color: var(--accent);
		text-decoration: none;
		border: 1px solid color-mix(in srgb, var(--accent) 40%, transparent);
		border-radius: var(--rounded-sm, 4px);
		padding: 8px 14px;
	}

	.locked-back:hover {
		background: color-mix(in srgb, var(--accent) 12%, transparent);
	}
</style>
