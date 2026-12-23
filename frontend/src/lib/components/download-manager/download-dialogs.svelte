<script lang="ts">
	import { WarningCircle, CircleNotch, Trash } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Dialog from '$lib/components/ui/dialog';
	import { Checkbox } from '$lib/components/ui/checkbox';
	import type { Download, FileEntry } from './types';
	let {
		clearCompletedDialogOpen = $bindable(),
		cancelDialogOpen = $bindable(),
		selectionDialogOpen = $bindable(),
		deleteDialogOpen = $bindable(),
		deleteLocalFiles = $bindable(),
		selectionDownload,
		selectedFileIds = $bindable(),
		loadingSelection,
		submittingSelection,
		confirmClearCompleted,
		confirmCancel,
		toggleFile,
		fileName,
		fileSize,
		dismissSelection,
		submitSelection,
		confirmDelete
	}: {
		clearCompletedDialogOpen: boolean;
		cancelDialogOpen: boolean;
		selectionDialogOpen: boolean;
		deleteDialogOpen: boolean;
		deleteLocalFiles: boolean;
		selectionDownload: Download | null;
		selectedFileIds: number[];
		loadingSelection: boolean;
		submittingSelection: boolean;
		confirmClearCompleted: () => void;
		confirmCancel: () => void;
		toggleFile: (id?: number) => void;
		fileName: (file: FileEntry) => string;
		fileSize: (file: FileEntry) => string;
		dismissSelection: () => void;
		submitSelection: () => void;
		confirmDelete: () => void;
	} = $props();
</script>

<Dialog.Root bind:open={clearCompletedDialogOpen}>
	<Dialog.Content class="sm:max-w-[380px]">
		<div class="px-5 pt-5 pr-12 pb-4">
			<Dialog.Header>
				<div class="flex items-start gap-3">
					<span
						class="grid size-8 shrink-0 place-items-center rounded-full bg-muted text-muted-foreground"
					>
						<Trash class="size-3.5" />
					</span>
					<div class="grid gap-1 pt-0.5">
						<Dialog.Title>Clear completed?</Dialog.Title>
					</div>
				</div>
			</Dialog.Header>
		</div>
		<Dialog.Footer class="border-t border-border/60 bg-muted/20 px-5 py-3.5">
			<Dialog.Close>
				{#snippet child({ props })}
					<Button variant="outline" size="sm" class="h-8" {...props}>Keep</Button>
				{/snippet}
			</Dialog.Close>
			<Button size="sm" class="h-8" onclick={confirmClearCompleted}>Clear completed</Button>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={cancelDialogOpen}>
	<Dialog.Content class="sm:max-w-[380px]">
		<div class="px-5 pt-5 pr-12 pb-4">
			<Dialog.Header>
				<div class="flex items-start gap-3">
					<span
						class="grid size-8 shrink-0 place-items-center rounded-full bg-destructive/10 text-destructive"
					>
						<WarningCircle class="size-3.5" />
					</span>
					<div class="grid gap-1 pt-0.5">
						<Dialog.Title>Cancel download?</Dialog.Title>
					</div>
				</div>
			</Dialog.Header>
		</div>
		<Dialog.Footer class="border-t border-border/60 bg-muted/20 px-5 py-3.5">
			<Dialog.Close>
				{#snippet child({ props })}
					<Button variant="outline" size="sm" class="h-8" {...props}>Keep</Button>
				{/snippet}
			</Dialog.Close>
			<Button variant="destructive" size="sm" class="h-8" onclick={confirmCancel}
				>Cancel download</Button
			>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={selectionDialogOpen}>
	<Dialog.Content showCloseButton={true} class="gap-3 p-4 sm:max-w-[520px]">
		<Dialog.Header>
			<Dialog.Title>Select files for {selectionDownload?.name ?? 'torrent'}</Dialog.Title>
		</Dialog.Header>
		<Button
			variant="outline"
			size="sm"
			class="justify-self-start"
			disabled={loadingSelection ||
				submittingSelection ||
				!selectionDownload?.files?.some((file) => file.id != null)}
			onclick={() => {
				selectedFileIds = (selectionDownload?.files ?? [])
					.map((file) => file.id)
					.filter((id): id is number => id != null);
			}}>Select all</Button
		>
		<div class="max-h-[55vh] overflow-y-auto">
			{#if loadingSelection}
				<div class="flex items-center justify-center gap-2 py-8 text-[13px] text-muted-foreground">
					<CircleNotch class="size-3.5 animate-spin" /> Loading files…
				</div>
			{:else}
				<div class="grid gap-1">
					{#each selectionDownload?.files ?? [] as file}
						{@const checked = file.id != null && selectedFileIds.includes(file.id)}
						<button
							type="button"
							role="checkbox"
							aria-checked={checked}
							onclick={() => toggleFile(file.id)}
							class="flex cursor-pointer items-center gap-3 rounded px-2 py-2 text-left text-[13px] hover:bg-muted"
						>
							<Checkbox {checked} tabindex={-1} class="pointer-events-none" aria-hidden="true" />
							<span class="min-w-0 flex-1 truncate" title={file.name}>{fileName(file)}</span>
							<span class="shrink-0 font-mono text-xs text-muted-foreground">{fileSize(file)}</span>
						</button>
					{/each}
				</div>
			{/if}
		</div>
		<Dialog.Footer class="flex-row justify-between">
			<Button variant="outline" size="sm" onclick={dismissSelection}>Choose later</Button>
			<Button
				size="sm"
				disabled={loadingSelection || submittingSelection || !selectedFileIds.length}
				onclick={submitSelection}
				>{submittingSelection
					? 'Starting…'
					: `Start with ${selectedFileIds.length} selected`}</Button
			>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={deleteDialogOpen}>
	<Dialog.Content class="gap-0 p-0 sm:max-w-[420px]">
		<div class="px-5 pt-5 pr-12 pb-4">
			<Dialog.Header>
				<Dialog.Title>Remove download?</Dialog.Title>
			</Dialog.Header>
		</div>
		<div class="px-5 pb-4">
			<button
				type="button"
				role="checkbox"
				aria-checked={deleteLocalFiles}
				onclick={() => (deleteLocalFiles = !deleteLocalFiles)}
				class="flex cursor-pointer items-center gap-2 text-left text-[13px]"
			>
				<Checkbox
					checked={deleteLocalFiles}
					tabindex={-1}
					class="pointer-events-none"
					aria-hidden="true"
				/> Delete local files and partial data
			</button>
		</div>
		<Dialog.Footer class="border-t border-border/60 bg-muted/20 px-5 py-3.5">
			<Dialog.Close>
				{#snippet child({ props })}<Button variant="outline" size="sm" {...props}>Keep</Button
					>{/snippet}
			</Dialog.Close>
			<Button variant="destructive" size="sm" onclick={confirmDelete}>Remove</Button>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>
