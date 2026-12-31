<script lang="ts">
	import { onMount } from 'svelte';
	import {
		ArrowClockwise,
		CaretDoubleLeft,
		CaretLeft,
		CaretRight,
		CircleNotch,
		MagnifyingGlass,
		Tray,
		X
	} from 'phosphor-svelte';
	import * as Alert from '$lib/components/ui/alert';
	import { Button } from '$lib/components/ui/button';
	import { Card, CardContent, CardHeader, CardTitle } from '$lib/components/ui/card';
	import { Input } from '$lib/components/ui/input';
	import { Skeleton } from '$lib/components/ui/skeleton';
	import { Switch } from '$lib/components/ui/switch';
	import * as Tooltip from '$lib/components/ui/tooltip';
	import { Label } from '$lib/components/ui/label';
	import EmptyState from '$lib/components/empty-state.svelte';
	import SiteHeader from '$lib/components/site-header.svelte';
	import TorrentRow from '$lib/components/torrents/torrent-row.svelte';
	import TorrentDialogs from '$lib/components/torrents/torrent-dialogs.svelte';
	import type {
		RdFile,
		RdTorrent,
		StreamOptions,
		StreamState
	} from '$lib/components/torrents/types';
	import { toast } from 'svelte-sonner';

	let torrents = $state<RdTorrent[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let error = $state('');
	let query = $state('');
	let activeOnly = $state(false);
	let page = $state(1);
	let hasMore = $state(false);
	let totalCount = $state<number | null>(null);
	let pageCount = $state<number | null>(null);
	const PAGE_SIZE = 50;
	let authChecked = $state(false);
	let authenticated = $state(false);
	let importingId = $state<string | null>(null);
	let importedIds = $state<string[]>([]);
	let destinationOpen = $state(false);
	let destinationFolder = $state('');
	let destinationAction = $state<(() => void) | null>(null);
	let deleteRdDialogOpen = $state(false);
	let pendingDeleteRd = $state<RdTorrent | null>(null);
	let deletingRd = $state(false);
	let expandedTorrentId = $state<string | null>(null);
	let torrentFiles = $state<Record<string, RdFile[]>>({});
	let filesLoading = $state<string | null>(null);
	let filesError = $state<Record<string, string>>({});
	let downloadingFileId = $state<string | null>(null);
	let streamingLinks = $state<Record<string, StreamState>>({});
	let streamingData = $state<Record<string, StreamOptions>>({});
	let streamDialogOpen = $state(false);
	let activeStreamKey = $state<string | null>(null);
	let streamDialogLoading = $state(false);
	const inactiveStatuses = ['downloaded', 'error', 'magnet_error', 'virus', 'dead'];

	const filteredTorrents = $derived(
		torrents.filter((torrent) => {
			if (activeOnly && inactiveStatuses.includes(torrent.status)) return false;
			const q = query.trim().toLowerCase();
			if (!q) return true;
			return torrent.filename.toLowerCase().includes(q) || torrent.status.toLowerCase().includes(q);
		})
	);
	const torrentCountLabel = $derived(
		filteredTorrents.length === 0
			? '0 matching torrents'
			: totalCount != null && !query.trim()
				? `${filteredTorrents.length} of ${totalCount} torrents`
				: `${filteredTorrents.length} matching torrents`
	);

	async function openStreamingDialog(torrent: RdTorrent, file: RdFile) {
		if (file.id == null || !file.individually_downloadable) return;
		const key = `${torrent.id}:${file.id}`;
		if (streamDialogLoading) return;
		delete streamingData[key];
		streamingLinks = { ...streamingLinks, [key]: { status: 'loading' } };
		streamDialogLoading = true;
		activeStreamKey = key;
		streamDialogOpen = true;
		try {
			const response = await fetch(
				`/api/rd/torrents/${encodeURIComponent(torrent.id)}/files/${file.id}/streaming`
			);
			const data = (await response.json().catch(() => null)) as {
				streamable?: unknown;
				streaming_url?: unknown;
				media_infos?: unknown;
				detail?: string;
			} | null;
			if (!response.ok) {
				if (response.status === 401) authenticated = false;
				throw new Error(data?.detail ?? 'Could not load streaming links.');
			}
			if (data?.streamable !== true) {
				streamingLinks = { ...streamingLinks, [key]: { status: 'ready' } };
				toast.info('Streaming is not available for this file.');
				return;
			}
			const options: StreamOptions = {
				streamable: true,
				streaming_url: typeof data.streaming_url === 'string' ? data.streaming_url : '',
				media_infos:
					data.media_infos && typeof data.media_infos === 'object'
						? (data.media_infos as Record<string, unknown>)
						: undefined
			};
			if (!options.streaming_url) {
				streamingLinks = { ...streamingLinks, [key]: { status: 'ready' } };
				toast.info('Streaming is not available for this file.');
				return;
			}
			streamingData = { ...streamingData, [key]: options };
			streamingLinks = { ...streamingLinks, [key]: { status: 'ready' } };
		} catch (err) {
			streamingLinks = { ...streamingLinks, [key]: { status: 'ready' } };
			toast.error(err instanceof Error ? err.message : 'Could not load streaming links.');
		} finally {
			streamDialogLoading = false;
		}
	}

	async function openStreamingPage(torrent: RdTorrent, file: RdFile) {
		if (file.id == null || !file.individually_downloadable) return;
		const popup = window.open('about:blank', '_blank');
		if (!popup) {
			toast.error('Allow pop-ups to open the Real-Debrid player.');
			return;
		}
		try {
			const response = await fetch(
				`/api/rd/torrents/${encodeURIComponent(torrent.id)}/files/${file.id}/streaming`
			);
			const data = (await response.json().catch(() => null)) as {
				streamable?: unknown;
				streaming_url?: unknown;
				detail?: string;
			} | null;
			if (!response.ok) throw new Error(data?.detail ?? 'Could not open the Real-Debrid player.');
			if (
				data?.streamable !== true ||
				typeof data.streaming_url !== 'string' ||
				!data.streaming_url
			) {
				throw new Error('Streaming is not available for this file.');
			}
			popup.location.href = data.streaming_url;
		} catch (err) {
			popup.close();
			toast.error(err instanceof Error ? err.message : 'Could not open the Real-Debrid player.');
		}
	}

	async function toggleTorrentFiles(torrent: RdTorrent) {
		if (expandedTorrentId === torrent.id) {
			expandedTorrentId = null;
			return;
		}
		expandedTorrentId = torrent.id;
		if (torrent.id in torrentFiles) return;
		filesError = { ...filesError, [torrent.id]: '' };
		filesLoading = torrent.id;
		try {
			const response = await fetch(`/api/rd/torrents/${encodeURIComponent(torrent.id)}`);
			const data = (await response.json().catch(() => null)) as {
				files?: unknown;
				detail?: string;
			} | null;
			if (!response.ok) {
				if (response.status === 401) authenticated = false;
				throw new Error(data?.detail ?? 'Could not load torrent files.');
			}
			torrentFiles = {
				...torrentFiles,
				[torrent.id]: Array.isArray(data?.files) ? (data.files as RdFile[]) : []
			};
		} catch (err) {
			filesError = {
				...filesError,
				[torrent.id]: err instanceof Error ? err.message : 'Could not load torrent files.'
			};
		} finally {
			if (filesLoading === torrent.id) filesLoading = null;
		}
	}

	function retryTorrentFiles(torrent: RdTorrent) {
		torrentFiles = Object.fromEntries(
			Object.entries(torrentFiles).filter(([id]) => id !== torrent.id)
		);
		filesError = { ...filesError, [torrent.id]: '' };
		expandedTorrentId = null;
		void toggleTorrentFiles(torrent);
	}

	function chooseDestination(action: () => void) {
		destinationFolder = '';
		destinationAction = action;
		destinationOpen = true;
	}

	async function downloadTorrentFile(torrent: RdTorrent, file: RdFile) {
		if (file.id == null || downloadingFileId) return;
		const key = `${torrent.id}:${file.id}`;
		downloadingFileId = key;
		try {
			const response = await fetch(
				`/api/rd/torrents/${encodeURIComponent(torrent.id)}/files/${file.id}/download?${new URLSearchParams({ download_folder: destinationFolder.trim() })}`,
				{ method: 'POST' }
			);
			const data = (await response.json().catch(() => null)) as { detail?: string } | null;
			if (!response.ok) {
				if (response.status === 401) authenticated = false;
				throw new Error(data?.detail ?? 'Could not add file to downloads.');
			}
			toast.success('File added to downloads.');
		} catch (err) {
			toast.error(err instanceof Error ? err.message : 'Could not add file to downloads.');
		} finally {
			downloadingFileId = null;
		}
	}

	async function fetchTorrents() {
		if (!authenticated) return;
		if (!torrents.length) loading = true;
		else refreshing = true;
		error = '';
		try {
			const params = new URLSearchParams({ limit: String(PAGE_SIZE), page: String(page) });
			if (activeOnly) params.set('filter', 'active');
			const response = await fetch(`/api/rd/torrents?${params}`);
			const data = await response.json().catch(() => null);
			if (!response.ok) {
				if (response.status === 401) authenticated = false;
				throw new Error((data as { detail?: string } | null)?.detail ?? 'Could not load torrents.');
			}
			const payload = data as
				| {
						torrents?: unknown;
						has_more?: unknown;
						has_next?: unknown;
						total?: unknown;
						page_count?: unknown;
				  }
				| RdTorrent[]
				| null;
			if (Array.isArray(payload)) {
				torrents = payload;
				hasMore = payload.length >= PAGE_SIZE;
				totalCount = null;
				pageCount = null;
			} else {
				const list = payload?.torrents;
				torrents = Array.isArray(list) ? list : [];
				hasMore = payload?.has_next === true || payload?.has_more === true;
				totalCount = typeof payload?.total === 'number' ? payload.total : null;
				pageCount = typeof payload?.page_count === 'number' ? payload.page_count : null;
			}
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not load torrents.';
		} finally {
			loading = false;
			refreshing = false;
		}
	}

	function toggleActiveOnly() {
		activeOnly = !activeOnly;
		page = 1;
		void fetchTorrents();
	}

	function handleLogout() {
		authenticated = false;
		torrents = [];
		hasMore = false;
		totalCount = null;
		pageCount = null;
	}

	function goToPage(next: number) {
		if (next < 1 || next === page || loading || refreshing) return;
		page = next;
		window.scrollTo({ top: 0, behavior: 'smooth' });
		void fetchTorrents();
	}

	async function importTorrent(torrent: RdTorrent) {
		if (importingId) return;
		importingId = torrent.id;
		try {
			const response = await fetch(
				`/api/rd/torrents/${encodeURIComponent(torrent.id)}/import?${new URLSearchParams({ download_folder: destinationFolder.trim() })}`,
				{ method: 'POST' }
			);
			const data = await response.json().catch(() => null);
			if (!response.ok) {
				if (response.status === 401) authenticated = false;
				throw new Error(
					(data as { detail?: string } | null)?.detail ?? 'Could not add torrent to downloads.'
				);
			}
			const added = (data as { added?: unknown } | null)?.added;
			importedIds = [...importedIds, torrent.id];
			toast.success(
				typeof added === 'number' && added !== 1
					? `Added ${added} selected files to downloads.`
					: 'Selected files added to downloads.'
			);
		} catch (err) {
			toast.error(err instanceof Error ? err.message : 'Could not add torrent to downloads.');
		} finally {
			importingId = null;
		}
	}

	function requestDeleteRd(torrent: RdTorrent) {
		pendingDeleteRd = torrent;
		deleteRdDialogOpen = true;
	}

	async function confirmDeleteRd() {
		if (!pendingDeleteRd || deletingRd) return;
		deletingRd = true;
		try {
			const response = await fetch(`/api/rd/torrents/${pendingDeleteRd.id}`, { method: 'DELETE' });
			const data = await response.json().catch(() => null);
			if (!response.ok) {
				if (response.status === 401) authenticated = false;
				throw new Error(
					(data as { detail?: string } | null)?.detail ?? 'Could not delete torrent.'
				);
			}
			toast.success('Torrent deleted from Real-Debrid.');
			deleteRdDialogOpen = false;
			pendingDeleteRd = null;
			if (torrents.length <= 1 && page > 1) {
				goToPage(page - 1);
			} else {
				void fetchTorrents();
			}
		} catch (err) {
			toast.error(err instanceof Error ? err.message : 'Could not delete torrent.');
		} finally {
			deletingRd = false;
		}
	}

	onMount(() => {
		fetch('/api/auth/session')
			.then(async (response) => {
				const data = await response.json().catch(() => ({}));
				authenticated = data.authenticated === true;
				authChecked = true;
				if (authenticated) void fetchTorrents();
				else loading = false;
			})
			.catch(() => {
				authChecked = true;
				loading = false;
				error = 'Unable to contact the server.';
			});
	});
</script>

<svelte:head>
	<title>Torrents — RMT-Debrid</title>
	<meta name="description" content="Torrents currently on Real-Debrid." />
</svelte:head>

{#if !authChecked}
	<main class="grid min-h-dvh place-items-center bg-background px-4 text-foreground">
		<CircleNotch class="size-5 animate-spin text-muted-foreground" aria-label="Loading" />
	</main>
{:else if !authenticated}
	<main class="grid min-h-dvh place-items-center bg-background px-4 text-foreground">
		<Card class="w-full max-w-sm">
			<CardHeader>
				<CardTitle>Torrents</CardTitle>
				<p class="text-sm text-muted-foreground">Sign in to view your Real-Debrid torrents.</p>
			</CardHeader>
			<CardContent>
				<Button href="/" class="w-full">Go to sign in</Button>
			</CardContent>
		</Card>
	</main>
{:else}
	<Tooltip.Provider>
		<main class="min-h-dvh bg-background text-foreground">
			<SiteHeader onLogout={handleLogout} />

			<div class="page-shell">
				<div class="page-heading">
					<div>
						<h1 class="text-[22px] leading-7 font-semibold tracking-tight text-foreground">
							Torrents
						</h1>
						<p class="mt-1 font-mono text-xs tabular-nums text-muted-foreground">
							Everything stored in your Real-Debrid account.
						</p>
					</div>
				</div>
				<section aria-labelledby="torrents-heading" aria-busy={loading || refreshing}>
					<div class="ledger">
						<div class="border-b border-border px-4 pt-3 pb-4 sm:px-5 sm:py-4">
							<div class="section-heading flex-wrap" style="min-height: 0;">
								<div class="flex items-center gap-2">
									<h2
										id="torrents-heading"
										class="text-sm font-semibold tracking-tight text-foreground"
									>
										Real-Debrid torrents
									</h2>
									<Button
										variant="ghost"
										size="icon-xs"
										class="size-5 shrink-0"
										aria-label="Refresh torrents"
										onclick={() => void fetchTorrents()}
										disabled={loading || refreshing}
									>
										<ArrowClockwise class={`size-3 ${refreshing ? 'animate-spin' : ''}`} />
									</Button>
								</div>
							</div>
							<div class="mt-4 flex min-w-0 items-center gap-3">
								<div class="relative min-w-0 flex-1">
									<MagnifyingGlass
										class="pointer-events-none absolute top-1/2 left-3 size-3.5 -translate-y-1/2 text-muted-foreground"
									/>
									<Input
										bind:value={query}
										placeholder="Filter this page…"
										aria-label="Filter torrents on this page"
										class="h-8 border-transparent bg-muted/60 pr-8 pl-9 text-[13px] placeholder:text-[13px]"
									/>
									{#if query}
										<button
											type="button"
											onclick={() => (query = '')}
											aria-label="Clear filter"
											class="absolute top-1/2 right-2 grid size-6 -translate-y-1/2 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
										>
											<X class="size-3.5" />
										</button>
									{/if}
								</div>
								<div class="flex shrink-0 items-center gap-2">
									<Switch
										id="active-only"
										checked={activeOnly}
										onCheckedChange={() => toggleActiveOnly()}
										aria-label="Show active only"
									/>
									<Label
										for="active-only"
										class="text-xs font-medium whitespace-nowrap text-muted-foreground"
										>Active only</Label
									>
								</div>
							</div>
						</div>

						<div class="px-2 py-2 sm:px-3">
							{#if loading}
								<div class="grid gap-1 py-2" aria-label="Loading torrents">
									{#each [0, 1, 2] as i (i)}
										<div class="py-2">
											<Skeleton class="h-3.5 w-2/3" />
											<Skeleton class="mt-2 h-[5px] w-full" />
										</div>
									{/each}
								</div>
							{:else if error}
								<div class="py-4">
									<Alert.Root variant="destructive" class="flex items-center justify-between gap-3">
										<Alert.Description class="min-w-0 flex-1">{error}</Alert.Description>
										<Button
											variant="outline"
											size="xs"
											class="h-7 shrink-0"
											onclick={() => void fetchTorrents()}
											disabled={refreshing}>Retry</Button
										>
									</Alert.Root>
								</div>
							{:else if torrents.length === 0 && !activeOnly && !query.trim()}
								<EmptyState
									icon={Tray}
									title={activeOnly
										? 'No active torrents on Real-Debrid'
										: 'No torrents on Real-Debrid'}
								/>
							{:else if filteredTorrents.length === 0}
								<EmptyState
									icon={MagnifyingGlass}
									title={activeOnly ? 'No active torrents' : 'No torrents match this search'}
									hint={activeOnly
										? 'There are no in-progress torrents on the current page.'
										: 'Try a different search term or clear the filter.'}
									actionLabel={activeOnly ? 'Show all torrents' : 'Clear search'}
									onAction={() => {
										if (activeOnly) {
											activeOnly = false;
											page = 1;
											void fetchTorrents();
										} else {
											query = '';
										}
									}}
								/>
							{:else}
								<ul>
									{#each filteredTorrents as torrent (torrent.id)}
										<TorrentRow
											{torrent}
											expanded={expandedTorrentId === torrent.id}
											files={torrentFiles[torrent.id] ?? []}
											filesLoading={filesLoading === torrent.id}
											filesError={filesError[torrent.id] ?? ''}
											imported={importedIds.includes(torrent.id)}
											importing={importingId === torrent.id}
											{downloadingFileId}
											{streamingLinks}
											onToggleFiles={() => void toggleTorrentFiles(torrent)}
											onRetryFiles={() => retryTorrentFiles(torrent)}
											onImportTorrent={() =>
												chooseDestination(() => void importTorrent(torrent))}
											onDeleteTorrent={() => requestDeleteRd(torrent)}
											onPlayFile={(file) => void openStreamingPage(torrent, file)}
											onShowMediaInfo={(file) => void openStreamingDialog(torrent, file)}
											onDownloadFile={(file) =>
												chooseDestination(() => void downloadTorrentFile(torrent, file))}
										/>
									{/each}
								</ul>
							{/if}
						</div>
						{#if !loading && !error && (filteredTorrents.length > 0 || page > 1)}
							<div class="flex items-center justify-between gap-3 border-t border-border px-5 py-4">
								<p class="min-w-0 truncate font-mono text-xs text-muted-foreground">
									{torrentCountLabel} · Page {page}{#if pageCount != null}
										of {pageCount}{/if}
								</p>
								<div
									class="flex shrink-0 items-center gap-1.5"
									role="navigation"
									aria-label="Torrent pages"
								>
									<Button
										variant="outline"
										size="icon-xs"
										disabled={page <= 1 || refreshing}
										onclick={() => goToPage(1)}
										aria-label="Go to first page"
									>
										<CaretDoubleLeft class="size-3.5" />
									</Button>
									<Button
										variant="outline"
										size="xs"
										disabled={page <= 1 || refreshing}
										onclick={() => goToPage(page - 1)}
										aria-label="Go to previous page"
									>
										<CaretLeft class="size-3.5" /> Previous
									</Button>
									<Button
										variant="outline"
										size="xs"
										disabled={!hasMore || refreshing}
										onclick={() => goToPage(page + 1)}
										aria-label="Go to next page"
									>
										Next <CaretRight class="size-3.5" />
									</Button>
								</div>
							</div>
						{/if}
					</div>
				</section>
			</div>
		</main>
	</Tooltip.Provider>

	<TorrentDialogs
		bind:streamDialogOpen
		{streamDialogLoading}
		{activeStreamKey}
		{streamingLinks}
		{streamingData}
		bind:deleteRdDialogOpen
		{deletingRd}
		onConfirmDeleteRd={() => void confirmDeleteRd()}
		bind:destinationOpen
		bind:destinationFolder
		onConfirmDestination={() => destinationAction?.()}
	/>
{/if}
