/**
 * UI preference persistence — namespaced localStorage for UI toggles and
 * other client-side settings that should survive a reload.
 *
 * Every key lives under the `sprintflow.ui.` namespace. All accessors are
 * try/catch-wrapped: private-mode / disabled storage degrades to the
 * fallback instead of breaking the component that asked.
 *
 * Conventions:
 * - booleans are stored as "1" / "0";
 * - enumerated values are validated by the caller against its own union
 *   before use (stored values can predate a rename);
 * - NOT for auth/session data (token/user live under their own keys) and
 *   not for server-synced settings (notification sound prefs write their
 *   own localStorage namespace in `utils/sound.ts`).
 */
const NS = "sprintflow.ui.";

export function uiPrefGet(key: string, fallback: string): string {
	try {
		const raw = localStorage.getItem(NS + key);
		return raw === null ? fallback : raw;
	} catch {
		return fallback;
	}
}

export function uiPrefSet(key: string, value: string): void {
	try {
		localStorage.setItem(NS + key, value);
	} catch {
		/* storage unavailable — the in-memory state still works */
	}
}

export function uiPrefBool(key: string, fallback: boolean): boolean {
	return uiPrefGet(key, fallback ? "1" : "0") === "1";
}

export function uiPrefSetBool(key: string, value: boolean): void {
	uiPrefSet(key, value ? "1" : "0");
}

/** Enum-valued pref: returns the stored value only when it is still one
    of the allowed entries (stale/renamed values fall back). */
export function uiPrefEnum<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
	const raw = uiPrefGet(key, fallback);
	return (allowed as readonly string[]).includes(raw) ? (raw as T) : fallback;
}

export function uiPrefSetEnum<T extends string>(key: string, value: T): void {
	uiPrefSet(key, value);
}
