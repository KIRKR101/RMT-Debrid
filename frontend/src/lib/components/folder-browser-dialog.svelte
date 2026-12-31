<script lang="ts">
	import { ArrowUp, BookmarkSimple, CircleNotch, Folder } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Dialog from '$lib/components/ui/dialog';
	import { ensureFolderPresetsLoaded, folderPresetsStore } from '$lib/folder-presets.svelte';

	let {
		open = $bindable(false),
		initialPath = '',
		title = 'Choose a server folder',
		description = 'Navigate to a folder and select it.',
		showPresets = true,
		onSelect
	}: {
		open: boolean;
		initialPath?: string;
		title?: string;
		description?: string;
		showPresets?: boolean;
		onSelect: (path: string) => void;
	} = $props();

	let loading = $state(false);
	let error = $state('');
	let currentPath = $state('');
	let parent = $state<string | null>(null);
	let roots = $state<string[]>([]);
	let directories = $state<Array<{ name: string; path: string }>>([]);
	let requestId = 0;
	let wasOpen = false;

	const presets = $derived(showPresets ? folderPresetsStore.items : []);

	function normalizePathForCompare(path: string): string {
		const trimmed = path.trim();
		if (trimmed.length <= 1) return trimmed;
		if (/^[A-Za-z]:[\\/]$/.test(trimmed)) return trimmed;
		return trimmed.replace(/[\\/]+$/, '');
	}

	function isSamePath(left: string, right: string): boolean {
		const a = normalizePathForCompare(left);
		const b = normalizePathForCompare(right);
		return a !== '' && a === b;
	}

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

	$effect(() => {
		if (open && !wasOpen) {
			wasOpen = true;
			currentPath = '';
			parent = null;
			roots = [];
			directories = [];
			if (showPresets) void ensureFolderPresetsLoaded();
			void browse(initialPath.trim() || undefined);
		} else if (!open && wasOpen) {
			wasOpen = false;
		}
	});
</script>

<Dialog.Root bind:open>
	<Dialog.Content class="gap-4 p-5 sm:max-w-[560px]">
		<Dialog.Header class="pr-8">
			<Dialog.Title>{title}</Dialog.Title>
			<Dialog.Description>{description}</Dialog.Description>
		</Dialog.Header>
		{#if presets.length > 0}
			<div class="flex flex-wrap items-center gap-1.5" role="group" aria-label="Saved presets">
				{#each presets as preset (preset.name)}
					{const active = $derived(isSamePath(currentPath, preset.path))}
					<Button
						type="button"
						variant={active ? 'secondary' : 'outline'}
						size="sm"
						class="h-7 max-w-full gap-1.5 px-2.5 text-xs"
						title={preset.path}
						disabled={loading}
						onclick={() => browse(preset.path)}
					>
						<BookmarkSimple class="size-3 shrink-0" weight={active ? 'fill' : 'regular'} />
						<span class="truncate">{preset.name}</span>
					</Button>
				{/each}
			</div>
		{/if}
		<div class="flex min-w-0 items-center gap-2">
			<Button
				type="button"
				variant="outline"
				size="icon-sm"
				disabled={!parent || loading}
				onclick={() => parent && browse(parent)}
				aria-label="Parent folder"
				title="Parent folder"
			>
				<ArrowUp class="size-4" />
			</Button>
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
						onclick={() => browse(root)}
					>
						{root}
					</Button>{/each}
			</div>
		{/if}
		<div class="max-h-[40vh] min-h-32 overflow-y-auto rounded-md border border-border p-1">
			{#if loading}
				<div class="flex items-center justify-center gap-2 py-8 text-muted-foreground">
					<CircleNotch class="size-4 animate-spin" /> Loading folders…
				</div>
			{:else if error}
				<div class="space-y-3 px-3 py-5 text-sm" role="alert">
					<p class="text-destructive">{error}</p>
					<Button type="button" variant="outline" size="sm" onclick={() => browse()}>
						Open default folder
					</Button>
				</div>
			{:else if directories.length === 0}
				<div class="px-3 py-5 text-sm text-muted-foreground">No subfolders.</div>
			{:else}
				{#each directories as directory (directory.path)}
					<button
						type="button"
						class="flex w-full cursor-pointer items-center gap-3 rounded px-3 py-2 text-left text-sm hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
						onclick={() => browse(directory.path)}
					>
						<Folder class="size-4 shrink-0 text-muted-foreground" /><span class="truncate">
							{directory.name}
						</span>
					</button>
				{/each}
			{/if}
		</div>
		<Dialog.Footer>
			<Button type="button" variant="outline" onclick={() => (open = false)}>Cancel</Button>
			<Button
				type="button"
				disabled={!currentPath || loading || !!error}
				onclick={() => {
					onSelect(currentPath);
					open = false;
				}}
			>
				Select folder
			</Button>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>
