/**
 * date-chip — the hover contract for every date/time/day chip.
 *
 * Product rule: ANY chip whose visible text shortens a timestamp
 * ("2h ago", "Nov 27", "TODAY", "14:32", "Due today", "In 3d", a sprint
 * window, a day divider) exposes the FULL ISO datetime of the value
 * behind it in its native `title` tooltip. One helper keeps the format
 * byte-identical app-wide (`Date.prototype.toISOString()` — always UTC,
 * e.g. `2026-11-27T14:32:05.123Z`).
 *
 * Guards: missing or unparseable input yields "" so a chip never shows
 * an "Invalid Date" tooltip; with an empty title the browser simply
 * shows no tooltip.
 */

/** Full ISO datetime of a timestamp — "" when missing/unparseable. */
export function isoChipTitle(iso: string | Date | null | undefined): string {
	if (!iso) return "";
	const d = iso instanceof Date ? iso : new Date(iso);
	return Number.isNaN(d.getTime()) ? "" : d.toISOString();
}

/** Full ISO datetime pair for range chips (sprint windows etc.) —
 *  `"<startISO> → <endISO>"`, skipping the side that has no value. */
export function isoRangeTitle(
	startIso: string | null | undefined,
	endIso: string | null | undefined,
): string {
	const start = isoChipTitle(startIso);
	const end = isoChipTitle(endIso);
	if (start && end) return `${start} → ${end}`;
	return start || end;
}
