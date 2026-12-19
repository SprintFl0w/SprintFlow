import { sha256 } from "@noble/hashes/sha256";
import { getApiUrl } from "$lib/api/config";
import { hydrateSessionUser } from "$lib/services/session";
import { clearMobileSession, isNativeSession, requireSecureMobileApi, requireSecureUrl, saveMobileRefreshToken } from "$lib/services/native/secure-session";

const PENDING = "sprintflow-mobile-sso";
const CALLBACK = "tech.obsidian.sprint://auth/callback";
let processing = false;

function base64url(bytes: Uint8Array): string {
	return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function usesMobileSso(): boolean {
	return isNativeSession();
}

export async function startMobileSso(provider: string): Promise<void> {
	requireSecureMobileApi();
	const verifier = base64url(crypto.getRandomValues(new Uint8Array(32)));
	const challenge = base64url(sha256(new TextEncoder().encode(verifier)));
	const apiUrl = getApiUrl(`/auth/oauth/oidc/${provider}`);
	const params = new URLSearchParams({ mobile_challenge: challenge, mobile_api_origin: new URL(apiUrl).origin });
	const response = await fetch(`${apiUrl}?${params}`);
	const data = await response.json().catch(() => ({}));
	const url = data.authorizationUrl ?? data.authorization_url;
	if (!response.ok || !url) throw new Error(data.detail || "Could not start single sign-on.");
	requireSecureUrl(url);
	localStorage.setItem(PENDING, JSON.stringify({ verifier, provider, created: Date.now() }));
	try {
		const { Browser } = await import("@capacitor/browser");
		await Browser.open({ url });
	} catch (error) {
		localStorage.removeItem(PENDING);
		throw error;
	}
}

async function handleUrl(url: string): Promise<void> {
	if (processing || !url.startsWith(`${CALLBACK}?`)) return;
	// Older Android WebViews parse custom-scheme authorities as opaque paths.
	// The exact prefix check above validates the callback without relying on
	// that inconsistent URL.host behavior.
	const query = url.slice(CALLBACK.length + 1);
	if (query.includes("#")) return;
	const params = new URLSearchParams(query);
	let pending: { verifier: string; provider: string; created: number };
	try {
		pending = JSON.parse(localStorage.getItem(PENDING) || "null");
		if (!pending?.verifier || Date.now() - pending.created > 10 * 60_000) return;
	} catch { return; }
	processing = true;
	let savedRefresh = false;
	try {
		const { Browser } = await import("@capacitor/browser");
		await Browser.close().catch(() => {});
		if (params.has("error")) throw new Error(params.get("message") || "Single sign-on failed.");
		const code = params.get("code");
		if (!code) throw new Error("Missing sign-in handoff.");
		const response = await fetch(getApiUrl("/auth/oauth/oidc/mobile/exchange"), {
			method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ code, verifier: pending.verifier }),
		});
		const data = await response.json().catch(() => ({}));
		if (!response.ok || !data.accessToken || !data.refreshToken) throw new Error(data.detail || "Could not complete single sign-on.");
		await saveMobileRefreshToken(data.refreshToken);
		savedRefresh = true;
		localStorage.setItem("token", data.accessToken);
		const user = await hydrateSessionUser(data.accessToken);
		if (localStorage.getItem("token") !== data.accessToken) {
			// A later session now owns the secure store; do not clear it.
			savedRefresh = false;
			return;
		}
		if (!user) {
			localStorage.removeItem("token");
			throw new Error("Could not load your profile.");
		}
		localStorage.removeItem(PENDING);
		// A stale SSO-callback stash would bounce the app back through the
		// callback instead of into it — treat it as absent (dashboard fallback).
		const stashed = localStorage.getItem("sprintflow-last-route");
		const route = stashed && !stashed.startsWith("/auth/") ? stashed : null;
		window.location.assign(route && route.startsWith("/") && !route.startsWith("//") ? route : "/dashboard");
	} catch (error) {
		if (savedRefresh) await clearMobileSession().catch(() => {});
		localStorage.removeItem(PENDING);
		window.dispatchEvent(new CustomEvent("sprintflow-mobile-sso-error", { detail: error instanceof Error ? error.message : "Single sign-on failed." }));
	} finally { processing = false; }
}

export async function installMobileSso(): Promise<() => void> {
	if (!usesMobileSso()) return () => {};
	const { App } = await import("@capacitor/app");
	const listener = await App.addListener("appUrlOpen", ({ url }) => { void handleUrl(url); });
	const launch = await App.getLaunchUrl();
	if (launch?.url) void handleUrl(launch.url);
	return () => { void listener.remove(); };
}
