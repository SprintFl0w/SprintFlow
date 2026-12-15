<script lang="ts">
	/**
	 * UnreadBadge — THE unread indicator pill (ONE MEANING, ONE LOOK,
	 * 2026-10): stream rows, DM rows and every other sidebar surface that
	 * doesn't already own the style (SidebarTopicRow renders its own).
	 * Mentioned-in-unread gets the darker fill + glow. Counts with a
	 * different meaning (open/incomplete tasks) never use this component.
	 */
	interface Props {
		/** Preformatted count text ("3", "99+"). */
		text: string;
		mention?: boolean;
		title?: string;
	}

	let { text, mention = false, title }: Props = $props();
</script>

<span class="unread-badge" class:mention={mention} {title}>{text}</span>

<style>
	.unread-badge {
		/* shared pill geometry — every badge (unread / mention / open tasks)
		   is the same height so rows never look ragged.
		   ONE MEANING, ONE LOOK (2026-10): the accent pill is THE unread
		   indicator everywhere — stream rows, sprint/backlog/COMPLETED topic
		   rows, DM rows, collapsed-rail dots — and nothing else may wear it.
		   Counts with a different meaning (open/incomplete tasks) keep the
		   quiet grey pill so the two can never be confused. */
		font-size: 10px;
		font-weight: 700;
		line-height: 1;
		height: 16px;
		padding: 0 6px;
		border-radius: 999px;
		background: var(--accent);
		color: white;
		min-width: 16px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
	}

	/* mentioned in unread content → same accent pill, darker fill + glow
	   (matches the @ highlight). 88% accent keeps white text ≥4.5:1 (plain
	   white-on-accent is 4.23:1) */
	.unread-badge.mention {
		background: color-mix(in srgb, var(--accent) 88%, black);
		color: white;
		box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 55%, transparent);
	}
</style>
