/**
 * dialogs.svelte.ts — promise-based replacements for the native blocking
 * dialogs (`window.confirm` / `window.alert` / `window.prompt`).
 *
 * WHY: native dialogs freeze the ENTIRE event loop — every in-flight promise,
 * WebSocket handler, sound and animation stalls until the user answers, and
 * Svelte can't paint anything behind them. These helpers return REAL
 * promises: call sites simply `await confirmDialog({ ... })` while the themed
 * top-layer <dialog> (DialogHost.svelte) is open and the app keeps running.
 *
 * Requests are queued FIFO — two async flows that both ask a question get
 * answered one after another instead of colliding.
 *
 * Usage:
 *   import { confirmDialog, alertDialog, promptDialog } from "$lib/services/dialogs.svelte";
 *
 *   if (await confirmDialog({ title: "Delete stream", message: "This cannot be undone.", confirmText: "Delete", danger: true })) { … }
 *   const ref = await promptDialog({ title: "Payment reference", initialValue: slip.payment_ref ?? "" });
 *   if (ref === null) return; // cancelled
 *   void alertDialog({ title: "Call failed", message: e?.message || "…", tone: "error" });
 */

export type DialogTone = "error" | "warning" | "info";

interface CommonOptions {
	/** Dialog heading. */
	title: string;
	/** Body copy (plain text). */
	message?: string;
	/** Primary action label (default per variant: "Confirm" / "OK"). */
	confirmText?: string;
	/** Secondary action label (default "Cancel"). */
	cancelText?: string;
}

export interface ConfirmOptions extends CommonOptions {
	/** Style the primary action as destructive (red). */
	danger?: boolean;
}

export interface AlertOptions extends CommonOptions {
	/** Icon + color hint. Default "info". */
	tone?: DialogTone;
}

export interface PromptOptions extends CommonOptions {
	/** Input placeholder. */
	placeholder?: string;
	/** Pre-filled value. */
	initialValue?: string;
	/** Input type (default "text"). */
	inputType?: "text" | "number" | "email" | "url" | "password";
	/** Disable OK while the input is empty. Default false. */
	required?: boolean;
	/** Max input length. */
	maxLength?: number;
}

/** Internal queue entry — rendered by DialogHost.svelte. */
export interface DialogRequest {
	id: number;
	variant: "confirm" | "alert" | "prompt";
	title: string;
	message: string;
	confirmText: string;
	cancelText: string;
	danger: boolean;
	tone: DialogTone | null;
	placeholder: string;
	initialValue: string;
	inputType: NonNullable<PromptOptions["inputType"]>;
	required: boolean;
	maxLength: number | null;
	resolve: (value: unknown) => void;
}

/** FIFO of pending requests; DialogHost renders `queue[0]`. */
export const dialogState = $state({ queue: [] as DialogRequest[] });

let seq = 0;

function enqueue(req: Omit<DialogRequest, "id">): number {
	const id = ++seq;
	dialogState.queue.push({ ...req, id });
	return id;
}

/**
 * Settle a request from DialogHost (confirm/cancel). Idempotent per id —
 * Dialog.svelte's onClose fires again after programmatic closes.
 */
export function settleDialog(id: number, value: unknown): void {
	const index = dialogState.queue.findIndex((r) => r.id === id);
	if (index === -1) return; // already settled
	const [req] = dialogState.queue.splice(index, 1);
	req.resolve(value);
}

/** Themed, non-blocking replacement for `confirm()`. Resolves true/false. */
export function confirmDialog(options: ConfirmOptions): Promise<boolean> {
	return new Promise((resolve) => {
		enqueue({
			variant: "confirm",
			title: options.title,
			message: options.message ?? "",
			confirmText: options.confirmText ?? "Confirm",
			cancelText: options.cancelText ?? "Cancel",
			danger: options.danger ?? false,
			tone: options.danger ? "warning" : null,
			placeholder: "",
			initialValue: "",
			inputType: "text",
			required: false,
			maxLength: null,
			resolve: resolve as (value: unknown) => void,
		});
	});
}

/** Themed, non-blocking replacement for `alert()`. Resolves when dismissed. */
export function alertDialog(options: AlertOptions): Promise<void> {
	return new Promise((resolve) => {
		enqueue({
			variant: "alert",
			title: options.title,
			message: options.message ?? "",
			confirmText: options.confirmText ?? "OK",
			cancelText: "",
			danger: false,
			tone: options.tone ?? "info",
			placeholder: "",
			initialValue: "",
			inputType: "text",
			required: false,
			maxLength: null,
			resolve: () => resolve(),
		});
	});
}

/**
 * Themed, non-blocking replacement for `prompt()`.
 * Resolves the entered string, or null when cancelled.
 */
export function promptDialog(options: PromptOptions): Promise<string | null> {
	return new Promise((resolve) => {
		enqueue({
			variant: "prompt",
			title: options.title,
			message: options.message ?? "",
			confirmText: options.confirmText ?? "OK",
			cancelText: options.cancelText ?? "Cancel",
			danger: false,
			tone: null,
			placeholder: options.placeholder ?? "",
			initialValue: options.initialValue ?? "",
			inputType: options.inputType ?? "text",
			required: options.required ?? false,
			maxLength: options.maxLength ?? null,
			resolve: resolve as (value: unknown) => void,
		});
	});
}
