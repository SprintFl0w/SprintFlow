<script lang="ts">
import CreateTopicModal from "./CreateTopicModal.svelte";

interface Props {
	topicId: string;
	isOpen: boolean;
	onClose: () => void;
	onSave: () => void;
}

let { topicId, isOpen, onClose, onSave }: Props = $props();
</script>

{#if isOpen}
  <CreateTopicModal
    isOpen={isOpen}
    streamId={null}
    topicId={topicId}
    preFill={{}}
    onClose={onClose}
    onSuccess={onSave}
    wide={true}
  />
{/if}
