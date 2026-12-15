/**
 * copy-ffmpeg-assets.mjs — stage the ffmpeg.wasm UMD runtime into static/ffmpeg/.
 *
 * The video→WebM converter runs ffmpeg IN THE BROWSER (wasm, 2026-10). The
 * ~31 MB core must never live in git: it ships as npm deps and this script
 * copies the runtime files into the static dir (served at /ffmpeg/…, copied
 * into the adapter-static build). Wired as predev/prebuild so dev and prod
 * builds both have the assets; the browser only downloads them when a user
 * actually clicks "Convert to WebM".
 *
 * Sources:
 *   node_modules/@ffmpeg/ffmpeg/dist/umd/ffmpeg.js      — the FFmpeg class
 *   node_modules/@ffmpeg/ffmpeg/dist/umd/*.ffmpeg.js    — its worker chunk
 *   node_modules/@ffmpeg/core/dist/umd/ffmpeg-core.js   — the wasm loader
 *   node_modules/@ffmpeg/core/dist/umd/ffmpeg-core.wasm — the ffmpeg binary
 */
import { copyFileSync, mkdirSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const src = (p) => path.join(root, "node_modules", ...p);
const outDir = path.join(root, "static", "ffmpeg");
mkdirSync(outDir, { recursive: true });

const ffmpegPkg = src(["@ffmpeg", "ffmpeg", "dist", "umd"]);
const corePkg = src(["@ffmpeg", "core", "dist", "umd"]);

copyFileSync(path.join(ffmpegPkg, "ffmpeg.js"), path.join(outDir, "ffmpeg.js"));
// the UMD wrapper resolves its worker chunk RELATIVE to itself (webpack
// chunk loading), so the chunk keeps its original (version-hashed) name —
// the loader only ever references ffmpeg.js explicitly.
for (const f of readdirSync(ffmpegPkg)) {
	if (f.endsWith(".ffmpeg.js") && !f.endsWith(".map")) {
		copyFileSync(path.join(ffmpegPkg, f), path.join(outDir, f));
		console.log(`copied ${f}`);
	}
}
copyFileSync(path.join(corePkg, "ffmpeg-core.js"), path.join(outDir, "ffmpeg-core.js"));
copyFileSync(path.join(corePkg, "ffmpeg-core.wasm"), path.join(outDir, "ffmpeg-core.wasm"));
console.log("ffmpeg.wasm assets staged in static/ffmpeg/");
