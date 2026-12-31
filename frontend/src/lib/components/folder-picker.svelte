<script lang="ts">
	import { ArrowUp, CircleNotch, Folder, FolderOpen, Folders } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Dialog from '$lib/components/ui/dialog';
	import { Input } from '$lib/components/ui/input';

	let { value = $bindable(''), id, inputClass = '', showIcon = false }: { value: string; id: string; inputClass?: string; showIcon?: boolean } = $props();
	let open = $state(false);
	let loading = $state(false);
	let error = $state('');
	let currentPath = $state('');
	let parent = $state<string | null>(null);
	let roots = $state<string[]>([]);
	let directories = $state<Array<{ name: string; path: string }>>([]);
	let requestId = 0;

	async function browse(path?: string) {
		const id = ++requestId;
		loading = true;
		error = '';
		try {
			const params = new URLSearchParams();
			if (path) params.set('path', path);
			const response = await fetch(`/api/folders?${params}`);
			const data = await response.json();
			if (!response.ok) throw new Error(data.detail || 'Could not read this folder.');
			if (id !== requestId) return;
			currentPath = data.path;
			parent = data.parent;
			roots = data.roots;
			directories = data.directories;
		} catch (err) {
			if (id !== requestId) return;
			error = err instanceof Error ? err.message : 'Could not read this folder.';
		} finally {
			if (id === requestId) loading = false;
		}
	}

	function openBrowser() {
		open = true;
		currentPath = '';
		parent = null;
		roots = [];
		directories = [];
		void browse(value.trim() || undefined);
	}
</script>

<div class="flex min-w-0 gap-2">
	<div class="relative min-w-0 flex-1">
	{#if showIcon}<Folders class="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-muted-foreground" />{/if}
	<Input
		{id}
		bind:value
		placeholder="Use default download folder"
		autocomplete="off"
		spellcheck="false"
		class={`h-9 min-w-0 font-mono text-[13px] ${showIcon ? 'pl-10' : ''} ${inputClass}`}
	/>
	</div>
	<Button type="button" variant="outline" class="h-9 shrink-0" onclick={openBrowser}>
		<FolderOpen class="size-4" /> Browse
	</Button>
</div>

<Dialog.Root bind:open>
	<Dialog.Content class="gap-4 p-5 sm:max-w-[560px]">
		<Dialog.Header class="pr-8">
			<Dialog.Title>Choose a server folder</Dialog.Title>
			<Dialog.Description>Navigate to a folder and select it for this download.</Dialog.Description>
		</Dialog.Header>
		<div class="flex min-w-0 items-center gap-2">
			<Button
				type="button"
				variant="outline"
				size="icon-sm"
				disabled={!parent || loading}
				onclick={() => parent && browse(parent)}
				aria-label="Parent folder"
				title="Parent folder"><ArrowUp class="size-4" /></Button
			>
			<div
				class="flex h-8 min-w-0 flex-1 items-center overflow-hidden rounded-md border border-border bg-muted/40 px-3 font-mono text-xs"
				title={currentPath}
			>
				<span class="truncate">{currentPath || 'Loading folder…'}</span>
			</div>
		</div>
		{#if roots.length > 1}
			<div class="flex flex-wrap gap-1" aria-label="Drive roots">
				{#each roots as root}<Button
						type="button"
						variant="outline"
						size="sm"
						onclick={() => browse(root)}>{root}</Button
					>{/each}
			</div>
		{/if}
		<div class="min-h-32 max-h-[40vh] overflow-y-auto rounded-md border border-border p-1">
			{#if loading}
				<div class="flex items-center justify-center gap-2 py-8 text-muted-foreground">
					<CircleNotch class="size-4 animate-spin" /> Loading folders…
				</div>
			{:else if error}
				<div class="space-y-3 px-3 py-5 text-sm" role="alert">
					<p class="text-destructive">{error}</p>
					<Button type="button" variant="outline" size="sm" onclick={() => browse()}
						>Open default folder</Button
					>
				</div>
			{:else if directories.length === 0}
				<div class="px-3 py-5 text-sm text-muted-foreground">No subfolders.</div>
			{:else}
				{#each directories as directory (directory.path)}
					<button
						type="button"
						class="flex w-full cursor-pointer items-center gap-3 rounded px-3 py-2 text-left text-sm hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
						onclick={() => browse(directory.path)}
						><Folder class="size-4 shrink-0 text-muted-foreground" /><span class="truncate"
							>{directory.name}</span
						></button
					>
				{/each}
			{/if}
		</div>
		<Dialog.Footer>
			<Button type="button" variant="outline" onclick={() => (open = false)}>Cancel</Button>
			<Button
				type="button"
				disabled={!currentPath || loading || !!error}
				onclick={() => {
					value = currentPath;
					open = false;
				}}>Select folder</Button
			>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>
