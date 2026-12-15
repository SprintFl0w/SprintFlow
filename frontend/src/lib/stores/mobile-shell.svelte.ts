/**
 * mobile-shell.svelte.ts — state for the MOBILE app shell (≤767px).
 *
 * On phones the sidebar is an OFF-CANVAS DRAWER (not a permanent column):
 * the TopBar hamburger toggles it, the backdrop tap and every navigation
 * close it. Desktop ignores every flag here — the sidebar keeps its own
 * expanded/rail modes.
 *
 * Consumed by: TopBar (hamburger), Sidebar (drawer + backdrop), the
 * dashboard layout (safe-area padding reads CSS vars, not this store).
 */
class MobileShellState {
	sidebarOpen = $state(false);

	openSidebar() {
		this.sidebarOpen = true;
	}

	closeSidebar() {
		this.sidebarOpen = false;
	}

	toggleSidebar() {
		this.sidebarOpen = !this.sidebarOpen;
	}
}

export const mobileShell = new MobileShellState();
