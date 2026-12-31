<script lang="ts">
	import {
		Package,
		Database,
		HardDrive,
		CircleNotch,
		ArrowClockwise
	} from 'phosphor-svelte';
	import * as Alert from '$lib/components/ui/alert';
	import { Button } from '$lib/components/ui/button';
	import * as Dialog from '$lib/components/ui/dialog';
	import { formatBytes } from '$lib/format';

	type StorageVolume = {
		path: string;
		name: string;
		filesystem: string;
		total_bytes: number;
		used_bytes: number;
		free_bytes: number;
		used_percent: number;
	};

	type StorageData = {
		total_bytes: number;
		used_bytes: number;
		free_bytes: number;
		used_percent: number;
		volumes: StorageVolume[];
	};

	let {
		open = $bindable(false),
		onUnauthorized
	}: {
		open: boolean;
		onUnauthorized: () => void;
	} = $props();

	let storage = $state<StorageData | null>(null);
	let storageError = $state('');
	let refreshingStorage = $state(false);

	async function loadStorage(refresh = false) {
		storageError = '';
		if (refresh) refreshingStorage = true;
		try {
			const response = await fetch(`/api/storage${refresh ? '?refresh=true' : ''}`);
			const data = await response.json().catch(() => ({}));
			if (!response.ok) {
				if (response.status === 401) onUnauthorized();
				throw new Error(data.detail || 'Storage unavailable');
			}
			storage = data as StorageData;
		} catch (error) {
			storageError = error instanceof Error ? error.message : 'Storage unavailable';
		} finally {
			refreshingStorage = false;
		}
	}

	$effect(() => {
		if (open) {
			void loadStorage();
		}
	});
</script>

<Dialog.Root bind:open>
	<Dialog.Content class="gap-0 p-0 sm:max-w-[480px]">
		<div class="border-b border-border px-4 pt-4 pr-14 pb-3 sm:px-5">
			<Dialog.Header class="gap-1">
				<div class="flex items-center gap-2">
					<Dialog.Title>Storage</Dialog.Title><Button
						variant="ghost"
						size="icon-xs"
						class="size-5 shrink-0"
						onclick={() => loadStorage(true)}
						disabled={refreshingStorage}
						aria-label="Refresh storage details"
						><ArrowClockwise class={`size-3 ${refreshingStorage ? 'animate-spin' : ''}`} /></Button
					>
				</div>
			</Dialog.Header>
		</div>

		<div class="max-h-[70vh] overflow-y-auto bg-muted/20 px-3 py-2.5">
			{#if storageError}
				<Alert.Root variant="destructive"
					><Alert.Description>{storageError}</Alert.Description></Alert.Root
				>
			{:else if storage}
				<div class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-3">
					<div
						class="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-4"
					>
						<div class="bg-card px-2.5 py-2 text-center">
							<strong class="block text-sm font-semibold tabular-nums"
								>{storage.used_percent}%</strong
							><span class="mt-0.5 block text-[11px] text-muted-foreground">Used</span>
						</div>
						<div class="bg-card px-2.5 py-2 text-center">
							<strong class="block text-sm font-semibold tabular-nums"
								>{storage.volumes.length}</strong
							><span class="mt-0.5 block text-[11px] text-muted-foreground">Volumes</span>
						</div>
						<div class="bg-card px-2.5 py-2 text-center">
							<strong class="block text-sm font-semibold tabular-nums"
								>{formatBytes(storage.total_bytes)}</strong
							><span class="mt-0.5 block text-[11px] text-muted-foreground">Total</span>
						</div>
						<div class="bg-card px-2.5 py-2 text-center">
							<strong class="block text-sm font-semibold tabular-nums"
								>{formatBytes(storage.free_bytes)}</strong
							><span class="mt-0.5 block text-[11px] text-muted-foreground">Free</span>
						</div>
					</div>
					{#each storage.volumes as volume}
						<div class="min-w-0 rounded-xl border border-border bg-card p-3">
							<div class="mb-2.5 flex items-center gap-2.5">
								<span class="grid size-8 shrink-0 place-items-center rounded-lg bg-muted">
									{#if volume.total_bytes < 1024 ** 4}<Package
											class="size-3.5 text-muted-foreground"
										/>
									{:else if volume.total_bytes < 4 * 1024 ** 4}<HardDrive
											class="size-3.5 text-muted-foreground"
										/>
									{:else}<Database class="size-3.5 text-muted-foreground" />{/if}
								</span>
								<div class="min-w-0 flex-1">
									<strong
										class="block truncate text-[13px] font-medium tracking-tight"
										title={volume.name}>{volume.name}</strong
									>
									<div class="mt-0.5 flex min-w-0 gap-1 font-mono text-xs text-muted-foreground">
										<span class="min-w-0 truncate" title={volume.path}>{volume.path}</span>
										<span class="shrink-0">· {volume.filesystem}</span>
									</div>
								</div>
								<span class="shrink-0 font-mono text-xs font-medium tabular-nums text-foreground"
									>{volume.used_percent}%</span
								>
							</div>
							<div
								class="h-1 overflow-hidden rounded-full bg-muted"
								role="progressbar"
								aria-label={`${volume.name} storage used`}
								aria-valuemin="0"
								aria-valuemax="100"
								aria-valuenow={volume.used_percent}
								aria-valuetext={`${volume.used_percent}% used, ${formatBytes(volume.free_bytes)} free`}
							>
								<div
									class="h-full rounded-full bg-foreground transition-[width] duration-500"
									style={`width: ${Math.min(volume.used_percent, 100)}%`}
								></div>
							</div>
							<div class="mt-2 flex justify-between gap-2 font-mono text-xs text-muted-foreground">
								<span>{formatBytes(volume.used_bytes)} used</span><span
									>{formatBytes(volume.free_bytes)} free</span
								>
							</div>
						</div>
					{/each}
				</div>
			{:else}
				<div
					class="flex items-center justify-center gap-2 rounded-lg border border-border bg-background px-4 py-8 text-[13px] text-muted-foreground"
				>
					<CircleNotch class="size-3.5 animate-spin" /> Loading storage…
				</div>
			{/if}
		</div>
	</Dialog.Content>
</Dialog.Root>
