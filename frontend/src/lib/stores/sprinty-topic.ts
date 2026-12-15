/**
 * Sprinty assistant DM topic id, shared app-wide.
 *
 * The dashboard's Ask Sprinty hero resolves the assistant DM thread; its
 * topic channel must join the omni socket path so Sprinty replies + typing
 * arrive live while the user browses anywhere in the app (the socket is
 * owned by the (dashboard) root layout now). The hero writes, the root
 * layout's path builder reads it as `extraTopicIds`.
 */
import { writable } from "svelte/store";

export const sprintyTopicId = writable<string | null>(null);
