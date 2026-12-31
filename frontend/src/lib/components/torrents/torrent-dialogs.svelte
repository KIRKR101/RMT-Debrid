<script lang="ts">
	import { CircleNotch, Play } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Dialog from '$lib/components/ui/dialog';
	import { Label } from '$lib/components/ui/label';
	import FolderPicker from '$lib/components/folder-picker.svelte';
	import type { StreamOptions, StreamState } from './types';

	let {
		streamDialogOpen = $bindable(false),
		streamDialogLoading,
		activeStreamKey,
		streamingLinks,
		streamingData,
		deleteRdDialogOpen = $bindable(false),
		deletingRd,
		onConfirmDeleteRd,
		destinationOpen = $bindable(false),
		destinationFolder = $bindable(''),
		onConfirmDestination
	}: {
		streamDialogOpen: boolean;
		streamDialogLoading: boolean;
		activeStreamKey: string | null;
		streamingLinks: Record<string, StreamState>;
		streamingData: Record<string, StreamOptions>;
		deleteRdDialogOpen: boolean;
		deletingRd: boolean;
		onConfirmDeleteRd: () => void;
		destinationOpen: boolean;
		destinationFolder: string;
		onConfirmDestination: () => void;
	} = $props();

	function trackEntries(tracks: unknown): Array<{ id: string; label: string }> {
		if (!tracks || typeof tracks !== 'object') return [];
		const rows: Array<{ id: string; label: string }> = [];
		for (const [id, track] of Object.entries(tracks as Record<string, unknown>)) {
			if (!track || typeof track !== 'object') continue;
			const record = track as Record<string, unknown>;
			const lang =
				typeof record.lang === 'string' && record.lang
					? record.lang
					: typeof record.lang_iso === 'string'
						? record.lang_iso
						: id;
			const extras: string[] = [];
			if (typeof record.codec === 'string' && record.codec) extras.push(record.codec);
			if (typeof record.channels === 'number' && record.channels)
				extras.push(`${record.channels}ch`);
			if (typeof record.sampling === 'number' && record.sampling)
				extras.push(`${record.sampling}Hz`);
			if (typeof record.type === 'string' && record.type) extras.push(record.type);
			if (typeof record.width === 'number' && typeof record.height === 'number')
				extras.push(`${record.width}x${record.height}`);
			rows.push({ id, label: extras.length > 0 ? `${lang} (${extras.join(' · ')})` : `${lang}` });
		}
		return rows;
	}

	function mediaSummary(mediaInfos: unknown): {
		type?: string;
		duration?: number;
		audio: Array<{ id: string; label: string }>;
		subs: Array<{ id: string; label: string }>;
	} {
		const summary: {
			type?: string;
			duration?: number;
			audio: Array<{ id: string; label: string }>;
			subs: Array<{ id: string; label: string }>;
		} = { audio: [], subs: [] };
		if (!mediaInfos || typeof mediaInfos !== 'object') return summary;
		const info = mediaInfos as Record<string, unknown>;
		if (typeof info.type === 'string' && info.type) summary.type = info.type;
		if (typeof info.duration === 'number') summary.duration = info.duration;
		const details = info.details;
		if (details && typeof details === 'object') {
			const record = details as Record<string, unknown>;
			summary.audio = trackEntries(record.audio);
			summary.subs = trackEntries(record.subtitles);
		}
		return summary;
	}
</script>

<Dialog.Root bind:open={streamDialogOpen}>
	<Dialog.Content class="gap-0 p-0 sm:max-w-[480px]">
		<div class="px-5 pt-5 pr-12 pb-4">
			<Dialog.Header>
				<Dialog.Title>Stream file</Dialog.Title>
			</Dialog.Header>
		</div>
		<div class="max-h-[60vh] space-y-4 overflow-y-auto px-5 pb-5">
			{#if streamDialogLoading || (activeStreamKey && streamingLinks[activeStreamKey]?.status === 'loading')}
				<p class="flex items-center gap-2 text-xs text-muted-foreground">
					<CircleNotch class="size-3.5 animate-spin" /> Loading streaming versions…
				</p>
			{:else if activeStreamKey && streamingData[activeStreamKey]}
				{const options = $derived(streamingData[activeStreamKey])}
				{const summary = $derived(mediaSummary(options.media_infos))}
				{#if summary.type || summary.duration !== undefined || summary.audio.length > 0 || summary.subs.length > 0}
					<div
						class="space-y-2 rounded-xl border border-border/60 bg-muted/30 px-3 py-2 text-xs text-muted-foreground"
					>
						{#if summary.type || summary.duration !== undefined}
							<p>
								{#if summary.type}Type: {summary.type} ·
								{/if}
								{#if summary.duration !== undefined}Duration: {Math.round(summary.duration)}s{/if}
							</p>
						{/if}
						{#if summary.audio.length > 0}
							<div>
								<p class="mb-1 font-medium text-foreground">Audio · {summary.audio.length}</p>
								<ul class="list-disc space-y-0.5 pl-4">
									{#each summary.audio as track (track.id)}
										<li>{track.label}</li>
									{/each}
								</ul>
							</div>
						{/if}
						{#if summary.subs.length > 0}
							<div>
								<p class="mb-1 font-medium text-foreground">Subtitles · {summary.subs.length}</p>
								<ul class="list-disc space-y-0.5 pl-4">
									{#each summary.subs as track (track.id)}
										<li>{track.label}</li>
									{/each}
								</ul>
							</div>
						{/if}
						{#if summary.audio.length > 0 || summary.subs.length > 0}
							<p class="text-[11px]">
								The Real-Debrid player lets you choose the available tracks.
							</p>
						{/if}
					</div>
				{/if}
				<a
					href={options.streaming_url}
					target="_blank"
					rel="noopener noreferrer"
					class="flex items-center justify-center gap-2 rounded-md border border-border/50 px-3 py-2 text-xs hover:bg-muted"
				>
					<Play class="size-3.5" /> Open Real-Debrid player
				</a>
			{:else}
				<p class="text-xs text-muted-foreground">No streaming versions available.</p>
			{/if}
		</div>
	</Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={deleteRdDialogOpen}>
	<Dialog.Content class="gap-0 p-0 sm:max-w-[420px]">
		<div class="px-5 pt-5 pr-12 pb-4">
			<Dialog.Header>
				<Dialog.Title>Delete from Real-Debrid?</Dialog.Title>
			</Dialog.Header>
		</div>
		<Dialog.Footer class="border-t border-border/60 bg-muted/20 px-5 py-3.5">
			<Dialog.Close>
				{#snippet child({ props })}
					<Button variant="outline" size="sm" {...props}>Keep</Button>
				{/snippet}
			</Dialog.Close>
			<Button variant="destructive" size="sm" disabled={deletingRd} onclick={onConfirmDeleteRd}>
				{#if deletingRd}<CircleNotch class="size-3.5 animate-spin" /> Deleting…{:else}Delete{/if}
			</Button>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={destinationOpen}>
	<Dialog.Content class="gap-4 p-5 sm:max-w-[520px]">
		<Dialog.Header>
			<Dialog.Title>Choose download folder</Dialog.Title>
			<Dialog.Description
				>Choose a folder on the server, or leave this blank to use the default.</Dialog.Description
			>
		</Dialog.Header>
		<Label for="torrent-destination">Download folder</Label>
		<FolderPicker id="torrent-destination" bind:value={destinationFolder} />
		<Dialog.Footer>
			<Button variant="outline" onclick={() => (destinationOpen = false)}>Cancel</Button>
			<Button
				onclick={() => {
					destinationOpen = false;
					onConfirmDestination();
				}}>Download</Button
			>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>
