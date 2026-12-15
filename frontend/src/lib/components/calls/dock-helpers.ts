/**
 * Pure helpers for CallDock — no state, no side effects (the clipboard
 * write in the dock wraps `buildInviteUrl`, which is the only window touch).
 */
import { truncateCallLabel, type LiveCall } from "$lib/services/calls.svelte";

/** Display name for a row of the dock's multi-call list. */
export function dockRowName(call: LiveCall): string {
	if (call.isDm) return truncateCallLabel(call.label) || "Direct message";
	if (call.topicId) return truncateCallLabel(call.label) || "Topic call";
	return call.label || "Lobby call";
}

/**
 * `{origin}{path}?call=<mode>` — the invite URL the stream layout
 * auto-joins once and then strips (no reload).
 */
export function buildInviteUrl(mode: string): string {
	return `${window.location.origin}${window.location.pathname}?call=${mode}`;
}

/**
 * Copy the invite URL to the clipboard — shared by the dock header AND
 * the side rail's copy-link button (the maximized theater covers the app
 * rail, so the rail is the copy surface in stage views).
 */
export function copyInviteUrl(mode: string): void {
	navigator.clipboard?.writeText(buildInviteUrl(mode)).catch(() => {});
}

export interface NoiseSuppressionInfo {
	loading: boolean;
	error: string;
	enabled: boolean;
}

/** Tooltip / aria-label for the AI noise-suppression dock control. */
export function noiseSuppressionTitle(ns: NoiseSuppressionInfo): string {
	if (ns.loading) return "Loading noise suppression…";
	if (ns.error) return `Noise suppression failed: ${ns.error}`;
	return ns.enabled
		? "Noise suppression ON — AI filters background noise from your mic"
		: "Noise suppression OFF — click to filter background noise from your mic";
}
