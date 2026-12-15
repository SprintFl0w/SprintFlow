import { sveltekit } from "@sveltejs/kit/vite";
import { defineConfig, loadEnv } from "vite";
import http from "node:http";
import https from "node:https";

// Backend target — override with SPRINTFLOW_API_TARGET when testing
// against a different backend instance (e.g. port 8010 while 8000 runs).
const API_TARGET = process.env.SPRINTFLOW_API_TARGET ?? "http://localhost:8000";
const WS_TARGET = API_TARGET.replace(/^http/, "ws");
// Public UI port — override with SPRINTFLOW_UI_PORT when the dev server
// runs on a different port, so the HMR websocket connects to the right one.
const UI_PORT = Number(process.env.SPRINTFLOW_UI_PORT ?? 3006);

// F7 v3 perf: keep upstream connections alive. The default agent opens a
// fresh TCP connection to the backend per proxied request, and the first
// request on every new DB session re-plans every distinct SQL statement in
// Postgres (asyncpg caches prepared statements per connection) — hundreds
// of ms per page load, every time.
const keepAliveAgentOptions = { keepAlive: true, maxSockets: 12 };
const httpAgent = new http.Agent(keepAliveAgentOptions);
const httpsAgent = new https.Agent(keepAliveAgentOptions);

export default defineConfig(({ mode }) => ({
	plugins: [sveltekit()],
	// Capacitor Android can ship with an older system WebView until the
	// device updates it. Keep the web/PWA bundle's existing target unchanged.
	...((process.env.VITE_IS_MOBILE ?? loadEnv(mode, process.cwd(), "VITE_").VITE_IS_MOBILE) === "true"
		? { build: { target: ["chrome83", "safari15"] } }
		: {}),
	server: {
		host: "0.0.0.0",
		port: UI_PORT,
		strictPort: true,
		// Allow access via avahi mDNS hostnames (caddy-mdns proxy)
		allowedHosts: ["sprintflow.local", "localhost"],
		hmr: {
			// The client derives the HMR host from the page URL; the port must
			// match the dev server port the browser actually uses.
			clientPort: UI_PORT,
		},
		proxy: {
		"/api": {
			target: API_TARGET,
			changeOrigin: true,
			agent: API_TARGET.startsWith("https") ? httpsAgent : httpAgent,
		},
		// Pass the /ws prefix through unchanged; a path in the target would
		// double it (/ws//ws/...) and the backend would reject the upgrade.
		"/ws": {
			target: WS_TARGET,
			ws: true,
			changeOrigin: true,
		},
	},
		// REMOVED: the proxy block. Caddy is now handling /api and /ws.
	},
}));

// import { sveltekit } from "@sveltejs/kit/vite";
// import { defineConfig } from "vite";

// export default defineConfig({
// 	plugins: [sveltekit()],
// 	server: {
// 		host: "0.0.0.0",
// 		port: 3006,
// 		hmr: {
// 			host: '192.168.1.133',      // Match this to your Caddy public domain if different
// 			clientPort: 443,        // Instructs Vite client to connect to the HTTPS port
// 		},
// 		proxy: {
// 			"/api": {
// 				target: "http://localhost:8000",
// 				changeOrigin: true,
// 			},
// 			"/ws": {
// 				target: "ws://localhost:8000",
// 				ws: true,
// 			},
// 		},
// 	},
// });
