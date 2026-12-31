<script lang="ts">
	import { onMount } from 'svelte';
	import { BookmarkSimple, FolderOpen, Folders, X } from 'phosphor-svelte';
	import FolderBrowserDialog from '$lib/components/folder-browser-dialog.svelte';
	import { Button } from '$lib/components/ui/button';
	import { Input } from '$lib/components/ui/input';
	import * as Select from '$lib/components/ui/select';
	import { ensureFolderPresetsLoaded, folderPresetsStore } from '$lib/folder-presets.svelte';

	let {
		value = $bindable(''),
		id,
		inputClass = '',
		showIcon = false,
		presetDisplay = 'chips'
	}: {
		value: string;
		id: string;
		inputClass?: string;
		showIcon?: boolean;
		presetDisplay?: 'chips' | 'select';
	} = $props();
	let open = $state(false);

	const presets = $derived(folderPresetsStore.items);
	const activePreset = $derived(presets.find((preset) => isSamePath(value, preset.path)) ?? null);
	const selectValue = $derived(activePreset ? `preset:${activePreset.name}` : '');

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

	function handlePresetSelect(next: string) {
		if (next === '__default__') {
			value = '';
			return;
		}
		if (!next.startsWith('preset:')) return;
		const presetName = next.slice('preset:'.length);
		const match = presets.find((preset) => preset.name === presetName);
		if (match) value = match.path;
	}

	onMount(() => {
		void ensureFolderPresetsLoaded();
	});
</script>

<div class="grid min-w-0 gap-2">
	<div
		class={`flex min-w-0 gap-2 ${presetDisplay === 'select' && presets.length > 0 ? 'flex-wrap sm:flex-nowrap' : ''}`}
	>
		<div
			class={`relative flex-1 ${presetDisplay === 'select' && presets.length > 0 ? 'min-w-[12rem]' : 'min-w-0'}`}
		>
			{#if showIcon}<Folders
					class="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-muted-foreground"
				/>{/if}
			<Input
				{id}
				bind:value
				placeholder="Use default download folder"
				autocomplete="off"
				spellcheck="false"
				class={`h-9 min-w-0 font-mono text-[13px] ${showIcon ? 'pl-10' : ''} ${value ? 'pr-8' : ''} ${inputClass}`}
			/>
			{#if value}
				<button
					type="button"
					onclick={() => (value = '')}
					aria-label="Clear folder"
					title="Use default download folder"
					class="absolute top-1/2 right-1.5 grid size-6 -translate-y-1/2 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
				>
					<X class="size-3.5" />
				</button>
			{/if}
		</div>
		{#if presetDisplay === 'select' && presets.length > 0}
			<Select.Root type="single" value={selectValue} onValueChange={handlePresetSelect}>
				<Select.Trigger
					aria-label="Destination folder presets"
					title={activePreset ? activePreset.path : 'Choose a saved folder preset'}
					class="cursor-pointer shrink-0 gap-1.5 rounded-lg border-border bg-transparent px-2.5 text-[13px] font-medium text-foreground hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground data-placeholder:text-foreground data-[size=default]:h-9 dark:bg-transparent dark:hover:bg-muted"
				>
					<span data-slot="select-value" class="flex items-center gap-1.5">
						<BookmarkSimple class="size-4 shrink-0" weight={activePreset ? 'fill' : 'regular'} />
						<span class="max-w-32 truncate">{activePreset ? activePreset.name : 'Presets'}</span>
					</span>
				</Select.Trigger>
				<Select.Content align="end">
					{#each presets as preset (preset.name)}
						<Select.Item value={`preset:${preset.name}`} label={preset.name} title={preset.path}>
							<span class="truncate">{preset.name}</span>
						</Select.Item>
					{/each}
					{#if value.trim()}
						<Select.Separator />
						<Select.Item value="__default__" label="Default folder">Default folder</Select.Item>
					{/if}
				</Select.Content>
			</Select.Root>
		{/if}
		<Button type="button" variant="outline" class="h-9 shrink-0" onclick={() => (open = true)}>
			<FolderOpen class="size-4" /> Browse
		</Button>
	</div>

	{#if presetDisplay === 'chips' && presets.length > 0}
		<div
			class="flex flex-wrap items-center gap-1.5"
			role="group"
			aria-label="Destination folder presets"
		>
			{#each presets as preset (preset.name)}
				{const active = $derived(isSamePath(value, preset.path))}
				<button
					type="button"
					aria-pressed={active}
					title={preset.path}
					onclick={() => (value = preset.path)}
					class={`inline-flex max-w-full cursor-pointer items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition ${
						active
							? 'border-foreground/40 bg-foreground font-medium text-background'
							: 'border-border bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground'
					}`}
				>
					<BookmarkSimple class="size-3 shrink-0" weight={active ? 'fill' : 'regular'} />
					<span class="truncate">{preset.name}</span>
				</button>
			{/each}
		</div>
	{/if}
</div>

<FolderBrowserDialog
	bind:open
	initialPath={value}
	description="Navigate to a folder and select it for this download."
	onSelect={(path) => (value = path)}
/>
