<script lang="ts">
	import {
		Check,
		CircleNotch,
		Download,
		MagnifyingGlass,
		Upload,
		X
	} from 'phosphor-svelte';
	import * as Alert from '$lib/components/ui/alert';
	import * as Select from '$lib/components/ui/select';
	import { Button } from '$lib/components/ui/button';
	import { Input } from '$lib/components/ui/input';
	import type { Release, Title } from './types';

	let {
		selected,
		releases,
		loadingReleases,
		releaseError,
		loadingMore,
		canLoadMore,
		action,
		added,
		releaseQuery = $bindable(''),
		quality = $bindable('All quality'),
		releaseType = $bindable('All types'),
		releaseSource = $bindable('All sources'),
		sort = $bindable('Best match'),
		onClearFilters,
		onRetryReleases,
		onLoadMore,
		onAddToRd,
		onChooseDownload
	}: {
		selected: Title | null;
		releases: Release[];
		loadingReleases: boolean;
		releaseError: string;
		loadingMore: boolean;
		canLoadMore: boolean;
		action: string | null;
		added: Set<string>;
		releaseQuery: string;
		quality: string;
		releaseType: string;
		releaseSource: string;
		sort: string;
		onClearFilters: () => void;
		onRetryReleases: () => void;
		onLoadMore: () => void;
		onAddToRd: (release: Release) => void;
		onChooseDownload: (release: Release) => void;
	} = $props();

	const qualityFilters = ['All quality', '4K / UHD', '1080p', '720p'] as const;
	const typeFilters = ['All types', 'WEB-DL', 'BluRay', 'Remux', 'Encode'] as const;
	const sourceFilters = $derived([
		'All sources',
		...new Set(releases.flatMap((release) => release.sources ?? [release.source]))
	]);

	const filteredReleases = $derived(
		[...releases]
			.filter((release) => {
				const text = `${release.title} ${release.name}`.toLowerCase();
				const q = releaseQuery.trim().toLowerCase();
				const matchesQuery = !q || text.includes(q);
				const matchesQuality =
					quality === 'All quality' ||
					(quality === '4K / UHD' ? /\b(2160p|4k|uhd)\b/i.test(text) : text.includes(quality));
				const matchesType = releaseType === 'All types' || text.includes(releaseType.toLowerCase());
				const matchesSource =
					releaseSource === 'All sources' ||
					(release.sources ?? [release.source]).includes(releaseSource);
				return matchesQuery && matchesQuality && matchesType && matchesSource;
			})
			.sort((a, b) => (sort === 'Name A–Z' ? a.title.localeCompare(b.title) : 0))
	);

	const filtersActive = $derived(
		Boolean(
			releaseQuery.trim() ||
				quality !== 'All quality' ||
				releaseType !== 'All types' ||
				releaseSource !== 'All sources' ||
				sort !== 'Best match'
		)
	);

	const releaseCountLabel = $derived(
		filteredReleases.length === releases.length
			? `${releases.length}`
			: `${filteredReleases.length} of ${releases.length}`
	);
</script>

{#if releases.length}
	<section class="grid gap-3" aria-label="Torrent releases">
		<div class="section-heading flex-wrap">
			<h2 class="text-sm font-semibold tracking-tight">
				Available releases <span class="font-mono text-xs font-normal text-muted-foreground"
					>({releaseCountLabel})</span
				>
			</h2>
			<div class="flex shrink-0 items-center gap-2">
				<span class="hidden text-xs text-muted-foreground sm:block">Sort</span><span
					class="sr-only">Sort releases</span
				><Select.Root type="single" bind:value={sort}
					><Select.Trigger class="h-7 w-32 text-xs"
						><span data-slot="select-value">{sort}</span></Select.Trigger
					><Select.Content sideOffset={4}
						><Select.Item value="Best match" label="Best match">Best match</Select.Item
						><Select.Item value="Name A–Z" label="Name A–Z">Name A–Z</Select.Item
						></Select.Content
					></Select.Root
				>
			</div>
		</div>
		<div class="grid gap-3 rounded-lg border border-border bg-card p-2.5 sm:p-3">
			<div class="relative min-w-0">
				<MagnifyingGlass
					class="pointer-events-none absolute top-1/2 left-3 size-3.5 -translate-y-1/2 text-muted-foreground"
				/>
				<Input
					bind:value={releaseQuery}
					placeholder="Filter releases…"
					class="h-8 border-transparent bg-muted/60 pr-8 pl-8 text-[13px] placeholder:text-[13px]"
					aria-label="Filter releases by name"
				/>
				{#if releaseQuery}
					<button
						type="button"
						onclick={() => (releaseQuery = '')}
						aria-label="Clear release filter"
						class="absolute top-1/2 right-2 grid size-6 -translate-y-1/2 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
					>
						<X class="size-3.5" />
					</button>
				{/if}
			</div>
			<div class="grid grid-cols-1 gap-2 min-[480px]:grid-cols-3 sm:grid-cols-3">
				<label class="grid min-w-0 gap-1.5 text-[11px] font-medium text-muted-foreground">
					<span>Quality</span>
					<Select.Root type="single" bind:value={quality}>
						<Select.Trigger size="sm" aria-label="Filter by quality" class="h-8 w-full text-xs"
							><span data-slot="select-value">{quality}</span></Select.Trigger
						>
						<Select.Content sideOffset={4}
							>{#each qualityFilters as option}<Select.Item value={option} label={option}
									>{option}</Select.Item
								>{/each}</Select.Content
						>
					</Select.Root>
				</label>
				<label class="grid min-w-0 gap-1.5 text-[11px] font-medium text-muted-foreground">
					<span>Format</span>
					<Select.Root type="single" bind:value={releaseType}>
						<Select.Trigger size="sm" aria-label="Filter by format" class="h-8 w-full text-xs"
							><span data-slot="select-value">{releaseType}</span></Select.Trigger
						>
						<Select.Content sideOffset={4}
							>{#each typeFilters as option}<Select.Item value={option} label={option}
									>{option}</Select.Item
								>{/each}</Select.Content
						>
					</Select.Root>
				</label>
				<label class="grid min-w-0 gap-1.5 text-[11px] font-medium text-muted-foreground">
					<span>Source</span>
					<Select.Root type="single" bind:value={releaseSource}>
						<Select.Trigger size="sm" aria-label="Filter by source" class="h-8 w-full text-xs"
							><span data-slot="select-value">{releaseSource}</span></Select.Trigger
						>
						<Select.Content sideOffset={4}
							>{#each sourceFilters as option}<Select.Item value={option} label={option}
									>{option}</Select.Item
								>{/each}</Select.Content
						>
					</Select.Root>
				</label>
			</div>
			{#if filtersActive}
				<div class="flex justify-end border-t border-border/60 pt-2">
					<Button variant="ghost" size="xs" class="h-7 shrink-0" onclick={onClearFilters}
						>Clear filters</Button
					>
				</div>
			{/if}
		</div>
		{#if releaseError && !filteredReleases.length}
			<Alert.Root
				variant="destructive"
				class="flex items-center justify-between gap-3"
				role="alert"
			>
				<Alert.Description class="min-w-0 flex-1">{releaseError}</Alert.Description>
				<Button variant="outline" size="xs" class="h-7 shrink-0" onclick={onRetryReleases}
					>Retry releases</Button
				>
			</Alert.Root>
		{/if}
		{#if filteredReleases.length}
			<div class="ledger">
				{#each filteredReleases as release (release.info_hash)}
					<div
						class="ledger-row row-enter group flex flex-col gap-3 sm:flex-row sm:items-center sm:gap-4"
					>
						<div
							class="grid size-8 shrink-0 place-items-center rounded-md border border-border font-mono text-[10px] font-semibold tracking-wide text-muted-foreground"
							title={release.source}
							aria-label={`Source: ${release.source}`}
						>
							{release.source === 'Torrentio'
								? 'TOR'
								: release.source === 'Prowlarr'
									? 'PRO'
									: 'SRC'}
						</div>
						<div class="min-w-0 flex-1">
							<p
								class="line-clamp-2 break-words text-sm leading-5 font-medium tracking-tight"
								title={release.title}
							>
								{release.title}
							</p>
							<div
								class="mt-1 flex min-w-0 items-center gap-1.5 font-mono text-[11px] text-muted-foreground"
							>
								<span
									class="min-w-0 shrink line-clamp-2 break-words text-xs"
									title={release.name || release.source}>{release.name || release.source}</span
								>{#if (release.sources ?? []).length > 1}<span
										class="hidden shrink-0 rounded-full border border-border px-1.5 py-px text-[10px] sm:inline-block"
										>{(release.sources ?? []).join(' + ')}</span
									>{/if}<span class="shrink-0 tabular-nums">{release.info_hash.slice(0, 8)}…</span
								>
							</div>
						</div>
						<div class="flex w-full shrink-0 gap-2 sm:w-auto">
							<Button
								class="h-7 min-w-0 flex-1 px-3 text-xs sm:flex-none"
								size="sm"
								variant="outline"
								title="Add to Real-Debrid"
								aria-label={`Add ${release.title} to Real-Debrid`}
								disabled={action !== null || added.has(release.info_hash)}
								onclick={() => onAddToRd(release)}
								>{#if added.has(release.info_hash)}<Check class="size-3.5" /><span>Added</span
									>{:else if action === `${release.info_hash}:rd`}<CircleNotch
										class="size-3.5 animate-spin"
									/><span>Adding…</span>{:else}<Upload class="size-3.5" /><span>Add to RD</span
									>{/if}</Button
							><Button
								class="h-7 min-w-0 flex-1 px-3 text-xs sm:flex-none"
								size="sm"
								title="Download to server"
								aria-label={`Download ${release.title} to server`}
								disabled={action !== null}
								onclick={() => onChooseDownload(release)}
								>{#if action === `${release.info_hash}:download`}<CircleNotch
										class="size-3.5 animate-spin"
									/><span>Adding…</span>{:else}<Download class="size-3.5" /><span>Download</span
									>{/if}</Button
							>
						</div>
					</div>
				{/each}
			</div>
		{:else}
			<div class="rounded-md border border-dashed border-border px-6 py-10 text-center">
				<p class="text-sm font-medium">No releases match those filters.</p>
				<p class="mt-1 text-xs text-muted-foreground">
					Try clearing a filter or searching for a different release name.
				</p>
				<Button variant="ghost" size="sm" class="mt-3 h-8" onclick={onClearFilters}
					>Clear filters</Button
				>
			</div>
		{/if}
	</section>
	{#if canLoadMore}
		<div class="flex justify-center">
			<Button variant="outline" size="sm" class="h-8" onclick={onLoadMore} disabled={loadingMore}
				>{#if loadingMore}<CircleNotch class="size-3.5 animate-spin" /> Loading more…{:else}Load
					more Prowlarr results{/if}</Button
			>
		</div>
	{/if}
{/if}

{#if selected && loadingReleases}
	<div
		class="flex items-center justify-center gap-2 rounded-md border border-dashed border-border px-6 py-10 text-sm text-muted-foreground"
		role="status"
	>
		<CircleNotch class="size-4 animate-spin" /> Finding releases for {selected.title}…
	</div>
{:else if selected && releaseError && !releases.length}
	<Alert.Root variant="destructive" class="flex items-center justify-between gap-3" role="alert">
		<Alert.Description class="min-w-0 flex-1">{releaseError}</Alert.Description>
		<Button variant="outline" size="xs" class="h-7 shrink-0" onclick={onRetryReleases}
			>Retry releases</Button
		>
	</Alert.Root>
{:else if selected && !releases.length && selected.media_type === 'movie'}
	<div
		class="rounded-md border border-dashed border-border px-6 py-10 text-center"
		role="status"
	>
		<p class="text-sm font-medium">No releases found</p>
		<p class="mt-1 text-xs text-muted-foreground">Try another title or search again later.</p>
		<Button variant="outline" size="sm" class="mt-3 h-8" onclick={onRetryReleases}
			>Search again</Button
		>
	</div>
{/if}
