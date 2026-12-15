<script lang="ts">
import { parseMentions, type MentionParsed } from "$lib/utils/mentions";

interface Props {
	content: string;
}

let { content }: Props = $props();

// Parse mentions from content
const parsedContent: MentionParsed[] = $derived(parseMentions(content));
</script>

<div class="mention-renderer">
  {#each parsedContent as segment, i (i)}
    {#if segment.type === 'text'}
      {segment.value}
    {:else if segment.type === 'mention' && segment.mentionType === 'stream'}
      <a class="mention-badge stream" href="/streams/{segment.mentionId}" data-mention-id={segment.mentionId} data-mention-type="stream">
        <span class="mention-icon">#</span>
        <span class="mention-name">{segment.mentionName}</span>
      </a>
    {:else if segment.type === 'mention' && segment.mentionType === 'topic'}
      {@const parts = (segment.mentionId ?? '').split(':')}
      {#if parts.length === 2}
        <a class="mention-badge topic" href="/streams/{parts[1]}/topics/{parts[0]}" data-mention-id={parts[0]} data-mention-type="topic">
          <span class="mention-icon">#</span>
          <span class="mention-name">{segment.mentionName}</span>
        </a>
      {:else}
        <span class="mention-badge topic" data-mention-id={segment.mentionId} data-mention-type="topic">
          <span class="mention-icon">#</span>
          <span class="mention-name">{segment.mentionName}</span>
        </span>
      {/if}
    {:else if segment.type === 'mention'}
      <span
        class="mention-badge {segment.mentionType === 'user' ? 'user' : 'team'}"
        data-mention-id={segment.mentionId}
        data-mention-type={segment.mentionType}
      >
        <span class="mention-icon">@</span>
        <span class="mention-name">{segment.mentionName}</span>
      </span>
    {/if}
  {/each}
</div>

<style>
  .mention-renderer {
    display: inline;
    word-wrap: break-word;
  }

  .mention-badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 8px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    transition: all 0.15s;
    margin: 0 2px;
  }

  .mention-badge:hover {
    transform: translateY(-1px);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
  }

  .mention-badge.user {
    background: rgba(110, 86, 207, 0.15);
    color: #818cf8;
    border: 1px solid rgba(110, 86, 207, 0.3);
  }

  .mention-badge.team {
    background: rgba(52, 211, 153, 0.15);
    color: #34d399;
    border: 1px solid rgba(52, 211, 153, 0.3);
  }

  .mention-badge.stream {
    background: rgba(56, 132, 255, 0.15);
    color: #60a5fa;
    border: 1px solid rgba(56, 132, 255, 0.3);
    text-decoration: none;
  }

  .mention-badge.topic {
    background: rgba(251, 146, 60, 0.15);
    color: #fb923c;
    border: 1px solid rgba(251, 146, 60, 0.3);
    text-decoration: none;
  }

  .mention-icon {
    font-size: 11px;
    line-height: 1;
  }

  .mention-name {
    font-weight: 600;
  }
</style>
