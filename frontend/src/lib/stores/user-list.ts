import { writable } from "svelte/store";
import { uiPrefBool, uiPrefSetBool } from "$lib/utils/ui-prefs";

/**
 * Right-side user list panel visibility — a shared writable so the TopBar
 * toggle and the stream layout stay in sync, PERSISTED across reloads
 * (localStorage `sprintflow.ui.userListPanel`). DM topics hide the panel
 * at the render site regardless of this value.
 */
const stored = typeof localStorage !== "undefined" ? uiPrefBool("userListPanel", false) : false;

export const showUserListPanel = writable<boolean>(stored);

showUserListPanel.subscribe((v) => uiPrefSetBool("userListPanel", v));

export function toggleUserListPanel() {
	showUserListPanel.update(v => !v);
}

export function closeUserListPanel() {
	showUserListPanel.set(false);
}

/**
 * The right panel is a TABBED DOCK (2026-10-01): Topic | Users |
 * Activities, with the CallDock reserving the bottom while a call is
 * live. `topic` holds the docked topic (see the docked-topic store),
 * `users` the classic user/member list, `activities` the stream
 * activity feed.
 */
export type UserListTab = "topic" | "users" | "activities";

export const userListTab = writable<UserListTab>("users");

/** Switch tab AND open the panel in one call (used by the topic
 *  header's Dock button — a docked topic must be visible immediately). */
export function openUserListTab(tab: UserListTab) {
	userListTab.set(tab);
	showUserListPanel.set(true);
}
