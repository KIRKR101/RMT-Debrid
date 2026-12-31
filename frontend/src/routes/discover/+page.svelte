<script lang="ts">
	import { CircleNotch, MagnifyingGlass, X } from 'phosphor-svelte';
	import * as Alert from '$lib/components/ui/alert';
	import * as Select from '$lib/components/ui/select';
	import { Button } from '$lib/components/ui/button';
	import { Input } from '$lib/components/ui/input';
	import { toast } from 'svelte-sonner';
	import SiteHeader from '$lib/components/site-header.svelte';
	import TitlePicker from '$lib/components/discover/title-picker.svelte';
	import ReleaseList from '$lib/components/discover/release-list.svelte';
	import DiscoverDialogs from '$lib/components/discover/discover-dialogs.svelte';
	import type { Release, SelectionFile, Title, TitleDetails } from '$lib/components/discover/types';

	let query = $state('');
	let mediaType = $state<'movie' | 'series'>('movie');
	let titles = $state<Title[]>([]);
	let searched = $state(false);
	let selected = $state<Title | null>(null);
	let selectedDetails = $state<TitleDetails | null>(null);
	let detailsLoading = $state(false);
	let season = $state<number | undefined>(undefined);
	let episode = $state<number | undefined>(undefined);
	let releases = $state<Release[]>([]);
	let searching = $state(false);
	let titleSearchError = $state('');
	let loadingReleases = $state(false);
	let releaseError = $state('');
	let loadingMore = $state(false);
	let canLoadMore = $state(false);
	let action = $state<string | null>(null);
	let destinationOpen = $state(false);
	let destinationRelease = $state<Release | null>(null);
	let destinationFolder = $state('');
	let added = $state(new Set<string>());
	let selectionOpen = $state(false);
	let selectionLoading = $state(false);
	let selectionSubmitting = $state(false);
	let selectionTaskId = $state<string | null>(null);
	let selectionTaskName = $state('torrent');
	let selectionFiles = $state<SelectionFile[]>([]);
	let selectedFileIds = $state<number[]>([]);
	let releaseQuery = $state('');
	let quality = $state('All quality');
	let releaseType = $state('All types');
	let releaseSource = $state('All sources');
	let sort = $state('Best match');
	let episodeError = $state('');

	async function searchTitles() {
		if (query.trim().length < 2 || searching) return;
		searching = true;
		searched = true;
		titleSearchError = '';
		releaseError = '';
		titles = [];
		selected = null;
		selectedDetails = null;
		releases = [];
		try {
			const response = await fetch(
				`/api/discover/search?q=${encodeURIComponent(query.trim())}&type=${mediaType}`
			);
			const data = await response.json();
			if (!response.ok) throw new Error(data.detail || 'Search failed');
			titles = data.titles;
			if (!titles.length) toast.info('No matching titles found.');
		} catch (error) {
			titleSearchError = error instanceof Error ? error.message : 'Search failed';
		} finally {
			searching = false;
		}
	}

	async function chooseTitle(title: Title) {
		selected = title;
		mediaType = title.media_type;
		season = undefined;
		episode = undefined;
		episodeError = '';
		releases = [];
		releaseError = '';
		clearFilters();
		selectedDetails = null;
		void loadTitleDetails(title);
		if (title.media_type === 'movie') await loadReleases();
	}

	async function loadTitleDetails(title: Title) {
		detailsLoading = true;
		try {
			const response = await fetch(`/api/discover/${title.media_type}/${title.imdb_id}/details`);
			const data = await response.json();
			if (!response.ok) return;
			if (selected?.imdb_id !== title.imdb_id) return;
			selectedDetails = data as TitleDetails;
		} catch {
			// Details are enhancement-only; the card still works without them.
		} finally {
			if (selected?.imdb_id === title.imdb_id) detailsLoading = false;
		}
	}

	function clearSelection() {
		selected = null;
		selectedDetails = null;
		season = undefined;
		episode = undefined;
		episodeError = '';
		releases = [];
		releaseError = '';
		clearFilters();
	}

	async function loadReleases() {
		const item = selected;
		if (!item || loadingReleases) return;
		if (!validateEpisodeSelection()) return;
		loadingReleases = true;
		releaseError = '';
		releases = [];
		releaseSource = 'All sources';
		canLoadMore = false;
		const errors: unknown[] = [];
		try {
			const torrentioRequest = fetchReleases(item, 'Torrentio');
			const prowlarrRequest = fetchReleases(item, 'Prowlarr');
			try {
				const data = await torrentioRequest;
				releases = mergeReleases([], data.releases);
			} catch (error) {
				errors.push(error);
			}
			try {
				const data = await prowlarrRequest;
				releases = mergeReleases(releases, data.releases);
				canLoadMore = data.has_more;
			} catch (error) {
				errors.push(error);
			}
			if (!releases.length && errors.length) throw errors[0];
			if (!releases.length) toast.info('No releases found for that selection.');
		} catch (error) {
			releaseError = error instanceof Error ? error.message : 'Release search failed';
		} finally {
			loadingReleases = false;
		}
	}

	function mergeReleases(current: Release[], incoming: Release[]) {
		const merged = new Map(current.map((release) => [release.info_hash, release]));
		for (const release of incoming) {
			const existing = merged.get(release.info_hash);
			if (!existing) {
				merged.set(release.info_hash, release);
				continue;
			}
			existing.sources = [
				...new Set([
					...(existing.sources ?? [existing.source]),
					...(release.sources ?? [release.source])
				])
			];
		}
		return [...merged.values()];
	}

	async function fetchReleases(item: Title, source: string, limit?: number) {
		const params = new URLSearchParams();
		if (
			item.media_type === 'series' &&
			typeof season === 'number' &&
			Number.isInteger(season) &&
			season > 0
		)
			params.set('season', String(season));
		if (
			item.media_type === 'series' &&
			typeof episode === 'number' &&
			Number.isInteger(episode) &&
			episode > 0
		)
			params.set('episode', String(episode));
		params.set('title', item.title);
		if (item.year) params.set('year', item.year);
		params.set('source', source);
		if (limit) params.set('limit', String(limit));
		const suffix = params.toString() ? `?${params}` : '';
		const response = await fetch(`/api/discover/${item.media_type}/${item.imdb_id}${suffix}`);
		const data = await response.json();
		if (!response.ok) throw new Error(data.detail || 'Release search failed');
		return data as { releases: Release[]; has_more: boolean };
	}

	async function loadMore() {
		const item = selected;
		if (!item || loadingMore) return;
		loadingMore = true;
		try {
			const data = await fetchReleases(item, 'Prowlarr', 100);
			const previousCount = releases.length;
			releases = mergeReleases(releases, data.releases);
			canLoadMore = data.has_more;
			if (releases.length === previousCount) toast.info('No additional Prowlarr releases found.');
		} catch (error) {
			releaseError = error instanceof Error ? error.message : 'Could not load more releases';
		} finally {
			loadingMore = false;
		}
	}

	function clearFilters() {
		releaseQuery = '';
		quality = 'All quality';
		releaseType = 'All types';
		releaseSource = 'All sources';
		sort = 'Best match';
	}

	function validateEpisodeSelection() {
		episodeError = '';
		const seasonValue = season;
		const episodeValue = episode;
		const hasSeason = seasonValue != null;
		const hasEpisode = episodeValue != null;
		if (hasEpisode && !hasSeason) {
			episodeError = 'Enter a season before choosing an episode.';
			return false;
		}
		if (
			(hasSeason && (!Number.isInteger(seasonValue) || (seasonValue ?? 0) < 1)) ||
			(hasEpisode && (!Number.isInteger(episodeValue) || (episodeValue ?? 0) < 1))
		) {
			episodeError = 'Season and episode must be positive whole numbers.';
			return false;
		}
		return true;
	}

	async function addToRd(release: Release) {
		action = `${release.info_hash}:rd`;
		try {
			const response = await fetch('/api/discover/add-to-rd', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ info_hash: release.info_hash })
			});
			const data = await response.json();
			if (!response.ok) throw new Error(data.detail || 'Real-Debrid rejected the magnet');
			added = new Set(added).add(release.info_hash);
			toast.success('Added to Real-Debrid.');
			await promptSelection(data.id, release.title);
		} catch (error) {
			toast.error(error instanceof Error ? error.message : 'Could not add to Real-Debrid');
		} finally {
			action = null;
		}
	}

	async function download(release: Release) {
		action = `${release.info_hash}:download`;
		try {
			const response = await fetch('/api/discover/download', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					info_hash: release.info_hash,
					download_folder: destinationFolder.trim() || null
				})
			});
			const data = await response.json();
			if (!response.ok) throw new Error(data.detail || 'Download failed');
			destinationOpen = false;
			toast.success('Added to server downloads.');
			await promptSelection(data.id, release.title);
		} catch (error) {
			toast.error(error instanceof Error ? error.message : 'Download failed');
		} finally {
			action = null;
		}
	}

	async function promptSelection(taskId: string, name: string) {
		selectionLoading = true;
		try {
			const response = await fetch(`/api/download/${taskId}/files`);
			const data = await response.json();
			if (!response.ok || data.status !== 'selecting_files') return;
			selectionTaskId = taskId;
			selectionTaskName = name;
			selectionFiles = data.files ?? [];
			selectedFileIds = selectionFiles
				.filter((file) => file.selected)
				.map((file) => file.id)
				.filter((id): id is number => id != null);
			selectionOpen = true;
		} catch (error) {
			toast.error(error instanceof Error ? error.message : 'Could not load file selection');
		} finally {
			selectionLoading = false;
		}
	}

	async function submitSelection() {
		if (!selectionTaskId || !selectedFileIds.length || selectionSubmitting) return;
		selectionSubmitting = true;
		try {
			const response = await fetch(`/api/download/${selectionTaskId}/files`, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ file_ids: selectedFileIds })
			});
			const data = await response.json();
			if (!response.ok) throw new Error(data.detail || 'Could not select files');
			selectionOpen = false;
			toast.success('File selection saved.');
		} catch (error) {
			toast.error(error instanceof Error ? error.message : 'Could not select files');
		} finally {
			selectionSubmitting = false;
		}
	}
</script>

<svelte:head>
	<title>Discover — RMT-Debrid</title>
	<meta
		name="description"
		content="Search for movies and shows, then add releases to Real-Debrid."
	/>
</svelte:head>

<main class="min-h-dvh bg-background text-foreground">
	<SiteHeader onLogout={() => (window.location.href = '/')} />

	<div class="page-shell">
		<div class="page-heading">
			<div>
				<h1 class="text-[22px] leading-7 font-semibold tracking-tight text-foreground">Discover</h1>
				<p class="mt-1 font-mono text-xs tabular-nums text-muted-foreground">
					Search movies and shows, then send releases to Real-Debrid.
				</p>
			</div>
		</div>
		<div class="console-strip px-3 py-3 sm:px-5 sm:py-4">
			<div class="mb-3 flex items-center justify-between gap-3">
				<p class="text-sm font-semibold tracking-tight text-foreground">Find a release</p>
				<span class="shrink-0 font-mono text-[10px] tracking-wide text-muted-foreground"
					>MOVIE / TV</span
				>
			</div>
			<form
				class="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center"
				onsubmit={(event) => {
					event.preventDefault();
					searchTitles();
				}}
			>
				<span class="sr-only" id="media-type-label">Media type</span>
				<div class="w-full shrink-0 sm:w-32">
					<Select.Root type="single" bind:value={mediaType} name="media-type">
						<Select.Trigger aria-labelledby="media-type-label" class="h-8 w-full text-xs"
							><span data-slot="select-value">{mediaType === 'movie' ? 'Movie' : 'TV show'}</span
							></Select.Trigger
						>
						<Select.Content
							><Select.Item value="movie" label="Movie">Movie</Select.Item><Select.Item
								value="series"
								label="TV show">TV show</Select.Item
							></Select.Content
						>
					</Select.Root>
				</div>
				<label class="sr-only" for="title-search">Title</label>
				<div class="relative min-w-0 flex-1">
					<Input
						id="title-search"
						bind:value={query}
						placeholder="Search for a movie or show…"
						autocomplete="off"
						class="h-8 border-transparent bg-muted/60 pr-8 text-[13px] placeholder:text-[13px]"
					/>
					{#if query}
						<button
							type="button"
							onclick={() => (query = '')}
							aria-label="Clear title search"
							class="absolute top-1/2 right-2 grid size-6 -translate-y-1/2 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
						>
							<X class="size-3.5" />
						</button>
					{/if}
				</div>
				<Button
					type="submit"
					class="h-8 w-full shrink-0 px-4 text-[13px] sm:w-auto"
					disabled={searching || query.trim().length < 2}
					>{#if searching}<CircleNotch class="size-3.5 animate-spin" />{:else}<MagnifyingGlass
							class="size-3.5"
						/>{/if} Search</Button
				>
			</form>
		</div>
		{#if titleSearchError}
			<Alert.Root
				variant="destructive"
				class="flex items-center justify-between gap-3"
				role="alert"
			>
				<Alert.Description class="min-w-0 flex-1">{titleSearchError}</Alert.Description>
				<Button variant="outline" size="xs" class="h-7 shrink-0" onclick={() => void searchTitles()}
					>Retry search</Button
				>
			</Alert.Root>
		{/if}

		<TitlePicker
			{titles}
			{searching}
			{searched}
			{selected}
			{selectedDetails}
			{detailsLoading}
			bind:season
			bind:episode
			{episodeError}
			{loadingReleases}
			onChooseTitle={(title) => void chooseTitle(title)}
			onClearSelection={clearSelection}
			onFindReleases={() => void loadReleases()}
		/>

		<ReleaseList
			{selected}
			{releases}
			{loadingReleases}
			{releaseError}
			{loadingMore}
			{canLoadMore}
			{action}
			{added}
			bind:releaseQuery
			bind:quality
			bind:releaseType
			bind:releaseSource
			bind:sort
			onClearFilters={clearFilters}
			onRetryReleases={() => void loadReleases()}
			onLoadMore={() => void loadMore()}
			onAddToRd={(release) => void addToRd(release)}
			onChooseDownload={(release) => {
				destinationRelease = release;
				destinationFolder = '';
				destinationOpen = true;
			}}
		/>
	</div>
</main>

<DiscoverDialogs
	bind:selectionOpen
	{selectionLoading}
	{selectionSubmitting}
	{selectionTaskName}
	{selectionFiles}
	bind:selectedFileIds
	onSubmitSelection={() => void submitSelection()}
	bind:destinationOpen
	{destinationRelease}
	bind:destinationFolder
	{action}
	onConfirmDownload={(release) => void download(release)}
/>
