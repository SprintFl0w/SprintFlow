/**
 * Inbox capture → current stream (2026-12, BasKet-style).
 *
 * A global surface (CommandPalette "Capture a task here") can ask the
 * OPEN board to focus its capture composer. The board may not be mounted
 * yet (lobby view / another page), so the request rides a module-level
 * latch: the palette sets it AND broadcasts the `sf-capture-here` DOM
 * event for an already-mounted board; the board consumes the latch on
 * mount (and answers live events while mounted). One-shot per request.
 */

let captureFocusPending = false;

/** Ask the current stream's board to focus its capture composer. */
export function requestCaptureFocus(): void {
  captureFocusPending = true;
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("sf-capture-here"));
  }
}

/** Board mount/one-shot: true exactly once after a request. */
export function consumeCaptureFocus(): boolean {
  if (!captureFocusPending) return false;
  captureFocusPending = false;
  return true;
}
