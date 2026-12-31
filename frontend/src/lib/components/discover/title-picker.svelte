<script lang="ts">
	import {
		ArrowCounterClockwise,
		CircleNotch,
		FilmSlate,
		MagnifyingGlass,
		Star,
		Television
	} from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import {
		Card,
		CardContent,
		CardDescription,
		CardHeader,
		CardTitle
	} from '$lib/components/ui/card';
	import { Input } from '$lib/components/ui/input';
	import { Skeleton } from '$lib/components/ui/skeleton';
	import type { Title, TitleDetails } from './types';

	let {
		titles,
		searching,
		searched,
		selected,
		selectedDetails,
		detailsLoading,
		season = $bindable<number | undefined>(undefined),
		episode = $bindable<number | undefined>(undefined),
		episodeError,
		loadingReleases,
		onChooseTitle,
		onClearSelection,
		onFindReleases
	}: {
		titles: Title[];
		searching: boolean;
		searched: boolean;
		selected: Title | null;
		selectedDetails: TitleDetails | null;
		detailsLoading: boolean;
		season?: number;
		episode?: number;
		episodeError: string;
		loadingReleases: boolean;
		onChooseTitle: (title: Title) => void;
		onClearSelection: () => void;
		onFindReleases: () => void;
	} = $props();

	const selectedMetaLine = $derived(
		selected
			? [
					selected.year || selectedDetails?.year || '',
					...(selectedDetails?.genres ?? []),
					selectedDetails?.runtime || '',
					selected.media_type === 'movie' ? '' : 'TV show'
				].filter(Boolean)
			: []
	);
	const selectedMetaLineShort = $derived(
		selected
			? [
					selected.year || selectedDetails?.year || '',
					...(selectedDetails?.genres ?? []).slice(0, 1)
				].filter(Boolean)
			: []
	);
	const selectedPoster = $derived(selected?.poster || selectedDetails?.poster || '');
</script>

{#if searching}
	<section class="grid gap-3" aria-label="Loading title results" aria-busy="true">
		<div class="section-heading">
			<h2 class="text-sm font-semibold tracking-tight">Finding titles</h2>
		</div>
		<div class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
			{#each [0, 1, 2, 3, 4] as i (i)}
				<div class="overflow-hidden rounded-lg border border-border bg-card">
					<Skeleton class="aspect-[2/3] w-full rounded-none" />
					<div class="grid gap-2 p-3">
						<Skeleton class="h-3.5 w-3/4" /><Skeleton class="h-3 w-1/3" />
					</div>
				</div>
			{/each}
		</div>
	</section>
{:else if searched && !titles.length}
	<div
		class="rounded-lg border border-dashed border-border px-6 py-10 text-center"
		role="status"
	>
		<p class="text-sm font-medium">No titles found</p>
		<p class="mt-1 text-xs text-muted-foreground">
			Try the full title, or switch between movies and TV shows.
		</p>
	</div>
{/if}

{#if titles.length}
	{#if selected}
		<section
			class="flex overflow-hidden rounded-lg border border-border bg-card"
			aria-label="Selected title"
		>
			{#if selectedPoster}
				<img
					src={selectedPoster}
					alt={`Poster for ${selected.title}`}
					loading="lazy"
					referrerpolicy="no-referrer"
					class="w-20 shrink-0 self-stretch bg-muted object-cover sm:w-32"
				/>
			{:else}
				<span
					class="grid w-20 shrink-0 place-items-center self-stretch bg-muted text-muted-foreground sm:w-32"
					aria-hidden="true"
					>{#if selected.media_type === 'movie'}<FilmSlate class="size-6" />{:else}<Television
							class="size-6"
						/>{/if}</span
				>
			{/if}
			<div class="flex min-w-0 flex-1 flex-col gap-1.5 p-3 sm:gap-2 sm:p-5">
				<div class="min-w-0">
					<h3
						class="truncate text-base leading-6 font-semibold tracking-tight sm:text-lg"
						title={selected.title}
					>
						{selected.title}
					</h3>
					<p
						class="mt-1 truncate font-mono text-xs tabular-nums text-muted-foreground sm:hidden"
					>
						{selectedMetaLineShort.length ? selectedMetaLineShort.join(' · ') : 'Year unknown'}
					</p>
					<p class="mt-1 hidden font-mono text-xs tabular-nums text-muted-foreground sm:block">
						{selectedMetaLine.length ? selectedMetaLine.join(' · ') : 'Year unknown'}
					</p>
				</div>
				{#if detailsLoading}
					<div class="hidden gap-2 sm:grid" aria-hidden="true">
						<Skeleton class="h-3.5 w-full" /><Skeleton class="h-3.5 w-5/6" />
					</div>
				{:else if selectedDetails?.description}
					<p
						class="hidden max-w-[62ch] text-sm leading-6 text-muted-foreground sm:line-clamp-3"
					>
						{selectedDetails.description}
					</p>
				{/if}
				<div class="mt-auto flex items-center justify-between gap-3 pt-1">
					{#if !detailsLoading && selectedDetails?.rating}
						<span
							class="flex items-center gap-1.5 font-mono text-xs tabular-nums text-muted-foreground"
						>
							<Star
								weight="fill"
								class="size-3.5 text-amber-500"
								aria-hidden="true"
							/>{selectedDetails.rating}
						</span>
					{:else}
						<span></span>
					{/if}
					<Button
						variant="ghost"
						size="xs"
						class="h-7 shrink-0 text-muted-foreground hover:text-foreground"
						onclick={onClearSelection}
					>
						<ArrowCounterClockwise class="size-3.5" /><span class="sm:hidden">Change</span><span
							class="hidden sm:inline">Choose different</span
						>
					</Button>
				</div>
			</div>
		</section>
	{:else}
		<section class="grid gap-3" aria-label="Title results">
			<div class="section-heading">
				<h2 class="text-sm font-semibold tracking-tight">Choose a title</h2>
				<span class="shrink-0 font-mono text-xs font-normal text-muted-foreground"
					>{titles.length} matches</span
				>
			</div>
			<div class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
				{#each titles as title (title.imdb_id)}
					<button
						type="button"
						class="group min-w-0 cursor-pointer overflow-hidden rounded-lg border border-border bg-card text-left transition-colors duration-150 hover:bg-muted/40 focus-visible:outline-1 focus-visible:outline-offset-1 focus-visible:outline-ring"
						onclick={() => onChooseTitle(title)}
						aria-label={`Select ${title.title}`}
					>
						<span class="block aspect-[2/3] w-full overflow-hidden bg-muted">
							{#if title.poster}
								<img
									src={title.poster}
									alt={`Poster for ${title.title}`}
									loading="lazy"
									referrerpolicy="no-referrer"
									class="size-full object-cover transition-transform duration-150 group-hover:scale-[1.02]"
								/>
							{:else}
								<span
									class="grid size-full place-items-center text-muted-foreground"
									aria-hidden="true"
									>{#if title.media_type === 'movie'}<FilmSlate
											class="size-6"
										/>{:else}<Television class="size-6" />{/if}</span
								>
							{/if}
						</span>
						<span class="block p-3">
							<span
								class="block truncate text-sm leading-5 font-medium tracking-tight"
								title={title.title}>{title.title}</span
							>
							<span class="mt-0.5 block font-mono text-xs tabular-nums text-muted-foreground"
								>{title.year || 'Year unknown'} ·
								{title.media_type === 'movie' ? 'Movie' : 'TV'}</span
							>
						</span>
					</button>
				{/each}
			</div>
		</section>
	{/if}
{/if}

{#if selected?.media_type === 'series'}
	<Card
		class="w-full gap-0 rounded-lg border-border py-0 sm:flex-row sm:items-center sm:rounded-r-none"
	>
		<CardHeader
			class="shrink-0 border-b border-border px-3 py-3 sm:w-52 sm:rounded-tr-none sm:border-r sm:border-b-0 sm:px-4"
			><CardTitle class="text-sm font-semibold">Which episode?</CardTitle><CardDescription
				class="text-xs">Leave both blank to search the whole show.</CardDescription
			></CardHeader
		>
		<CardContent
			class="flex min-w-0 flex-col gap-2 px-3 py-3 sm:flex-1 sm:flex-row sm:items-end sm:px-4"
		>
			<div class="grid grid-cols-2 gap-2 sm:contents">
				<label for="season-input" class="grid min-w-0 gap-1.5 text-xs font-medium"
					>Season<Input
						id="season-input"
						type="number"
						min="1"
						bind:value={season}
						placeholder="Any"
						class="h-8 w-full text-[13px] sm:w-24"
						aria-invalid={!!episodeError}
						aria-describedby="episode-help"
					/></label
				>
				<label for="episode-input" class="grid min-w-0 gap-1.5 text-xs font-medium"
					>Episode<Input
						id="episode-input"
						type="number"
						min="1"
						bind:value={episode}
						placeholder="Any"
						class="h-8 w-full text-[13px] sm:w-24"
						aria-invalid={!!episodeError}
						aria-describedby="episode-help"
					/></label
				>
			</div>
			<Button
				type="button"
				size="sm"
				class="h-8 w-full shrink-0 sm:w-auto"
				onclick={onFindReleases}
				disabled={loadingReleases}
				>{#if loadingReleases}<CircleNotch
						class="size-3.5 animate-spin"
					/>{:else}<MagnifyingGlass class="size-3.5" />{/if} Find releases</Button
			>
		</CardContent>
		{#if episodeError}<p
				id="episode-help"
				class="px-3 pb-3 text-xs text-destructive sm:px-4"
				role="alert"
			>
				{episodeError}
			</p>{/if}
	</Card>
{/if}
