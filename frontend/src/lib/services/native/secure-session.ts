import { Capacitor, registerPlugin } from "@capacitor/core";
import { IS_MOBILE, getApiUrl } from "$lib/api/config";
import { stopAndroidBackgroundNotifications } from "$lib/services/native/background-notifications";

interface SecureSessionPlugin {
	set(options: { value: string }): Promise<void>;
	get(): Promise<{ value?: string }>;
	clear(): Promise<void>;
	refresh(options: { endpoint: string }): Promise<{ accessToken: string }>;
	take(): Promise<{ value?: string }>;
}
const store = registerPlugin<SecureSessionPlugin>("SecureSession");
let pendingRefresh: Promise<string> | null = null;

export class MobileSessionExpiredError extends Error {}

export function isNativeSession(): boolean {
	return IS_MOBILE && Capacitor.isNativePlatform();
}

/** Credentials must not cross an unencrypted network; allow local testing. */
export function requireSecureMobileApi(): void {
	if (!isNativeSession()) return;
	requireSecureUrl(getApiUrl("/access/login"));
}

export function requireSecureUrl(value: string): void {
	const url = new URL(value);
	const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
	if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) {
		throw new Error("Mobile sign-in requires HTTPS.");
	}
}

export async function saveMobileRefreshToken(token: string): Promise<void> {
	if (!token) throw new Error("No refresh token was returned.");
	await store.set({ value: token });
}

async function doMobileRefresh(): Promise<string> {
	requireSecureMobileApi();
	if (Capacitor.getPlatform() === "android") {
		try {
			return (await store.refresh({ endpoint: getApiUrl("/access/mobile/refresh") })).accessToken;
		} catch (error) {
			if ((error as { code?: string }).code === "SESSION_EXPIRED") {
				await stopAndroidBackgroundNotifications().catch(() => {});
				throw new MobileSessionExpiredError("Your session has expired. Please sign in again.");
			}
			throw error;
		}
	}
	const { value } = await store.get();
	if (!value) throw new MobileSessionExpiredError("Your session has expired. Please sign in again.");
	const controller = new AbortController();
	const timeout = setTimeout(() => controller.abort(), 10000);
	let response: Response;
	try {
		response = await fetch(getApiUrl("/access/mobile/refresh"), {
			method: "POST", headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ refresh_token: value }), signal: controller.signal,
		});
	} finally { clearTimeout(timeout); }
	if (response.status === 401 || response.status === 403) {
		await store.clear();
		throw new MobileSessionExpiredError("Your session has expired. Please sign in again.");
	}
	if (!response.ok) throw new Error("Your session could not be refreshed.");
	const data = await response.json();
	if (!data.access_token || !data.refresh_token) throw new Error("Invalid refresh response.");
	await saveMobileRefreshToken(data.refresh_token);
	return data.access_token;
}

export function refreshMobileSession(): Promise<string> {
	if (!pendingRefresh) {
		pendingRefresh = doMobileRefresh().finally(() => { pendingRefresh = null; });
	}
	return pendingRefresh;
}

export async function clearMobileSession(): Promise<void> {
	if (!isNativeSession()) return;
	await stopAndroidBackgroundNotifications().catch((error) => console.warn("Could not stop background notifications", error));
	// Let any rotation finish first so logout revokes the newest token rather
	// than allowing a late refresh to restore credentials after sign-out.
	if (pendingRefresh) await pendingRefresh.catch(() => {});
	const { value } = Capacitor.getPlatform() === "android" ? await store.take() : await store.get();
	if (Capacitor.getPlatform() !== "android") await store.clear();
	if (!value) return;
	const controller = new AbortController();
	const timeout = setTimeout(() => controller.abort(), 5000);
	try {
		requireSecureMobileApi();
		const response = await fetch(getApiUrl("/access/mobile/logout"), {
			method: "POST", headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ refresh_token: value }), signal: controller.signal,
		});
		if (!response.ok) throw new Error("Could not revoke the remote session.");
	} finally { clearTimeout(timeout); }
}
