<script lang="ts">
	import { Clipboard, Link, CircleNotch, X } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import { Input } from '$lib/components/ui/input';
	import FolderPicker from '$lib/components/folder-picker.svelte';
	let {
		link = $bindable(),
		downloadFolder = $bindable(),
		formMessage,
		linkType,
		canAdd,
		adding,
		addDownload,
		pasteLink,
		clearLink
	}: {
		link: string;
		downloadFolder: string;
		formMessage: string;
		linkType: 'empty' | 'magnet' | 'direct' | 'invalid';
		canAdd: boolean;
		adding: boolean;
		addDownload: () => void;
		pasteLink: () => void;
		clearLink: () => void;
	} = $props();
</script>

<!-- add download -->
<div class="console-strip px-3 py-3 sm:px-5 sm:py-4">
	<div class="mb-3 flex items-center justify-between gap-3">
		<p class="text-sm font-semibold tracking-tight text-foreground">New download</p>
		<span class="shrink-0 font-mono text-[10px] tracking-wide text-muted-foreground">
			MAGNET / HTTP
		</span>
	</div>
	<form
		class="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center"
		onsubmit={(e) => {
			e.preventDefault();
			addDownload();
		}}
	>
		<div class="relative min-w-0 flex-1">
			<Link
				class="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-muted-foreground"
			/>
			<Input
				id="link-input"
				class={`h-8 border-transparent bg-transparent pr-20 pl-10 font-mono text-[13px] placeholder:font-sans placeholder:text-[13px] ${linkType === 'invalid' ? '!border-destructive/60' : ''}`}
				bind:value={link}
				placeholder="Paste magnet or link…"
				aria-label="Magnet or direct link"
				aria-invalid={linkType === 'invalid' || !!formMessage}
				aria-describedby={formMessage || linkType === 'invalid' ? 'link-help' : undefined}
				autocomplete="off"
				spellcheck="false"
			/>
			<div class="absolute top-1/2 right-2 flex -translate-y-1/2 items-center gap-0.5">
				<button
					type="button"
					onclick={pasteLink}
					aria-label="Paste from clipboard"
					title="Paste from clipboard"
					class="grid size-7 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
				>
					<Clipboard class="size-3.5" />
				</button>
				{#if link}
					<button
						type="button"
						onclick={clearLink}
						aria-label="Clear link"
						class="grid size-7 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
					>
						<X class="size-3.5" />
					</button>
				{/if}
			</div>
		</div>
		<Button
			type="submit"
			class="h-8 w-full shrink-0 px-4 text-[13px] sm:w-auto"
			disabled={!canAdd || adding}
		>
			{#if adding}<CircleNotch class="size-3.5 animate-spin" />{/if}Add download
		</Button>
	</form>
	<div class="mt-2">
		<label for="download-destination" class="text-xs text-muted-foreground">
			Download folder (optional, on server)
		</label>
		<FolderPicker
			id="download-destination"
			bind:value={downloadFolder}
			showIcon
			presetDisplay="select"
			inputClass="border-transparent bg-transparent placeholder:font-sans placeholder:text-[13px]"
		/>
	</div>
	{#if linkType !== 'empty' || formMessage}
		<div class="mt-3 flex min-h-4 flex-wrap items-center gap-x-3 gap-y-1">
			{#if linkType === 'magnet'}
				<span class="font-mono text-[11px] tracking-tight text-muted-foreground">
					magnet detected
				</span>
			{:else if linkType === 'direct'}
				<span class="font-mono text-[11px] tracking-tight text-muted-foreground">
					direct link detected
				</span>
			{/if}
			{#if formMessage}
				<p id="link-help" class="text-[13px] text-destructive" role="alert">{formMessage}</p>
			{:else if linkType === 'invalid'}
				<p id="link-help" class="text-[13px] text-destructive" role="alert">
					Enter a valid magnet or http(s) link
				</p>
			{/if}
		</div>
	{/if}
</div>
