<script lang="ts">
	/**
	 * CallSpeakerStage — the maximized meeting's active-speaker hero.
	 *
	 * Shows the CURRENT speaker's avatar big and centered (initials-circle
	 * fallback mirroring CallCameraTile — the same `UserAvatar` with the
	 * identity-derived color key), their name underneath, and a subtle
	 * speaking pulse on the halo ring. Switching speakers is a soft cross
	 * fade (`key` block re-mounts the hero).
	 *
	 * The speaker selection chain lives in CallMaximizedView:
	 * `callStore.activeSpeakerIdentity` (LiveKit's loudest-first order,
	 * lulls keep the last speaker) → any `isSpeaking` participant → the
	 * first participant. This component only renders it.
	 */
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import type { CallParticipant } from "$lib/services/calls.svelte";

	interface Props {
		/** The resolved current speaker (null = nobody in the room). */
		speaker: CallParticipant | null;
		/** Avatar edge in px (parent decides big vs compact). */
		size?: number;
	}

	let { speaker, size = 132 }: Props = $props();

	/* LiveKit identities are minted as `user-<uuid>` — unwrap for the
	   per-user avatar hue (same rule as CallCameraTile). */
	const colorKey = $derived(
		speaker
			? speaker.identity.startsWith("user-")
				? speaker.identity.slice("user-".length)
				: speaker.identity
			: null,
	);
</script>

{#if speaker}
	{#key speaker.identity}
		<div class="speaker-stage" class:speaking={speaker.isSpeaking}>
			<span class="stage-avatar-wrap" style="width: {size}px; height: {size}px;">
				<span class="stage-halo" aria-hidden="true"></span>
				<UserAvatar
					name={speaker.name}
					avatarUrl={speaker.avatarUrl}
					{size}
					colorKey={colorKey}
				/>
			</span>
			<span class="stage-name" title={speaker.name}>{speaker.name}</span>
			<span class="stage-caption">
				<span class="ph ph-microphone-stage"></span>
				{speaker.isSpeaking ? "Speaking" : "Last spoke"}
			</span>
		</div>
	{/key}
{:else}
	<div class="speaker-stage empty">
		<span class="stage-empty-icon ph ph-users-three"></span>
		<span class="stage-name">Nobody has spoken yet</span>
	</div>
{/if}

<style>
	.speaker-stage {
		position: relative;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 10px;
		animation: stage-fade 0.25s ease-out;
	}

	@keyframes stage-fade {
		from {
			opacity: 0;
			transform: scale(0.97);
		}
		to {
			opacity: 1;
			transform: scale(1);
		}
	}

	/* Avatar wrapper — the halo ring anchors to the AVATAR's box so it
	   stays centered no matter how tall the name/caption stack is. */
	.stage-avatar-wrap {
		position: relative;
		flex-shrink: 0;
		display: inline-flex;
	}

	/* Soft halo ring behind the avatar — pulses while the person speaks. */
	.stage-halo {
		position: absolute;
		inset: -13px;
		border-radius: 50%;
		border: 1.5px solid rgba(34, 197, 94, 0.55);
		box-shadow:
			0 0 18px rgba(34, 197, 94, 0.18),
			0 0 42px rgba(34, 197, 94, 0.1);
		opacity: 0.25;
		pointer-events: none;
	}

	.speaker-stage.speaking .stage-halo {
		animation: halo-pulse 1.8s ease-in-out infinite;
	}

	@keyframes halo-pulse {
		0%,
		100% {
			opacity: 0.35;
			box-shadow:
				0 0 14px rgba(34, 197, 94, 0.14),
				0 0 36px rgba(34, 197, 94, 0.08);
		}
		50% {
			opacity: 0.85;
			box-shadow:
				0 0 24px rgba(34, 197, 94, 0.28),
				0 0 60px rgba(34, 197, 94, 0.16);
		}
	}

	.stage-name {
		font-size: 13px;
		font-weight: 600;
		color: var(--text-primary);
		max-width: 60%;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		text-align: center;
	}

	/* Subtle speaking pulse on the NAME (the spec's "name under the avatar
	   with a subtle speaking pulse") — an opacity breathe, never motion. */
	.speaker-stage.speaking .stage-name {
		animation: name-breathe 1.8s ease-in-out infinite;
	}

	@keyframes name-breathe {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.72;
		}
	}

	.stage-caption {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.stage-caption .ph {
		font-size: 12px;
		color: #22c55e;
	}

	/* Empty room — quiet centered hint (still an opaque surface above). */
	.speaker-stage.empty {
		gap: 8px;
		color: var(--text-tertiary);
	}

	.stage-empty-icon {
		font-size: 30px;
		color: var(--text-tertiary);
		opacity: 0.7;
	}
</style>
