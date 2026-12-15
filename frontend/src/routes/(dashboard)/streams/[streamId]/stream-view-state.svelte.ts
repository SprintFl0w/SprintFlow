/**
 * F7: lobby ⇄ tasks view — view-switching state for the stream page,
 * extracted from `+page.svelte` (refactor/modularize-and-typecheck).
 *
 * Two surfaces:
 * - `StreamViewState` — the prescribed class ($state field `view`,
 *   `resolveInitial(urlView)` / `set(next)` / `applyNavigation(urlView)`).
 * - `createStreamViewState()` — component-init adapter used by
 *   `+page.svelte`: registers `afterNavigate` (hooks must run in init
 *   context) and exposes the narrow `{ view, setView }` surface. The DOM
 *   `sf-stream-view` CustomEvent listener stays in the component — it just
 *   calls `setView`.
 */
import { afterNavigate, goto } from "$app/navigation";
import { page } from "$app/state";
import { uiPrefSetEnum } from "$lib/utils/ui-prefs";
import {
  gatedStreamView,
  rememberedStreamView,
  resolveStreamView,
  type StreamView,
  type StreamViewGates,
} from "$lib/components/sidebar/sidebar-groups";

// Re-exported for the page + StreamTaskBoard (their existing imports).
export type { StreamView, StreamViewGates };

/**
 * Routing contract (2026-11, revised): an explicit `?view=tasks` /
 * `?view=reading` param wins; the BARE route lands on the REMEMBERED
 * surface (`sprintflow.ui.streamView`), first visit defaulting to the
 * LOBBY. `?view=lobby` is never produced — the lobby is the bare route,
 * and every surface selection (tab clicks, sidebar rows, `gl`, call-join)
 * writes the memory FIRST so a bare navigation opens exactly that surface.
 * Legacy links keep resolving (`?view=lobby`, the brief `?view=task`).
 */
export { resolveStreamView as parseStreamView };

export class StreamViewState {
  view = $state<StreamView>("lobby");

  constructor(urlView: string | null) {
    this.view = this.resolveInitial(urlView);
  }

  /**
   * Initial view for a fresh mount: the `?view=` param wins; the bare
   * route lands on the remembered surface (first visit → Lobby).
   */
  resolveInitial(urlView: string | null): StreamView {
    return resolveStreamView(urlView);
  }

  /**
   * A tab click: switch, remember the choice so the next stream opens
   * here, then route the URL change through the router (best practice):
   * goto with replaceState keeps page.url authoritative for every reader —
   * the sidebar's surface rows, activeViewingTopicId, deep links.
   * noScroll/keepFocus: a tab click must not move the page or steal focus.
   *
   * Canonical URLs: the Lobby tab strips the param entirely (the bare
   * route opens the remembered surface — which this click just set to the
   * lobby); tasks/reading write `?view=tasks` / `?view=reading`.
   */
  set(next: StreamView): void {
    this.view = next;
    // Remember the choice so the next stream opens here (and so a bare
    // lobby navigation resolves to the lobby).
    uiPrefSetEnum("streamView", next);
    if (next === "lobby") {
      const path = page.url.pathname;
      void goto(path, { replaceState: true, noScroll: true, keepFocus: true });
    } else {
      void goto(`?view=${next}`, { replaceState: true, noScroll: true, keepFocus: true });
    }
  }

  /**
   * afterNavigate hook body: the `?view=` param wins; the bare route lands
   * on the remembered surface (first visit → Lobby). `gates` (Stream
   * Options 2026-11) folds the stream's surface availability in — a
   * requested-but-disabled surface falls back instead of rendering an
   * unreachable view.
   */
  applyNavigation(urlView: string | null, gates?: StreamViewGates | null): void {
    this.view = resolveStreamView(urlView, gates);
  }

  /**
   * Reactive gate coercion (Stream Options 2026-11): the stream arrives
   * AFTER mount (async getById), so a remembered/explicit view that the
   * gates forbid is coerced locally — WITHOUT writing the preference or
   * rewriting the URL (this is a fallback, not a user choice). The next
   * real navigation re-resolves with the same gates, so the two agree.
   */
  coerceToGates(gates: StreamViewGates | null): void {
    if (!gates) return;
    const next = gatedStreamView(this.view, gates);
    if (next !== this.view) this.view = next;
  }
}

/**
 * Component-init adapter (see the module docblock). `getGates` (optional)
 * supplies the stream's surface gates for resolution + navigation — the
 * stream object lands async, so it arrives as a getter.
 */
export function createStreamViewState(getGates?: () => StreamViewGates | null) {
  const state = new StreamViewState(page.url.searchParams.get("view"));
  // Same-route navigations (sidebar surface rows, plain stream clicks) change
  // only the query — SvelteKit reuses this component, so afterNavigate is the
  // reliable hook for those. Tab clicks go through goto in StreamViewState.set:
  // they DO fire afterNavigate now, and land on the exact same view value, so
  // the two paths agree instead of fighting.
  afterNavigate((navigation) => {
    state.applyNavigation(
      navigation.to?.url.searchParams.get("view") ?? null,
      getGates?.() ?? null,
    );
  });
  return {
    get view(): StreamView {
      return state.view;
    },
    setView: (next: StreamView): void => state.set(next),
    /** Reactive fallback when the stream's gates resolve after mount. */
    coerceToGates: (gates: StreamViewGates | null): void => state.coerceToGates(gates),
  };
}
