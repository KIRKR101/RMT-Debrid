<script lang="ts">
	import { onMount } from 'svelte';
	import { isHistoryStatus } from '$lib/status';
	import {
		ArrowClockwise,
		CaretDoubleLeft,
		CaretLeft,
		CaretRight,
		CircleNotch,
		ClockCounterClockwise,
		Trash
	} from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import { Input } from '$lib/components/ui/input';
	import SiteHeader from '$lib/components/site-header.svelte';
	import StatusBadge from '$lib/components/status-badge.svelte';
	import { formatAdaptiveMb, formatBytes } from '$lib/format';
	import { toast } from 'svelte-sonner';
	import type { Download } from '$lib/components/download-manager/types';

	const PAGE_SIZE = 50;

	let history = $state<Download[]>([]);
	let total = $state(0);
	let page = $state(1);
	let hasMore = $state(false);
	let loading = $state(true);
	let refreshing = $state(false);
	let authenticated = $state(false);
	let authChecked = $state(false);
	let error = $state('');
	let deleting = $state(false);
	let fromDate = $state('');
	let toDate = $state('');
	let deletingId = $state<string | null>(null);
	let retryingId = $state<string | null>(null);
	let historySocket: WebSocket | null = null;
	let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
	let pageActive = false;

	const invalidDateRange = $derived(Boolean(fromDate && toDate && fromDate > toDate));
	const pageCount = $derived(Math.max(1, Math.ceil(total / PAGE_SIZE)));

	async function request(path: string, init: RequestInit = {}) {
		const response = await fetch(path, init);
		const data = await response.json().catch(() => ({}));
		if (!response.ok) {
			if (response.status === 401) authenticated = false;
			throw new Error(data.detail || 'Request failed');
		}
		return data;
	}

	async function loadHistory(targetPage = page) {
		if (!history.length) loading = true;
		else refreshing = true;
		error = '';
		try {
			const offset = (targetPage - 1) * PAGE_SIZE;
			const params = new URLSearchParams({
				limit: String(PAGE_SIZE),
				offset: String(offset)
			});
			const data = await request(`/api/downloads/history?${params}`);
			history = Array.isArray(data.downloads) ? (data.downloads as Download[]) : [];
			total = typeof data.total === 'number' ? data.total : history.length;
			hasMore = data.has_more === true;
			page = targetPage;
		} catch (cause) {
			error = cause instanceof Error ? cause.message : 'Could not load download history.';
		} finally {
			loading = false;
			refreshing = false;
		}
	}

	function goToPage(next: number) {
		if (next < 1 || next === page || loading || refreshing) return;
		window.scrollTo({ top: 0, behavior: 'smooth' });
		void loadHistory(next);
	}

	function dateLabel(timestamp?: number) {
		return timestamp ? new Date(timestamp * 1000).toLocaleString() : 'Date unavailable';
	}

	function sizeLabel(download: Download) {
		const size = download.total_size_mb || download.size_mb;
		return size > 0 ? formatAdaptiveMb(size) : '';
	}

	async function removeOne(download: Download) {
		deletingId = download.id;
		try {
			await request(`/api/downloads/history/${encodeURIComponent(download.id)}`, {
				method: 'DELETE'
			});
			const nextPage = history.length <= 1 && page > 1 ? page - 1 : page;
			await loadHistory(nextPage);
			toast.success('Removed from history.');
		} catch (cause) {
			toast.error(cause instanceof Error ? cause.message : 'Could not remove this item.');
		} finally {
			deletingId = null;
		}
	}

	async function removeArtifacts(download: Download) {
		if (!confirm(`Remove ${download.name} and clean up its remote files?`)) return;
		const deleteLocal = confirm('Also delete downloaded local files?');
		deletingId = download.id;
		try {
			const data = await request(
				`/api/download/${encodeURIComponent(download.id)}?delete_local=${deleteLocal}`,
				{ method: 'DELETE' }
			);
			const nextPage = history.length <= 1 && page > 1 ? page - 1 : page;
			await loadHistory(nextPage);
			if (data.warnings?.length) toast.error(data.warnings.join(' '));
			else toast.success('Download removed.');
		} catch (cause) {
			toast.error(cause instanceof Error ? cause.message : 'Could not remove this download.');
		} finally {
			deletingId = null;
		}
	}

	async function retryDownload(download: Download) {
		retryingId = download.id;
		try {
			await request(`/api/download/${encodeURIComponent(download.id)}/resume`, { method: 'POST' });
			await loadHistory(page);
			toast.success('Download moved back to the queue.');
		} catch (cause) {
			toast.error(cause instanceof Error ? cause.message : 'Could not retry this download.');
		} finally {
			retryingId = null;
		}
	}

	function localStart(value: string) {
		if (!value) return undefined;
		return new Date(`${value}T00:00:00`).getTime() / 1000;
	}

	function localEndExclusive(value: string) {
		if (!value) return undefined;
		const end = new Date(`${value}T00:00:00`);
		end.setDate(end.getDate() + 1);
		return end.getTime() / 1000;
	}

	async function clearHistory(rangeOnly: boolean) {
		if (rangeOnly && !fromDate && !toDate) {
			toast.error('Choose a start or end date first.');
			return;
		}
		if (rangeOnly && invalidDateRange) {
			toast.error('The start date must be on or before the end date.');
			return;
		}
		const description = rangeOnly
			? `Remove history ${fromDate || 'from the beginning'} through ${toDate || 'now'}?`
			: 'Remove all download history?';
		if (!window.confirm(`${description} Downloaded files will be kept.`)) return;
		deleting = true;
		try {
			const params = new URLSearchParams();
			const start = localStart(fromDate);
			const end = localEndExclusive(toDate);
			if (rangeOnly && start !== undefined) params.set('from_time', String(start));
			if (rangeOnly && end !== undefined) params.set('to_time', String(end));
			const suffix = params.size ? `?${params}` : '';
			const data = await request(`/api/downloads/history${suffix}`, { method: 'DELETE' });
			const removed = Number(data.removed) || 0;
			await loadHistory(1);
			toast.success(
				rangeOnly
					? `Removed ${removed} ${removed === 1 ? 'download' : 'downloads'} from that period.`
					: `Removed ${removed} ${removed === 1 ? 'download' : 'downloads'} from history.`
			);
		} catch (cause) {
			toast.error(cause instanceof Error ? cause.message : 'Could not clear history.');
		} finally {
			deleting = false;
		}
	}

	function handleLogout() {
		window.location.href = '/';
	}

	function connectHistorySocket() {
		if (!pageActive || !authenticated) return;
		const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
		historySocket = new WebSocket(`${protocol}//${location.host}/ws`);
		historySocket.onmessage = (event) => {
			try {
				const data = JSON.parse(event.data);
				if (data.type === 'full_state') {
					void loadHistory(page);
				} else if (data.type === 'update' && data.download) {
					const updated = data.download as Download;
					const inPage = history.some((item) => item.id === updated.id);
					if (isHistoryStatus(updated.status) || inPage) {
						void loadHistory(page);
					}
				}
			} catch {
				// Ignore malformed socket messages; the next state update can recover.
			}
		};
		historySocket.onclose = () => {
			historySocket = null;
			if (pageActive && authenticated) {
				reconnectTimer = setTimeout(connectHistorySocket, 2000);
			}
		};
	}

	onMount(() => {
		pageActive = true;
		request('/api/auth/session')
			.then((data) => {
				authenticated = data.authenticated === true;
				authChecked = true;
				if (authenticated) {
					void loadHistory(1);
					connectHistorySocket();
				} else {
					loading = false;
				}
			})
			.catch(() => {
				authChecked = true;
				loading = false;
				error = 'Unable to contact the server.';
			});
		return () => {
			pageActive = false;
			if (reconnectTimer) clearTimeout(reconnectTimer);
			historySocket?.close();
			historySocket = null;
		};
	});
</script>

<svelte:head>
	<title>History — RMT-Debrid</title>
	<meta name="description" content="Previous downloads and download history controls." />
</svelte:head>

{#if !authChecked || (authenticated && loading && history.length === 0)}
	<main class="grid min-h-dvh place-items-center bg-background text-foreground">
		<CircleNotch class="size-5 animate-spin text-muted-foreground" aria-label="Loading" />
	</main>
{:else if !authenticated}
	<main class="grid min-h-dvh place-items-center bg-background px-4 text-foreground">
		<div class="w-full max-w-sm rounded-lg border border-border bg-card p-5 text-center">
			<p class="font-semibold">Sign in to view download history</p>
			<Button href="/" class="mt-4 w-full">Go to sign in</Button>
		</div>
	</main>
{:else}
	<main class="min-h-dvh bg-background text-foreground">
		<SiteHeader onLogout={handleLogout} />
		<div class="page-shell">
			<div class="page-heading">
				<div>
					<h1 class="text-[22px] leading-7 font-semibold tracking-tight">History</h1>
					<p class="mt-1 font-mono text-xs tabular-nums text-muted-foreground">
						{total} previous {total === 1 ? 'download' : 'downloads'}
					</p>
				</div>
			</div>

			<section class="ledger" aria-labelledby="history-heading" aria-busy={loading || deleting}>
				<div class="border-b border-border px-4 py-4 sm:px-5">
					<div class="flex flex-col gap-4">
						<div class="flex flex-wrap items-center justify-between gap-3">
							<div>
								<h2 id="history-heading" class="text-sm font-semibold">Download history</h2>
								<p class="mt-1 text-xs text-muted-foreground">
									Clearing history keeps downloaded files.
								</p>
							</div>
							<Button
								variant="destructive"
								size="sm"
								disabled={deleting || total === 0}
								onclick={() => clearHistory(false)}
							>
								<Trash class="size-3.5" /> Clear all history
							</Button>
						</div>
						<div class="flex flex-wrap items-end gap-2 rounded-md border border-border bg-muted/20 p-3">
							<div class="grid gap-1.5">
								<label for="history-from" class="text-xs font-medium text-muted-foreground"
									>From</label
								>
								<Input
									id="history-from"
									type="date"
									bind:value={fromDate}
									aria-invalid={invalidDateRange}
									class="h-9 w-40 max-w-full"
								/>
							</div>
							<div class="grid gap-1.5">
								<label for="history-to" class="text-xs font-medium text-muted-foreground"
									>Through</label
								>
								<Input
									id="history-to"
									type="date"
									bind:value={toDate}
									aria-invalid={invalidDateRange}
									class="h-9 w-40 max-w-full"
								/>
							</div>
							<Button
								variant="outline"
								size="sm"
								class="h-9"
								disabled={deleting || invalidDateRange || (!fromDate && !toDate)}
								onclick={() => clearHistory(true)}
							>
								Clear period
							</Button>
						</div>
						{#if invalidDateRange}<p class="text-xs text-destructive" role="alert">
								The start date must be on or before the end date.
							</p>{/if}
					</div>
				</div>

				{#if error}
					<div class="px-4 py-8 text-center text-sm text-destructive">{error}</div>
				{:else if loading}
					<div class="px-4 py-8 text-center text-sm text-muted-foreground">Loading history…</div>
				{:else if history.length === 0}
					<div class="flex flex-col items-center px-6 py-12 text-center">
						<ClockCounterClockwise class="size-6 text-muted-foreground" />
						<p class="mt-3 text-sm font-semibold">No download history yet</p>
						<p class="mt-1 text-xs text-muted-foreground">
							Completed and cancelled downloads will appear here.
						</p>
					</div>
				{:else}
					<ul>
						{#each history as download (download.id)}
							<li
								class="ledger-row grid grid-cols-[minmax(0,1fr)] gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:gap-x-4 sm:px-5"
							>
								<div class="min-w-0">
									<p class="truncate text-sm font-medium" title={download.name || 'Unnamed download'}>
										{download.name || 'Unnamed download'}
									</p>
									<p
										class="mt-1.5 flex flex-wrap gap-x-2 gap-y-1 font-mono text-xs text-muted-foreground tabular-nums"
									>
										<span>{dateLabel(download.added_time)}</span>
										{#if sizeLabel(download)}<span>· {sizeLabel(download)}</span>{/if}
									</p>
									{#if download.error_message}<p class="mt-1.5 break-all text-xs text-destructive">
											{download.error_message}
										</p>{/if}
									{#if download.original_link}<p
											class="mt-1.5 truncate font-mono text-[11px] text-muted-foreground/70"
											title={download.original_link}
										>
											Source: {download.original_link}
										</p>{/if}
									{#if download.output_path}<p
											class="mt-1.5 truncate font-mono text-[11px] text-muted-foreground/70"
											title={download.output_path}
										>
											Save path: {download.output_path}
										</p>{/if}
								</div>
								<div class="flex flex-wrap items-center gap-2 self-start">
									<StatusBadge status={download.status} />
									{#if ['failed', 'rd_error', 'cancelled'].includes(download.status)}
										<Button
											variant="ghost"
											size="icon"
											class="size-8"
											aria-label={`Retry ${download.name}`}
											disabled={retryingId === download.id || deleting}
											onclick={() => retryDownload(download)}
										>
											{#if retryingId === download.id}<CircleNotch
													class="size-4 animate-spin"
												/>{:else}<ArrowClockwise class="size-4" />{/if}
										</Button>
									{/if}
									<Button
										variant="outline"
										size="sm"
										disabled={deletingId === download.id || deleting}
										onclick={() => removeArtifacts(download)}>Remove files</Button
									>
									<Button
										variant="ghost"
										size="icon"
										aria-label={`Remove ${download.name} from history`}
										disabled={deletingId === download.id || deleting}
										onclick={() => removeOne(download)}
									>
										{#if deletingId === download.id}<CircleNotch
												class="size-4 animate-spin"
											/>{:else}<Trash class="size-4" />{/if}
									</Button>
								</div>
								{#if download.files?.length}
									<details class="group/files min-w-0 text-xs text-muted-foreground sm:col-span-2">
										<summary
											class="flex w-fit cursor-pointer list-none items-center gap-1 rounded-md py-1 pr-2 transition hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 [&::-webkit-details-marker]:hidden"
											><CaretRight
												class="size-3.5 transition-transform group-open/files:rotate-90"
											/> Files ({download.files.length})</summary
										>
										<ul
											aria-label="Download files"
											class="mt-2 grid gap-0.5 rounded-lg border border-border px-3 py-2"
										>
											{#each download.files as file}
												<li class="flex items-center gap-2 py-1 text-[11px]">
													<span class="min-w-0 flex-1 truncate font-mono" title={file.name || 'Unnamed file'}
														>{file.name || 'Unnamed file'}</span
													>
													<span class="shrink-0 font-mono tabular-nums"
														>{file.size != null && file.size > 0 ? formatBytes(file.size) : '—'}</span
													>
												</li>
											{/each}
										</ul>
									</details>
								{/if}
							</li>
						{/each}
					</ul>
					{#if total > PAGE_SIZE || page > 1}
						<div class="flex items-center justify-between gap-3 border-t border-border px-5 py-4">
							<p class="min-w-0 truncate font-mono text-xs text-muted-foreground tabular-nums">
								Page {page} of {pageCount} · {total} total
							</p>
							<div
								class="flex shrink-0 items-center gap-1.5"
								role="navigation"
								aria-label="History pages"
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
				{/if}
			</section>
		</div>
	</main>
{/if}
