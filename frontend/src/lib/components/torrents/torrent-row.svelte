<script lang="ts">
	import {
		ArrowDown,
		CaretRight,
		Check,
		CircleNotch,
		Download,
		Info,
		Play,
		Trash,
		WarningCircle
	} from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Tooltip from '$lib/components/ui/tooltip';
	import StatusBadge from '$lib/components/status-badge.svelte';
	import { statusKind } from '$lib/status';
	import { formatBytes, formatDateTimeCompact } from '$lib/format';
	import type { RdFile, RdTorrent, StreamState } from './types';

	let {
		torrent,
		expanded,
		files,
		filesLoading,
		filesError,
		imported,
		importing,
		downloadingFileId,
		streamingLinks,
		onToggleFiles,
		onRetryFiles,
		onImportTorrent,
		onDeleteTorrent,
		onPlayFile,
		onShowMediaInfo,
		onDownloadFile
	}: {
		torrent: RdTorrent;
		expanded: boolean;
		files: RdFile[];
		filesLoading: boolean;
		filesError: string;
		imported: boolean;
		importing: boolean;
		downloadingFileId: string | null;
		streamingLinks: Record<string, StreamState>;
		onToggleFiles: () => void;
		onRetryFiles: () => void;
		onImportTorrent: () => void;
		onDeleteTorrent: () => void;
		onPlayFile: (file: RdFile) => void;
		onShowMediaInfo: (file: RdFile) => void;
		onDownloadFile: (file: RdFile) => void;
	} = $props();

	function formatSpeed(bps?: number) {
		if (!bps || bps <= 0) return '';
		const mbps = bps / 1024 / 1024;
		if (mbps < 1) return `${(mbps * 1024).toFixed(0)} KB/s`;
		return `${mbps.toFixed(1)} MB/s`;
	}

	function statusClass(status: string) {
		const kind = statusKind(status);
		if (kind === 'destructive') return 'text-destructive';
		if (kind === 'success') return 'text-foreground';
		return 'text-muted-foreground';
	}

	function railClass(status: string) {
		const kind = statusKind(status);
		if (kind === 'success') return 'ledger-rail is-done';
		if (kind === 'destructive') return 'ledger-rail is-failed';
		return 'ledger-rail';
	}

	const meta = $derived.by(() => {
		const parts: string[] = [];
		if (torrent.bytes > 0) parts.push(formatBytes(torrent.bytes));
		const speed = formatSpeed(torrent.speed);
		if (speed) parts.push(speed);
		if (torrent.seeders != null && torrent.status === 'downloading') {
			parts.push(`${torrent.seeders} seeders`);
		}
		const added = formatDateTimeCompact(torrent.added);
		if (added) parts.push(added);
		return parts;
	});
</script>

<li class="ledger-row row-enter group">
	<div class="flex items-start gap-1.5">
		<div class="flex h-7 w-6 shrink-0 items-center justify-center">
			<button
				type="button"
				class="grid size-6 shrink-0 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground focus-visible:outline-1 focus-visible:outline-offset-1 focus-visible:outline-ring"
				aria-expanded={expanded}
				aria-label={`${expanded ? 'Hide' : 'Show'} files for ${torrent.filename}`}
				onclick={onToggleFiles}
			>
				<CaretRight
					class={`size-3.5 transition-transform duration-200 ${expanded ? 'rotate-90' : ''}`}
				/>
			</button>
		</div>
		<div class="min-w-0 flex-1">
			<div class="flex h-7 items-center justify-between gap-2 sm:gap-3">
				<div class="flex min-w-0 flex-1 items-center gap-2">
					<p
						class="min-w-0 flex-1 truncate text-sm leading-5 font-medium tracking-tight"
						title={torrent.filename}
					>
						{torrent.filename}
					</p>
					<span class="hidden shrink-0 sm:inline-flex"><StatusBadge status={torrent.status} /></span
					>
					<span
						class={`inline-flex shrink-0 items-center sm:hidden ${statusClass(torrent.status)}`}
						aria-label={torrent.status.replaceAll('_', ' ')}
						title={torrent.status.replaceAll('_', ' ')}
					>
						{#if torrent.status === 'downloaded'}
							<Check class="size-4" aria-hidden="true" />
						{:else if ['error', 'magnet_error', 'virus', 'dead'].includes(torrent.status)}
							<WarningCircle class="size-4" aria-hidden="true" />
						{:else if torrent.status === 'downloading'}
							<ArrowDown class="size-4" aria-hidden="true" />
						{:else}
							<CircleNotch class="size-4" aria-hidden="true" />
						{/if}
					</span>
				</div>
				<div class="flex shrink-0 items-center gap-0.5">
					{#if torrent.status === 'downloaded'}
						{#if imported}
							<span
								class="grid size-7 place-items-center text-foreground"
								title="Added to downloads"
								aria-label="Added to downloads"
							>
								<Check class="size-3.5" />
							</span>
						{:else}
							<Tooltip.Root>
								<Tooltip.Trigger>
									{#snippet child({ props })}
										<Button
											{...props}
											variant="ghost"
											size="icon-sm"
											class="size-7"
											aria-label={`Add ${torrent.filename} to downloads`}
											disabled={importing}
											onclick={onImportTorrent}
										>
											{#if importing}
												<CircleNotch class="size-3.5 animate-spin" />
											{:else}
												<Download class="size-3.5" />
											{/if}
										</Button>
									{/snippet}
								</Tooltip.Trigger>
								<Tooltip.Content>Add to downloads</Tooltip.Content>
							</Tooltip.Root>
						{/if}
					{/if}
					<Tooltip.Root>
						<Tooltip.Trigger>
							{#snippet child({ props })}
								<Button
									{...props}
									variant="ghost"
									size="icon-sm"
									class="size-7"
									aria-label={`Delete ${torrent.filename} from Real-Debrid`}
									onclick={onDeleteTorrent}
								>
									<Trash class="size-3.5" />
								</Button>
							{/snippet}
						</Tooltip.Trigger>
						<Tooltip.Content>Delete from Real-Debrid</Tooltip.Content>
					</Tooltip.Root>
				</div>
			</div>
			<div
				class="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-xs tabular-nums text-muted-foreground"
			>
				{#each meta as part}
					<span>{part}</span>
				{/each}
				{#if torrent.status !== 'downloaded'}
					<span class="ml-auto shrink-0 text-xs font-medium text-foreground">
						{Math.round(torrent.progress)}%
					</span>
				{/if}
			</div>
			{#if torrent.status !== 'downloaded'}
				<div class={railClass(torrent.status)} aria-hidden="true">
					<span style={`width: ${Math.min(Math.max(torrent.progress, 0), 100)}%`}></span>
				</div>
			{/if}
			{#if expanded}
				<div class="mt-3 rounded-lg border border-border px-3 py-2">
					{#if filesLoading}
						<p class="flex items-center gap-2 px-1 py-2 text-xs text-muted-foreground">
							<CircleNotch class="size-3.5 animate-spin" /> Loading files…
						</p>
					{:else if filesError}
						<div class="flex items-center justify-between gap-3 px-1 py-1">
							<p class="min-w-0 flex-1 text-xs leading-relaxed text-destructive">
								{filesError}
							</p>
							<Button variant="ghost" size="xs" class="h-7 shrink-0" onclick={onRetryFiles}
								>Retry</Button
							>
						</div>
					{:else if files.length === 0}
						<p class="px-1 py-2 text-xs text-muted-foreground">
							No constituent files reported.
						</p>
					{:else}
						<ul class="divide-y divide-border/50">
							{#each files as file (file.id ?? file.path)}
								<li class="flex items-center gap-2 py-1.5 text-xs">
									<span
										class="min-w-0 flex-1 truncate font-mono text-muted-foreground"
										title={file.path ?? 'Unnamed file'}>{file.path ?? 'Unnamed file'}</span
									>
									<span class="shrink-0 font-mono text-muted-foreground tabular-nums"
										>{formatBytes(file.bytes ?? 0)}</span
									>
									<div class="flex shrink-0 items-center gap-0.5">
										{#if file.individually_downloadable && file.id != null}
											{const stream = $derived(streamingLinks[`${torrent.id}:${file.id}`])}
											{#if stream?.status === 'loading'}
												<span
													class="grid size-7 place-items-center text-muted-foreground"
													aria-label="Checking streaming availability"
												>
													<CircleNotch class="size-3 animate-spin" />
												</span>
											{:else}
												<Tooltip.Root>
													<Tooltip.Trigger>
														{#snippet child({ props })}
															<Button
																{...props}
																variant="ghost"
																size="icon-sm"
																class="size-7"
																aria-label={`Play ${file.path ?? 'file'} in Real-Debrid`}
																onclick={() => onPlayFile(file)}
															>
																<Play class="size-3.5" />
															</Button>
														{/snippet}
													</Tooltip.Trigger>
													<Tooltip.Content>Play in Real-Debrid</Tooltip.Content>
												</Tooltip.Root>
												<Tooltip.Root>
													<Tooltip.Trigger>
														{#snippet child({ props })}
															<Button
																{...props}
																variant="ghost"
																size="icon-sm"
																class="size-7"
																aria-label={`Show media info for ${file.path ?? 'file'}`}
																onclick={() => onShowMediaInfo(file)}
															>
																<Info class="size-3.5" />
															</Button>
														{/snippet}
													</Tooltip.Trigger>
													<Tooltip.Content>Media info</Tooltip.Content>
												</Tooltip.Root>
											{/if}
											<Tooltip.Root>
												<Tooltip.Trigger>
													{#snippet child({ props })}
														<Button
															{...props}
															variant="ghost"
															size="icon-sm"
															class="size-7"
															disabled={file.id == null || downloadingFileId !== null}
															aria-label={`Add ${file.path ?? 'file'} to downloads`}
															onclick={() => onDownloadFile(file)}
														>
															{#if downloadingFileId === `${torrent.id}:${file.id}`}
																<CircleNotch class="size-3.5 animate-spin" />
															{:else}
																<Download class="size-3.5" />
															{/if}
														</Button>
													{/snippet}
												</Tooltip.Trigger>
												<Tooltip.Content>Add file to downloads</Tooltip.Content>
											</Tooltip.Root>
										{/if}
									</div>
								</li>
							{/each}
						</ul>
					{/if}
				</div>
			{/if}
		</div>
	</div>
</li>
