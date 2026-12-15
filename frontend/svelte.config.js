import adapter from "@sveltejs/adapter-static";
import { vitePreprocess } from "@sveltejs/vite-plugin-svelte";

/** @type {import('@sveltejs/kit').Config} */
const config = {
	preprocess: vitePreprocess(),
	kit: {
		// Production build: pure static SPA. All routes are client-rendered
		// (no load functions anywhere); `fallback` gives SPA deep-linking.
		adapter: adapter({
			fallback: "index.html",
			pages: "build",
			assets: "build",
		}),
	},
};

export default config;
