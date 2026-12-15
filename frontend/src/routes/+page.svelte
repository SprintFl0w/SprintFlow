<script lang="ts">
	import { browser } from "$app/environment";
	import { goto } from "$app/navigation";

	if (browser) {
		const token = localStorage.getItem("token");
		const currentPath = window.location.pathname;

		// Prevent redirect loop
		if (!token) {
			if (currentPath !== "/login") {
				goto("/login", { replaceState: true });
			}
		} else if (currentPath === "/login" || currentPath === "/") {
			goto("/dashboard", { replaceState: true });
		}
	}
</script>

<!-- Bare redirect shell: it paints nothing and immediately routes to
     /login or /dashboard. (The old centered spinner styles were dead —
     this page renders no markup.) -->

