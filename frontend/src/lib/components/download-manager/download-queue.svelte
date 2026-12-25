<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import {
		Tray,
		Link,
		CircleNotch,
		FolderOpen,
		Pause,
		Play,
		ArrowCounterClockwise,
		MagnifyingGlass,
		Trash,
		Check,
		X,
		CaretRight
	} from 'phosphor-svelte';
	import * as Alert from '$lib/components/ui/alert';
	import { Button } from '$lib/components/ui/button';
	import { Input } from '$lib/components/ui/input';
	import { Progress } from '$lib/components/ui/progress';
	import * as Tooltip from '$lib/components/ui/tooltip';
	import { Skeleton } from '$lib/components/ui/skeleton';
	import * as Tabs from '$lib/components/ui/tabs';
	import StatusBadge from '$lib/components/status-badge.svelte';
	import EmptyState from '$lib/components/empty-state.svelte';
	import { statusKind } from '$lib/status';
	import { truncateMiddle, pathLabel } from '$lib/format';
	import { formatSize, formatSizePair } from './size-format';
	import type { Download, FileEntry } from './types';
	let {
		clearCompletedDialogOpen = $bindable(),
		orderedDownloads,
		activeDownloads,
		completedDownloads,
		failedDownloads,
		initialLoading,
		clearingCompleted,
		bulkBusy,
		copiedLinkId,
		copiedPathId,
		actionInFlight,
		isActive,
		bulkAction,
		copyOriginalLink,
		copySavePath,
		downloadAction,
		requestDelete,
		openSelection,
		requestCancel,
		fileName
	}: {
		clearCompletedDialogOpen: boolean;
		orderedDownloads: Download[];
		activeDownloads: number;
		completedDownloads: number;
		failedDownloads: number;
		initialLoading: boolean;
		clearingCompleted: boolean;
		bulkBusy: boolean;
		copiedLinkId: string | null;
		copiedPathId: string | null;
		actionInFlight: string | null;
		isActive: (status: string) => boolean;
		bulkAction: (action: 'pause' | 'resume' | 'cancel' | 'retry') => void;
		copyOriginalLink: (download: Download) => void;
		copySavePath: (download: Download) => void;
		downloadAction: (id: string, action: 'pause' | 'resume' | 'cancel') => void;
		requestDelete: (id: string) => void;
		openSelection: (download: Download) => void;
		requestCancel: (id: string) => void;
		fileName: (file: FileEntry) => string;
	} = $props();
	let expandedDownloads = $state<Record<string, boolean>>({});
	let estimates = $state<Record<string, { status: string; label: string }>>({});

	function estimate(download: Download): string {
		let remaining: number;
		let speed: number;
		if (download.status === 'rd_downloading' || download.status === 'processing_torrent') {
			remaining =
				download.rd_total_size_bytes * (1 - Math.min(Math.max(download.progress, 0), 100) / 100);
			speed = download.rd_speed_bps;
		} else if (download.status === 'downloading') {
			speed = download.speed_mbps * 1024 * 1024;
			if (download.total_files > 1) {
				const files = download.files ?? [];
				if (!files.length || files.some((file) => !(file.size && file.size > 0))) return '—';
				remaining = files.reduce((sum, file) => {
					const progress = file.status === 'completed' ? 100 : (file.progress ?? 0);
					return sum + (file.size ?? 0) * (1 - Math.min(Math.max(progress, 0), 100) / 100);
				}, 0);
			} else {
				remaining =
					(download.total_size_mb || download.size_mb || download.current_file_size_mb) *
					1024 *
					1024 *
					(1 - Math.min(Math.max(download.progress, 0), 100) / 100);
			}
		} else return '—';
		if (!Number.isFinite(remaining) || !Number.isFinite(speed) || remaining <= 0 || speed <= 0)
			return '—';
		const seconds = Math.ceil(remaining / speed);
		if (seconds >= 86400 * 1000) return '>999d';
		if (seconds >= 86400) return `${Math.ceil(seconds / 86400)}d`;
		if (seconds >= 3600) return `${Math.ceil(seconds / 3600)}h`;
		if (seconds >= 60) return `${Math.ceil(seconds / 60)}m`;
		return `${seconds}s`;
	}

	// Seed new rows immediately, then sample all current transfers every ten seconds.
	$effect(() => {
		const downloads = orderedDownloads;
		const previous = untrack(() => estimates);
		estimates = Object.fromEntries(
			downloads.map((download) => [
				download.id,
				previous[download.id]?.status === download.status
					? previous[download.id]
					: { status: download.status, label: estimate(download) }
			])
		);
	});
	onMount(() => {
		const timer = setInterval(() => {
			estimates = Object.fromEntries(
				orderedDownloads.map((download) => [
					download.id,
					{ status: download.status, label: estimate(download) }
				])
			);
		}, 10_000);
		return () => clearInterval(timer);
	});

	let activeFilter = $state<'all' | 'active' | 'completed' | 'failed'>('all');
	let query = $state('');

	const filteredDownloads = $derived(
		orderedDownloads
			.filter((d) => {
				if (activeFilter === 'active') return isActive(d.status);
				if (activeFilter === 'completed') return d.status === 'completed';
				if (activeFilter === 'failed') return d.status === 'failed' || d.status === 'rd_error';
				return true;
			})
			.filter((d) => {
				const q = query.trim().toLowerCase();
				if (!q) return true;
				return d.name.toLowerCase().includes(q) || d.status.toLowerCase().includes(q);
			})
	);

	function formatSpeed(d: Download) {
		const bytesPerSecond = (d.speed_mbps || 0) * 1024 * 1024 + (d.rd_speed_bps || 0);
		if (bytesPerSecond <= 0) return '';
		return `${formatSize(bytesPerSecond)}/s`;
	}

	function displayProgress(progress: number, completed: boolean) {
		return completed ? 100 : Math.min(Math.round(Math.max(progress, 0)), 99);
	}

	function barClass(status: string) {
		const kind = statusKind(status);
		if (kind === 'destructive') return '[&_[data-slot=progress-indicator]]:bg-destructive';
		return '[&_[data-slot=progress-indicator]]:bg-foreground';
	}

	function railClass(status: string) {
		const kind = statusKind(status);
		if (kind === 'success') return 'ledger-rail is-done';
		if (kind === 'destructive') return 'ledger-rail is-failed';
		if (status === 'paused') return 'ledger-rail is-paused';
		return 'ledger-rail';
	}

	function isMultipart(download: Download) {
		return download.total_files > 1;
	}

	function totalSize(download: Download) {
		return (
			(download.total_size_mb || download.size_mb || download.current_file_size_mb) * 1024 * 1024 ||
			download.rd_total_size_bytes
		);
	}

	function sizeLabel(download: Download) {
		const total = totalSize(download);
		if (!(total > 0)) return formatSizePair(null, null);

		let downloaded: number;
		if (download.status === 'completed' || download.status === 'added_to_rd') {
			downloaded = total;
		} else if (
			isMultipart(download) &&
			download.status !== 'rd_downloading' &&
			download.status !== 'processing_torrent'
		) {
			const files = download.files ?? [];
			if (!files.length || files.some((file) => !(file.size && file.size > 0))) {
				return formatSizePair(null, total);
			}
			downloaded = files.reduce((sum, file) => {
				const progress = file.status === 'completed' ? 100 : (file.progress ?? 0);
				return sum + ((file.size ?? 0) * Math.min(Math.max(progress, 0), 100)) / 100;
			}, 0);
		} else {
			downloaded = (total * Math.min(Math.max(download.progress || 0, 0), 100)) / 100;
		}
		return formatSizePair(downloaded, total);
	}

	function fileCountLabel(download: Download) {
		if (!isMultipart(download)) return '';
		return download.status === 'completed'
			? `${download.total_files} files`
			: `${download.completed_files}/${download.total_files} files`;
	}

	function fileSizeLabel(download: Download, file: FileEntry) {
		const total = file.size != null && file.size > 0 ? file.size : null;
		const completed = download.status === 'completed' || file.status === 'completed';
		const rdTransfer =
			download.status === 'rd_downloading' || download.status === 'processing_torrent';
		const progress = completed ? 100 : rdTransfer ? null : file.progress;
		const downloaded =
			total != null && progress != null && Number.isFinite(progress)
				? (total * Math.min(Math.max(progress, 0), 100)) / 100
				: null;
		return formatSizePair(downloaded, total);
	}

	function toggleExpanded(id: string) {
		expandedDownloads[id] = !expandedDownloads[id];
	}

	function errorLabel(download: Download) {
		if (!download.error_message) return '';
		const clean = download.error_message
			.replace(/^RD Error:\s*/i, '')
			.replace(/\s*\(Code:\s*\d+\)/gi, '')
			.replace(/\s*\(RD error code\s*\d+\)/gi, '')
			.replaceAll('_', ' ')
			.trim();
		const message = clean ? clean.charAt(0).toUpperCase() + clean.slice(1) : 'Real-Debrid error';
		return `${message}${download.error_code != null ? ` (RD error code ${download.error_code})` : ''}`;
	}
</script>

<!-- queue -->
<section aria-labelledby="downloads-heading" aria-busy={initialLoading}>
	<div class="ledger">
		<div class="border-b border-border px-4 py-4 sm:px-5">
			<div class="section-heading flex-wrap">
				<h2 id="downloads-heading" class="text-sm font-semibold tracking-tight text-foreground">
					Queue <span class="font-mono text-xs font-normal text-muted-foreground"
						>({orderedDownloads.length})</span
					>
				</h2>
				<div class="ml-auto flex flex-wrap items-center justify-end gap-1">
					{#if completedDownloads > 0}
						<Button
							variant="ghost"
							size="xs"
							class="h-7 gap-1.5 px-2 text-xs text-muted-foreground hover:text-destructive"
							disabled={clearingCompleted}
							onclick={() => (clearCompletedDialogOpen = true)}
						>
							{#if clearingCompleted}<CircleNotch class="size-3 animate-spin" />{:else}<Trash
									class="size-3"
								/>{/if}
							<span>Clear done</span>
						</Button>
					{/if}
					{#if activeDownloads > 0}
						<Button
							variant="ghost"
							size="xs"
							class="h-7 gap-1.5 px-2 text-xs text-muted-foreground"
							disabled={bulkBusy}
							onclick={() => bulkAction('pause')}
							title="Pause all active downloads"
						>
							<Pause class="size-3" /><span>Pause all</span>
						</Button>
						<Button
							variant="ghost"
							size="xs"
							class="h-7 gap-1.5 px-2 text-xs text-muted-foreground"
							disabled={bulkBusy}
							onclick={() => bulkAction('resume')}
							title="Resume all paused downloads"
						>
							<Play class="size-3" /><span>Resume all</span>
						</Button>
					{/if}
					{#if failedDownloads > 0}
						<Button
							variant="ghost"
							size="xs"
							class="h-7 gap-1.5 px-2 text-xs text-muted-foreground"
							disabled={bulkBusy}
							onclick={() => bulkAction('retry')}
							title="Retry all failed downloads"
						>
							<ArrowCounterClockwise class="size-3" /><span>Retry failed</span>
						</Button>
					{/if}
				</div>
			</div>
			<div class="mt-4 grid items-center gap-3 lg:grid-cols-5">
				<div class="relative min-w-0 lg:col-span-3">
					<MagnifyingGlass
						class="pointer-events-none absolute top-1/2 left-3 size-3.5 -translate-y-1/2 text-muted-foreground"
					/>
					<Input
						bind:value={query}
						placeholder="Search downloads…"
						aria-label="Search downloads"
						class="h-8 border-transparent bg-muted/60 pr-8 pl-9 text-[13px] placeholder:text-[13px]"
					/>
					{#if query}
						<button
							type="button"
							onclick={() => (query = '')}
							aria-label="Clear search"
							class="absolute top-1/2 right-2 grid size-6 -translate-y-1/2 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
						>
							<X class="size-3.5" />
						</button>
					{/if}
				</div>
				<Tabs.Root
					value={activeFilter}
					onValueChange={(v) => (activeFilter = v as typeof activeFilter)}
					class="w-full lg:col-span-2"
				>
					<Tabs.List class="grid h-7 w-full grid-cols-4 bg-transparent p-0">
						<Tabs.Trigger value="all" class="min-w-0 px-1 text-xs tabular-nums"
							>All <span class="font-mono text-[11px] opacity-70">{orderedDownloads.length}</span
							></Tabs.Trigger
						>
						<Tabs.Trigger value="active" class="min-w-0 px-1 text-xs tabular-nums"
							>Active <span class="font-mono text-[11px] opacity-70">{activeDownloads}</span
							></Tabs.Trigger
						>
						<Tabs.Trigger value="completed" class="min-w-0 px-1 text-xs tabular-nums"
							>Done <span class="font-mono text-[11px] opacity-70">{completedDownloads}</span
							></Tabs.Trigger
						>
						<Tabs.Trigger value="failed" class="min-w-0 px-1 text-xs tabular-nums"
							>Failed <span class="font-mono text-[11px] opacity-70">{failedDownloads}</span
							></Tabs.Trigger
						>
					</Tabs.List>
				</Tabs.Root>
			</div>
		</div>
		{#if initialLoading}
			<div class="grid gap-1 py-2" aria-label="Loading downloads">
				{#each [0, 1, 2] as i}
					<div class="py-2">
						<Skeleton class="h-3.5 w-2/3" />
						<Skeleton class="mt-2 h-[5px] w-full" />
					</div>
				{/each}
			</div>
		{:else if orderedDownloads.length === 0}
			<EmptyState
				icon={Tray}
				title="Queue is empty"
				hint="Paste a link above. It will show up here."
			/>
		{:else if filteredDownloads.length === 0}
			<EmptyState
				icon={MagnifyingGlass}
				title="No matches"
				hint="Try a different search or filter."
			/>
		{:else}
			<ul>
				{#each filteredDownloads as download (download.id)}
					<li class="ledger-row row-enter group">
						<div class="flex items-center gap-1.5">
							{#if isMultipart(download)}
								<button
									type="button"
									class="grid size-6 shrink-0 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
									aria-label={`${expandedDownloads[download.id] ? 'Collapse' : 'Expand'} file list`}
									aria-expanded={expandedDownloads[download.id] ?? false}
									onclick={() => toggleExpanded(download.id)}
								>
									<CaretRight
										class={`size-3.5 transition-transform duration-200 ${expandedDownloads[download.id] ? 'rotate-90' : ''}`}
									/>
								</button>
							{:else}
								<span class="size-6 shrink-0" aria-hidden="true"></span>
							{/if}
							<div class="flex min-w-0 flex-1 items-center gap-1">
								<p
									class="min-w-0 shrink line-clamp-2 text-sm leading-5 font-medium tracking-tight"
									title={download.name}
								>
									{download.name}
								</p>
								{#if download.original_link}
									<Tooltip.Root>
										<Tooltip.Trigger>
											{#snippet child({ props })}
												<Button
													{...props}
													variant="ghost"
													size="icon-sm"
													class="size-6 shrink-0 transition-opacity sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100"
													aria-label={download.type === 'magnet'
														? 'Copy magnet link'
														: 'Copy download link'}
													onclick={() => copyOriginalLink(download)}
												>
													{#if copiedLinkId === download.id}<Check class="size-3.5" />{:else}<Link
															class="size-3.5"
														/>{/if}
												</Button>
											{/snippet}
										</Tooltip.Trigger>
										<Tooltip.Content
											>{download.type === 'magnet'
												? 'Copy magnet link'
												: 'Copy download link'}</Tooltip.Content
										>
									</Tooltip.Root>
								{/if}
							</div>
							<StatusBadge status={download.status} class="shrink-0" />
							<div class="flex shrink-0 items-center gap-0.5">
								{#if !isActive(download.status)}
									{#if download.status === 'failed' || download.status === 'rd_error'}
										<Tooltip.Root>
											<Tooltip.Trigger>
												{#snippet child({ props })}
													<Button
														{...props}
														variant="ghost"
														size="icon-sm"
														class="size-6"
														aria-label="Retry download"
														onclick={() => downloadAction(download.id, 'resume')}
														><ArrowCounterClockwise class="size-3.5" /></Button
													>
												{/snippet}
											</Tooltip.Trigger>
											<Tooltip.Content>Retry</Tooltip.Content>
										</Tooltip.Root>
									{/if}
									{#if download.status === 'completed' && download.output_path}
										<Tooltip.Root>
											<Tooltip.Trigger>
												{#snippet child({ props })}
													<Button
														{...props}
														variant="ghost"
														size="icon-sm"
														class="size-6"
														aria-label="Copy save path"
														onclick={() => copySavePath(download)}
														>{#if copiedPathId === download.id}<Check
																class="size-3.5"
															/>{:else}<FolderOpen class="size-3.5" />{/if}</Button
													>
												{/snippet}
											</Tooltip.Trigger>
											<Tooltip.Content>Copy save path</Tooltip.Content>
										</Tooltip.Root>
									{/if}
									<Tooltip.Root>
										<Tooltip.Trigger>
											{#snippet child({ props })}
												<Button
													{...props}
													variant="ghost"
													size="icon-sm"
													class="size-6"
													aria-label="Remove download"
													onclick={() => requestDelete(download.id)}
													><Trash class="size-3.5" /></Button
												>
											{/snippet}
										</Tooltip.Trigger>
										<Tooltip.Content>Remove</Tooltip.Content>
									</Tooltip.Root>
								{:else}
									{#if download.status === 'selecting_files'}
										<Tooltip.Root>
											<Tooltip.Trigger>
												{#snippet child({ props })}
													<Button
														{...props}
														variant="ghost"
														size="icon-sm"
														class="size-8"
														aria-label="Choose files"
														onclick={() => void openSelection(download)}
														><FolderOpen class="size-3.5" /></Button
													>
												{/snippet}
											</Tooltip.Trigger>
											<Tooltip.Content>Choose files</Tooltip.Content>
										</Tooltip.Root>
									{/if}
									{#if download.status === 'downloading'}
										<Tooltip.Root>
											<Tooltip.Trigger>
												{#snippet child({ props })}
													<Button
														{...props}
														variant="ghost"
														size="icon-sm"
														class="size-6"
														disabled={actionInFlight?.startsWith(`${download.id}:`)}
														aria-label="Pause download"
														onclick={() => downloadAction(download.id, 'pause')}
														><Pause class="size-3.5" /></Button
													>
												{/snippet}
											</Tooltip.Trigger>
											<Tooltip.Content>Pause</Tooltip.Content>
										</Tooltip.Root>
									{:else if download.status === 'paused'}
										<Tooltip.Root>
											<Tooltip.Trigger>
												{#snippet child({ props })}
													<Button
														{...props}
														variant="ghost"
														size="icon-sm"
														class="size-6"
														disabled={actionInFlight?.startsWith(`${download.id}:`)}
														aria-label="Resume download"
														onclick={() => downloadAction(download.id, 'resume')}
														><Play class="size-3.5" /></Button
													>
												{/snippet}
											</Tooltip.Trigger>
											<Tooltip.Content>Resume</Tooltip.Content>
										</Tooltip.Root>
									{/if}
									<Tooltip.Root>
										<Tooltip.Trigger>
											{#snippet child({ props })}
												<Button
													{...props}
													variant="ghost"
													size="icon-sm"
													class="size-6"
													disabled={actionInFlight?.startsWith(`${download.id}:`)}
													aria-label="Cancel download"
													onclick={() => requestCancel(download.id)}><X class="size-3.5" /></Button
												>
											{/snippet}
										</Tooltip.Trigger>
										<Tooltip.Content>Cancel</Tooltip.Content>
									</Tooltip.Root>
								{/if}
							</div>
						</div>
						<div class="pl-[30px]">
							<div
								class="mt-1.5 flex flex-wrap items-center gap-x-1.5 gap-y-1 font-mono text-xs tabular-nums text-muted-foreground"
							>
								<span class="shrink-0 whitespace-nowrap" title={sizeLabel(download)}
									>{sizeLabel(download)}</span
								>
								{#if formatSpeed(download)}<span
										class="inline-flex shrink-0 items-center gap-x-1.5 whitespace-nowrap"
										><span aria-hidden="true">·</span><span class="text-foreground"
											>{formatSpeed(download)}</span
										></span
									>{/if}
								{#if download.seeders != null && (download.status === 'rd_downloading' || download.status === 'processing_torrent')}
									<span class="inline-flex shrink-0 items-center gap-x-1.5 whitespace-nowrap"
										><span aria-hidden="true">·</span><span>{download.seeders} seeders</span></span
									>
								{/if}
								{#if fileCountLabel(download)}
									<span class="inline-flex shrink-0 items-center gap-x-1.5 whitespace-nowrap"
										><span aria-hidden="true">·</span><span>{fileCountLabel(download)}</span></span
									>
								{/if}
								<span class="ml-auto flex shrink-0 items-center gap-2 whitespace-nowrap">
									<span
										class="w-[5ch] text-right"
										aria-label={`Estimated time remaining: ${['downloading', 'rd_downloading', 'processing_torrent'].includes(download.status) ? (estimates[download.id]?.label ?? '—') : 'unavailable'}`}
										>{['downloading', 'rd_downloading', 'processing_torrent'].includes(
											download.status
										)
											? (estimates[download.id]?.label ?? '—')
											: '—'}</span
									>
									<span class="w-[4ch] text-right font-medium text-foreground"
										>{displayProgress(
											download.progress,
											download.status === 'completed' || download.status === 'added_to_rd'
										)}%</span
									>
								</span>
							</div>
							{#if isActive(download.status)}
								<div class={railClass(download.status)} aria-hidden="true">
									<span style={`width: ${Math.min(Math.max(download.progress, 0), 100)}%`}></span>
								</div>
							{/if}
							{#if isMultipart(download) && expandedDownloads[download.id]}
								{#if download.status === 'completed'}
									<ul
										aria-label="Downloaded files"
										class="mt-3 grid gap-0.5 rounded-lg border border-border px-3 py-2"
									>
										{#each download.files ?? [] as file}
											<li class="flex items-center gap-2 py-1 text-[11px]">
												<Check class="size-3.5 shrink-0 text-muted-foreground" />
												<span
													class="min-w-0 flex-1 truncate font-mono text-muted-foreground"
													title={file.name}>{fileName(file)}</span
												>
												<span class="shrink-0 font-mono text-muted-foreground tabular-nums"
													>{fileSizeLabel(download, file)}</span
												>
											</li>
										{/each}
									</ul>
								{:else}
									<ul
										aria-label="Download file progress"
										class="mt-3 grid gap-2.5 rounded-lg border border-border px-3 py-2.5"
									>
										{#each download.files ?? [] as file}
											<li>
												<div class="flex items-baseline gap-2 text-[11px]">
													<span
														class="min-w-0 flex-1 line-clamp-2 font-mono text-muted-foreground"
														title={file.name}>{fileName(file)}</span
													>
													<span
														class="inline-flex shrink-0 items-center gap-1.5 font-mono whitespace-nowrap text-muted-foreground tabular-nums"
													>
														<span>{fileSizeLabel(download, file)}</span>
														{#if download.status !== 'rd_downloading' && download.status !== 'processing_torrent'}
															<span aria-hidden="true">·</span>
															<span
																>{displayProgress(
																	file.progress ?? 0,
																	file.status === 'completed'
																)}%</span
															>
														{/if}
													</span>
												</div>
												{#if download.status !== 'rd_downloading' && download.status !== 'processing_torrent'}
													<Progress
														value={file.progress ?? 0}
														max={100}
														class={`mt-1.5 h-[3px] ${barClass(file.status ?? download.status)}`}
														aria-label={`${fileName(file)} progress: ${displayProgress(file.progress ?? 0, file.status === 'completed')} percent`}
													/>
												{/if}
											</li>
										{/each}
									</ul>
								{/if}
							{/if}
							{#if download.output_path}
								<p
									class="mt-1.5 truncate font-mono text-[11px] text-muted-foreground/70"
									title={pathLabel(download.output_path)}
								>
									{truncateMiddle(pathLabel(download.output_path), 56)}
								</p>
							{/if}

							{#if download.error_message && download.status !== 'cancelled'}
								<Alert.Root variant="destructive" class="mt-2.5 border-destructive/30">
									<Alert.Description class="flex items-start gap-1.5 text-xs leading-relaxed"
										>{errorLabel(download)}</Alert.Description
									>
								</Alert.Root>
							{/if}
						</div>
					</li>
				{/each}
			</ul>
		{/if}
	</div>
</section>
