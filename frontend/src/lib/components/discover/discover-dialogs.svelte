<script lang="ts">
	import { CircleNotch } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import { Checkbox } from '$lib/components/ui/checkbox';
	import * as Dialog from '$lib/components/ui/dialog';
	import FolderPicker from '$lib/components/folder-picker.svelte';
	import type { Release, SelectionFile } from './types';

	let {
		selectionOpen = $bindable(false),
		selectionLoading,
		selectionSubmitting,
		selectionTaskName,
		selectionFiles,
		selectedFileIds = $bindable<number[]>([]),
		onSubmitSelection,
		destinationOpen = $bindable(false),
		destinationRelease,
		destinationFolder = $bindable(''),
		action,
		onConfirmDownload
	}: {
		selectionOpen: boolean;
		selectionLoading: boolean;
		selectionSubmitting: boolean;
		selectionTaskName: string;
		selectionFiles: SelectionFile[];
		selectedFileIds: number[];
		onSubmitSelection: () => void;
		destinationOpen: boolean;
		destinationRelease: Release | null;
		destinationFolder: string;
		action: string | null;
		onConfirmDownload: (release: Release) => void;
	} = $props();

	function fileSize(bytes?: number) {
		if (!bytes) return '';
		if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
		return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
	}
</script>

<Dialog.Root bind:open={selectionOpen}>
	<Dialog.Content showCloseButton={true} class="gap-3 p-4 sm:max-w-[520px]">
		<Dialog.Header>
			<Dialog.Title>Select files for {selectionTaskName}</Dialog.Title>
		</Dialog.Header>
		<Button
			variant="outline"
			size="sm"
			class="justify-self-start"
			disabled={selectionLoading ||
				selectionSubmitting ||
				!selectionFiles.some((file) => file.id != null)}
			onclick={() => {
				selectedFileIds = selectionFiles
					.map((file) => file.id)
					.filter((id): id is number => id != null);
			}}>Select all</Button
		>
		<div class="max-h-[55vh] overflow-y-auto">
			{#if selectionLoading}
				<div class="flex items-center justify-center gap-2 py-8 text-[13px] text-muted-foreground">
					<CircleNotch class="size-3.5 animate-spin" /> Loading files…
				</div>
			{:else}
				<div class="grid gap-1">
					{#each selectionFiles as file}
						{const checked = $derived(file.id != null && selectedFileIds.includes(file.id))}
						<button
							type="button"
							role="checkbox"
							aria-checked={checked}
							onclick={() => {
								if (file.id == null) return;
								selectedFileIds = selectedFileIds.includes(file.id)
									? selectedFileIds.filter((id) => id !== file.id)
									: [...selectedFileIds, file.id];
							}}
							class="flex cursor-pointer items-center gap-3 rounded px-2 py-2 text-left text-[13px] hover:bg-muted"
						>
							<Checkbox {checked} tabindex={-1} class="pointer-events-none" aria-hidden="true" />
							<span class="min-w-0 flex-1 truncate" title={file.name}>{file.name}</span><span
								class="shrink-0 font-mono text-xs text-muted-foreground">{fileSize(file.size)}</span
							>
						</button>
					{/each}
				</div>
			{/if}
		</div>
		<Dialog.Footer class="flex-row justify-between"
			><Button variant="outline" size="sm" onclick={() => (selectionOpen = false)}
				>Choose later</Button
			><Button
				size="sm"
				disabled={selectionLoading || selectionSubmitting || !selectedFileIds.length}
				onclick={onSubmitSelection}
				>{selectionSubmitting
					? 'Starting…'
					: `Start with ${selectedFileIds.length} selected`}</Button
			></Dialog.Footer
		>
	</Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={destinationOpen}>
	<Dialog.Content class="gap-4 p-5 sm:max-w-[520px]">
		<Dialog.Header>
			<Dialog.Title>Download {destinationRelease?.title}</Dialog.Title>
			<Dialog.Description
				>Choose a folder on the server, or leave this blank to use the default.</Dialog.Description
			>
		</Dialog.Header>
		<label for="discovery-destination" class="text-sm font-medium">Download folder</label>
		<FolderPicker id="discovery-destination" bind:value={destinationFolder} />
		<Dialog.Footer>
			<Button variant="outline" onclick={() => (destinationOpen = false)}>Cancel</Button>
			<Button
				disabled={action !== null}
				onclick={() => {
					if (destinationRelease) onConfirmDownload(destinationRelease);
				}}>Download</Button
			>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>
