/**
 * LiveKit call store — voice calls and meetings (barrel).
 *
 * One active call per tab, anchored to a room (`sf-topic-{id}` /
 * `sf-stream-{id}`). Implementation lives in ./calls/:
 * `state.svelte.ts` — the `CallStore` class with all `$state` fields +
 * `callStore` singleton, `media.ts` — LiveKit room/track wiring,
 * `events.ts` — realtime event handlers. Every public name of the old
 * single-file module is re-exported here unchanged.
 */
export type {
	CallMode,
	LiveCall,
	CallParticipant,
	IncomingRaid,
	TranscriptLine,
} from "./calls/state.svelte";
export type { RecordingFormat } from "./calls/recording";
export {
	CALL_LABEL_MAX_CHARS,
	truncateCallLabel,
	callStore,
} from "./calls/state.svelte";
