<!--
	Profile page (/profile/[userId]) — community edition.

	Timesheets, points and payroll are part of the SprintFlow Enterprise
	edition, so the work tiles, activity chart, calendar, points ledger,
	duty log and payslips live there. The community page keeps the identity
	header and resolves the member from the coalesced /users/public cache —
	no enterprise API calls.
-->
<script lang="ts">
	import { page } from "$app/stores";
	import { authApi } from "$lib/services/api";
	import type { User } from "$lib/types";
	// App chrome (Sidebar/TopBar) is owned by the (dashboard) root layout and
	// persists across navigations — this page renders content only.

	let userId = $derived.by(() => {
		const u = $page.params.userId;
		return Array.isArray(u) ? u[0] : u;
	});

	let user = $state<User | null>(null);
	let loading = $state(true);
	let errorStatus = $state(0);

	function initials(name: string): string {
		return name
			.split(/\s+/)
			.filter(Boolean)
			.slice(0, 2)
			.map((p) => p[0]?.toUpperCase() ?? "")
			.join("");
	}

	async function load(): Promise<void> {
		if (!userId) return;
		loading = true;
		errorStatus = 0;
		try {
			const users = await authApi.getAllUsers();
			user = users.find((u) => u.id === userId) ?? null;
			if (!user) errorStatus = 404;
		} catch {
			user = null;
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		void userId;
		void load();
	});
</script>

<div class="profile-page">
	<div class="profile-content">
		{#if loading}
			<div class="profile-loading">Loading profile…</div>
		{:else if !user}
			<div class="profile-refusal">
				<i class="ph ph-user-minus"></i>
				<p>
					{errorStatus === 404 ? "User not found." : "This profile is not available right now."}
				</p>
			</div>
		{:else}
			<!-- ── identity header ─────────────────────────────────────────── -->
			<header class="p-head">
				<div class="p-avatar">
					{#if user.avatar_url}
						<img src={user.avatar_url} alt={user.name} />
					{:else}
						<span>{initials(user.name)}</span>
					{/if}
				</div>
				<div class="p-identity">
					<h1>{user.name}</h1>
					<p class="p-sub">
						{#if user.username}<span class="p-username">@{user.username}</span>{/if}
						{#if user.joined_at}
							<span class="p-joined">joined {new Date(user.joined_at).toLocaleDateString(undefined, { month: "short", year: "numeric" })}</span>
						{/if}
					</p>
				</div>
			</header>
		{/if}
	</div>
</div>

<style>
	/* Page root — scrolls inside the hoisted shell's content area. */
	.profile-page {
		height: 100%;
		overflow-y: auto;
	}

	.profile-content {
		padding: 26px 32px 56px;
		display: flex;
		flex-direction: column;
		gap: 16px;
		max-width: 1160px;
		margin: 0 auto;
		width: 100%;
		box-sizing: border-box;
	}

	.profile-loading,
	.profile-refusal {
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 10px;
		color: var(--text-tertiary);
		font-size: 12.5px;
		padding: 60px 0;
		text-align: center;
	}

	.profile-refusal i {
		font-size: 30px;
		color: var(--text-tertiary);
	}

	.profile-refusal p {
		margin: 0;
		max-width: 420px;
		line-height: 1.5;
	}

	/* ── identity ─────────────────────────────────────────────────────── */
	.p-head {
		display: flex;
		align-items: center;
		gap: 16px;
		flex-wrap: wrap;
	}

	.p-avatar {
		position: relative;
		width: 64px;
		height: 64px;
		border-radius: var(--rounded-lg, 8px);
		overflow: hidden;
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		display: grid;
		place-items: center;
		flex-shrink: 0;
	}

	.p-avatar img {
		width: 100%;
		height: 100%;
		object-fit: cover;
	}

	.p-avatar span {
		font-size: 22px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-secondary);
	}

	.p-identity h1 {
		margin: 0;
		font-size: 19px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-primary);
		letter-spacing: -0.01em;
	}

	.p-sub {
		margin: 4px 0 0;
		font-size: 11.5px;
		color: var(--text-tertiary);
		display: flex;
		gap: 10px;
		flex-wrap: wrap;
	}

	.p-username {
		color: var(--accent);
	}

	@media (max-width: 767px) {
		.profile-content {
			padding: 18px 16px 40px;
		}

		.p-identity h1,
		.p-username {
			font-size: 16px;
		}
	}
</style>
