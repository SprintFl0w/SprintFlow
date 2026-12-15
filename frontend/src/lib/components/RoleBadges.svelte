<script lang="ts">
	/**
	 * RoleBadges — identity badges for a user, ranked loudest-last:
	 *   👑 SU  (gold)   — platform superuser
	 *   ★ OW  (teal)   — owns this stream
	 *   ◆ AD  (violet) — admin of a team assigned to this stream
	 *
	 * COMPACT LANGUAGE (2026-09-30): one tiny chip per role = single icon
	 * + at most 2 characters. The full role name lives in the hover
	 * tooltip. Long worded chips used to crowd sender names and, in the
	 * subscriber list, squeeze the name row to nothing — badges must stay
	 * small enough to sit INLINE before a name without ever replacing it.
	 *
	 * These are IDENTITY, not attention: quiet outline chips in the badge
	 * language of the demoted BOT badge — colored text, plain border, no
	 * fill, no glow. They answer "who am I talking to", they never demand
	 * a click.
	 */
	interface Props {
		userId?: string | null;
		/** Platform superuser flag (any casing the API uses). */
		isSuperuser?: boolean | null;
		/** The owning stream's owner id, when the surface knows it. */
		streamOwnerId?: string | null;
		/** Ids holding the ADMIN role on teams assigned to this stream. */
		teamAdminIds?: string[] | ReadonlySet<string> | null;
	}

	let { userId = null, isSuperuser = false, streamOwnerId = null, teamAdminIds = null }: Props = $props();

	const isSuper = $derived(!!isSuperuser);
	const isOwner = $derived(!!userId && !!streamOwnerId && userId === streamOwnerId);
	const isTeamAdmin = $derived.by(() => {
		if (!userId || !teamAdminIds) return false;
		return Array.isArray(teamAdminIds)
			? teamAdminIds.includes(userId)
			: teamAdminIds.has(userId);
	});
</script>

{#if isSuper || isOwner || isTeamAdmin}
	<span class="role-badges">
		{#if isSuper}<span class="role-badge superuser" title="Platform superuser">👑 SU</span>{/if}
		{#if isOwner}<span class="role-badge owner" title="Owns this stream">★ OW</span>{/if}
		{#if isTeamAdmin}<span class="role-badge admin" title="Admin of a team assigned to this stream">◆ AD</span>{/if}
	</span>
{/if}

<style>
	.role-badges {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		flex-wrap: wrap;
		min-width: 0;
	}

	.role-badge {
		font-size: 7px;
		font-weight: 700;
		letter-spacing: 0.04em;
		border-radius: 4px;
		padding: 0.5px 1px;
		line-height: 1.2;
		white-space: nowrap;
		background: transparent;
		border: 1px solid var(--border-default);
	}

	/* Gold — platform admin. Distinct hue, still outline-quiet. */
	.role-badge.superuser {
		color: #d4a72c;
		border-color: color-mix(in srgb, #d4a72c 45%, transparent);
	}

	/* Teal — stream owner. */
	.role-badge.owner {
		color: var(--status-completed, #34d399);
		border-color: color-mix(in srgb, var(--status-completed, #34d399) 40%, transparent);
	}

	/* Violet — team admin (theme accent family, dimmed). */
	.role-badge.admin {
		color: var(--accent);
		opacity: 0.85;
		border-color: color-mix(in srgb, var(--accent) 40%, transparent);
	}
</style>
