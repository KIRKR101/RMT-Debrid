<script lang="ts">
	import { CircleNotch, Check, FolderOpen, Plus, Trash, WarningCircle, X } from 'phosphor-svelte';
	import FolderBrowserDialog from '$lib/components/folder-browser-dialog.svelte';
	import * as Alert from '$lib/components/ui/alert';
	import { Button } from '$lib/components/ui/button';
	import * as Dialog from '$lib/components/ui/dialog';
	import { Checkbox } from '$lib/components/ui/checkbox';
	import { Input } from '$lib/components/ui/input';
	import { formatDateShort } from '$lib/format';
	import {
		normalizeFolderPresets,
		setFolderPresets,
		type FolderPreset
	} from '$lib/folder-presets.svelte';
	import { toast } from 'svelte-sonner';

	export type Account = {
		username: string;
		type: string;
		expiration?: string;
		points: number;
	};

	type SettingsData = {
		download_folder: string;
		folder_presets: FolderPreset[];
		max_concurrent_downloads: number;
		auto_retry_max: number;
		auto_retry_backoff_seconds: number;
		auto_retry_max_backoff_seconds: number;
		rd_api_key_set: boolean;
		rd_api_key_hint: string;
		auth_configured: boolean;
		app_password_set: boolean;
		webhook_url: string;
		webhook_token_set: boolean;
		webhook_events: string[];
		config_path?: string;
		prowlarr_url: string;
		prowlarr_api_key_set: boolean;
		prowlarr_result_limit: number;
		torrentio_url: string;
		torrentio_filter: string;
		torrentio_credentials_set: boolean;
	};

	let {
		open = $bindable(false),
		account,
		accountError,
		onUnauthorized,
		onSaved
	}: {
		open: boolean;
		account: Account | null;
		accountError: string;
		onUnauthorized: () => void;
		onSaved: () => void;
	} = $props();

	let settings = $state<SettingsData>({
		download_folder: '',
		folder_presets: [],
		max_concurrent_downloads: 1,
		auto_retry_max: 3,
		auto_retry_backoff_seconds: 5,
		auto_retry_max_backoff_seconds: 60,
		rd_api_key_set: false,
		rd_api_key_hint: '',
		auth_configured: false,
		app_password_set: false,
		webhook_url: '',
		webhook_token_set: false,
		webhook_events: ['download.completed'],
		prowlarr_url: '',
		prowlarr_api_key_set: false,
		prowlarr_result_limit: 20,
		torrentio_url: '',
		torrentio_filter: '',
		torrentio_credentials_set: false
	});

	let apiKey = $state('');
	let appPassword = $state('');
	let webhookToken = $state('');
	let prowlarrApiKey = $state('');
	const webhookEventOptions = [
		['download.started', 'Download started'],
		['download.paused', 'Download paused'],
		['download.resumed', 'Download resumed'],
		['download.rd_completed', 'Real-Debrid download finished'],
		['download.completed', 'Local download completed'],
		['download.failed', 'Download failed'],
		['download.cancelled', 'Download cancelled']
	] as const;

	let settingsMessage = $state<{ type: 'success' | 'error'; text: string } | null>(null);
	let settingsLoading = $state(false);
	let settingsLoadError = $state('');
	let saving = $state(false);
	let testingWebhook = $state(false);
	let discardSettingsDialogOpen = $state(false);
	let folderBrowserOpen = $state(false);
	let folderBrowserTarget = $state<number | null>(null);
	let folderBrowserInitialPath = $state('');
	let settingsSnapshot = $state('');
	let settingsBaseline = $state<SettingsData | null>(null);

	function clonePresets(presets: FolderPreset[]) {
		return presets.map((preset) => ({ name: preset.name, path: preset.path }));
	}

	function folderBasename(path: string): string {
		const trimmed = path.trim().replace(/[\\/]+$/, '');
		if (!trimmed) return '';
		const parts = trimmed.split(/[\\/]/).filter(Boolean);
		return parts[parts.length - 1] ?? trimmed;
	}

	function uniquePresetName(base: string): string {
		const candidate = base.trim() || 'Folder';
		const existing = new Set(settings.folder_presets.map((p) => p.name.trim().toLowerCase()));
		if (!existing.has(candidate.toLowerCase())) return candidate;
		let n = 2;
		while (existing.has(`${candidate} ${n}`.toLowerCase())) n++;
		return `${candidate} ${n}`;
	}

	function addPreset() {
		if (settings.folder_presets.length >= 50) return;
		settings.folder_presets = [...settings.folder_presets, { name: '', path: '' }];
	}

	function browseForPreset(index: number) {
		folderBrowserTarget = index;
		folderBrowserInitialPath = settings.folder_presets[index]?.path || settings.download_folder;
		folderBrowserOpen = true;
	}

	function handleFolderBrowserSelect(selectedPath: string) {
		if (folderBrowserTarget === null) return;
		const target = settings.folder_presets[folderBrowserTarget];
		if (!target) return;
		const nextName = target.name.trim()
			? target.name
			: uniquePresetName(folderBasename(selectedPath));
		settings.folder_presets = settings.folder_presets.map((preset, index) =>
			index === folderBrowserTarget ? { name: nextName, path: selectedPath } : preset
		);
	}

	function removePreset(index: number) {
		settings.folder_presets = settings.folder_presets.filter((_, i) => i !== index);
	}

	function settingsFingerprint(value: SettingsData = settings) {
		return JSON.stringify({
			download_folder: value.download_folder,
			folder_presets: value.folder_presets.map((preset) => ({
				name: preset.name,
				path: preset.path
			})),
			max_concurrent_downloads: Number(value.max_concurrent_downloads),
			auto_retry_max: Number(value.auto_retry_max),
			auto_retry_backoff_seconds: Number(value.auto_retry_backoff_seconds),
			auto_retry_max_backoff_seconds: Number(value.auto_retry_max_backoff_seconds),
			webhook_url: value.webhook_url,
			webhook_events: [...value.webhook_events].sort(),
			prowlarr_url: value.prowlarr_url,
			prowlarr_result_limit: Number(value.prowlarr_result_limit),
			torrentio_url: value.torrentio_url,
			torrentio_filter: value.torrentio_filter
		});
	}

	const settingsDirty = $derived(
		(settingsSnapshot !== '' && settingsSnapshot !== settingsFingerprint()) ||
			!!apiKey ||
			!!appPassword ||
			!!webhookToken ||
			!!prowlarrApiKey
	);

	async function request(path: string, init: RequestInit = {}) {
		const response = await fetch(path, init);
		const data = await response.json().catch(() => ({}));
		if (!response.ok) {
			if (response.status === 401) onUnauthorized();
			throw new Error(data.detail || 'Request failed');
		}
		return data;
	}

	async function fetchSettings() {
		settingsLoading = true;
		settingsLoadError = '';
		try {
			const data = await request('/api/settings');
			const folderPresets = normalizeFolderPresets(data.folder_presets);
			settings = {
				...data,
				folder_presets: clonePresets(folderPresets)
			};
			setFolderPresets(folderPresets);
			settingsBaseline = {
				...settings,
				folder_presets: clonePresets(settings.folder_presets),
				webhook_events: [...settings.webhook_events]
			};
			settingsSnapshot = settingsFingerprint();
		} catch (error) {
			settingsLoadError = error instanceof Error ? error.message : 'Settings unavailable';
		} finally {
			settingsLoading = false;
		}
	}

	$effect(() => {
		if (open) {
			apiKey = '';
			appPassword = '';
			webhookToken = '';
			prowlarrApiKey = '';
			settingsMessage = null;
			discardSettingsDialogOpen = false;
			folderBrowserOpen = false;
			void fetchSettings();
		}
	});

	function protectSettingsDialog(event: Event) {
		if (folderBrowserOpen) {
			event.preventDefault();
			return;
		}
		if (!settingsDirty || saving) return;
		event.preventDefault();
		discardSettingsDialogOpen = true;
	}

	function requestSettingsClose() {
		if (settingsDirty && !saving) {
			discardSettingsDialogOpen = true;
			return;
		}
		open = false;
	}

	function discardSettingsChanges() {
		if (settingsBaseline)
			settings = {
				...settingsBaseline,
				folder_presets: clonePresets(settingsBaseline.folder_presets),
				webhook_events: [...settingsBaseline.webhook_events]
			};
		apiKey = '';
		appPassword = '';
		webhookToken = '';
		prowlarrApiKey = '';
		settingsMessage = null;
		discardSettingsDialogOpen = false;
		open = false;
	}

	async function saveSettings() {
		if (saving || settingsLoading || settingsLoadError) return;
		const normalizedPresets: FolderPreset[] = [];
		const seenNames = new Set<string>();
		for (const preset of settings.folder_presets) {
			const name = preset.name.trim();
			const path = preset.path.trim();
			if (!name || !path) {
				settingsMessage = {
					type: 'error',
					text: 'Each destination preset requires both a name and a folder path.'
				};
				return;
			}
			const key = name.toLowerCase();
			if (seenNames.has(key)) {
				settingsMessage = {
					type: 'error',
					text: `Duplicate destination preset name: "${name}".`
				};
				return;
			}
			seenNames.add(key);
			normalizedPresets.push({ name, path });
		}
		saving = true;
		settingsMessage = null;
		try {
			const data = await request('/api/settings', {
				method: 'PUT',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					rd_api_key: apiKey || null,
					app_password: appPassword || null,
					download_folder: settings.download_folder,
					folder_presets: normalizedPresets,
					max_concurrent_downloads: Number(settings.max_concurrent_downloads),
					auto_retry_max: Number(settings.auto_retry_max),
					auto_retry_backoff_seconds: Number(settings.auto_retry_backoff_seconds),
					auto_retry_max_backoff_seconds: Number(settings.auto_retry_max_backoff_seconds),
					webhook_url: settings.webhook_url,
					webhook_token: webhookToken || null,
					webhook_events: settings.webhook_events,
					prowlarr_url: settings.prowlarr_url,
					prowlarr_api_key: prowlarrApiKey || null,
					prowlarr_result_limit: Number(settings.prowlarr_result_limit) || null,
					torrentio_url: settings.torrentio_url,
					torrentio_filter: settings.torrentio_filter
				})
			});
			const savedPresets = normalizeFolderPresets(data.folder_presets);
			settings = {
				...data,
				folder_presets: clonePresets(savedPresets)
			};
			setFolderPresets(savedPresets);
			settingsBaseline = {
				...settings,
				folder_presets: clonePresets(settings.folder_presets),
				webhook_events: [...settings.webhook_events]
			};
			settingsSnapshot = settingsFingerprint();
			apiKey = '';
			appPassword = '';
			webhookToken = '';
			prowlarrApiKey = '';
			open = false;
			toast.success('Settings saved.');
			onSaved();
		} catch (error) {
			settingsMessage = {
				type: 'error',
				text: error instanceof Error ? error.message : 'Failed to save settings.'
			};
		} finally {
			saving = false;
		}
	}

	async function testWebhook() {
		if (testingWebhook) return;
		testingWebhook = true;
		try {
			await request('/api/settings/test-webhook', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ url: settings.webhook_url || undefined })
			});
			toast.success('Test webhook delivered.');
		} catch (error) {
			toast.error(error instanceof Error ? error.message : 'Webhook test failed');
		} finally {
			testingWebhook = false;
		}
	}
</script>

<Dialog.Root bind:open>
	<Dialog.Content
		class={`max-h-[85dvh] gap-0 p-0 ${discardSettingsDialogOpen ? 'sm:max-w-[420px]' : 'sm:max-w-[680px]'}`}
		showCloseButton={false}
		onInteractOutside={protectSettingsDialog}
		onEscapeKeydown={protectSettingsDialog}
	>
		{#if discardSettingsDialogOpen}
			<div class="grid gap-0">
				<div class="px-5 pt-5 pr-12 pb-4">
					<Dialog.Header>
						<div class="flex items-center gap-3">
							<span
								class="grid size-8 shrink-0 place-items-center rounded-full bg-destructive/10 text-destructive"
							>
								<WarningCircle class="size-4" />
							</span>
							<Dialog.Title>Discard unsaved changes?</Dialog.Title>
						</div>
					</Dialog.Header>
				</div>
				<Dialog.Footer class="border-t border-border/60 bg-muted/20 px-5 py-3.5">
					<Button
						variant="outline"
						size="sm"
						class="h-8"
						onclick={() => (discardSettingsDialogOpen = false)}
					>
						Keep editing
					</Button>
					<Button variant="destructive" size="sm" class="h-8" onclick={discardSettingsChanges}>
						Discard changes
					</Button>
				</Dialog.Footer>
			</div>
		{:else}
			<div class="relative border-b border-border px-5 pt-5 pb-4 sm:px-6">
				<Dialog.Header class="gap-1 pr-10">
					<div class="flex items-center gap-3">
						<Dialog.Title>Settings</Dialog.Title>
					</div>
				</Dialog.Header>
				<Button
					variant="ghost"
					size="icon-sm"
					class="absolute top-3 right-3 shrink-0 text-muted-foreground hover:text-foreground"
					onclick={requestSettingsClose}
					aria-label="Close settings"
				>
					<X class="size-4" />
				</Button>
			</div>

			<div
				class="max-h-[calc(85dvh-9rem)] overflow-y-auto px-4 py-5 sm:px-6"
				aria-busy={settingsLoading}
			>
				{#if settingsLoading}
					<div
						class="flex items-center justify-center gap-2 rounded-lg border border-border bg-muted/30 px-4 py-8 text-[13px] text-muted-foreground"
						role="status"
					>
						<CircleNotch class="size-4 animate-spin" /> Loading latest settings…
					</div>
				{:else if settingsLoadError}
					<Alert.Root variant="destructive" class="flex items-center justify-between gap-3">
						<Alert.Description class="min-w-0 flex-1">{settingsLoadError}</Alert.Description>
						<Button
							variant="outline"
							size="xs"
							class="h-7 shrink-0"
							onclick={() => void fetchSettings()}
						>
							Retry
						</Button>
					</Alert.Root>
				{:else}
					<div class="grid gap-8">
						<section aria-labelledby="settings-account-heading" class="grid gap-2.5">
							<h3 id="settings-account-heading" class="text-[13px] font-medium text-foreground">
								Account
							</h3>
							{#if account}
								<dl
									class="divide-y divide-border overflow-hidden rounded-lg border border-border bg-muted/30 text-[13px] leading-5"
								>
									<div class="flex items-center justify-between gap-4 px-4 py-2.5">
										<dt class="text-muted-foreground">Username</dt>
										<dd class="min-w-0 truncate font-medium">{account.username}</dd>
									</div>
									<div class="flex items-center justify-between gap-4 px-4 py-2.5">
										<dt class="text-muted-foreground">Plan</dt>
										<dd class="font-medium capitalize">{account.type}</dd>
									</div>
									<div class="flex items-center justify-between gap-4 px-4 py-2.5">
										<dt class="text-muted-foreground">Expires</dt>
										<dd class="font-medium tabular-nums">{formatDateShort(account.expiration)}</dd>
									</div>
									<div class="flex items-center justify-between gap-4 px-4 py-2.5">
										<dt class="text-muted-foreground">Fidelity points</dt>
										<dd class="font-medium tabular-nums">{account.points.toLocaleString()}</dd>
									</div>
								</dl>
							{:else if accountError}
								<Alert.Root variant="destructive">
									<Alert.Description class="text-[13px]">
										{accountError}. Check your API key below.
									</Alert.Description>
								</Alert.Root>
							{:else}
								<div
									class="flex items-center justify-center gap-2 rounded-lg border border-border bg-muted/30 px-4 py-6 text-[13px] text-muted-foreground"
								>
									<CircleNotch class="size-4 animate-spin" /> Loading account…
								</div>
							{/if}
						</section>

						<form
							id="settings-form"
							aria-labelledby="settings-preferences-heading"
							class="grid gap-3"
							onsubmit={(e) => {
								e.preventDefault();
								saveSettings();
							}}
						>
							<h3
								id="settings-preferences-heading"
								class="mb-2 text-[13px] font-medium text-foreground"
							>
								Configuration
							</h3>
							<div class="grid gap-7">
								<section
									class="grid gap-4 border-t border-border pt-5"
									aria-labelledby="settings-access-heading"
								>
									<h4
										id="settings-access-heading"
										class="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground"
									>
										Access
									</h4>
									<div class="grid gap-2">
										<label for="api-key" class="text-[13px] leading-none font-medium">
											Real-Debrid API key
										</label>
										<Input
											id="api-key"
											type="password"
											bind:value={apiKey}
											disabled={saving}
											placeholder="Leave blank to keep current"
											autocomplete="new-password"
											aria-describedby="api-key-hint"
											class="h-8 font-mono text-[13px]"
										/>
										<p
											id="api-key-hint"
											class="flex items-center gap-1.5 text-xs leading-4 text-muted-foreground"
										>
											{#if settings.rd_api_key_set}
												<span>
													Key set: <span class="font-mono">
														•••{settings.rd_api_key_hint.slice(-4)}
													</span>
												</span>
											{:else}
												<span>No key configured yet</span>
											{/if}
										</p>
									</div>
									<div class="grid gap-2">
										<label for="app-password" class="text-[13px] leading-none font-medium">
											Password
										</label>
										<Input
											id="app-password"
											type="password"
											bind:value={appPassword}
											disabled={saving}
											placeholder={settings.app_password_set
												? 'Leave blank to keep current'
												: 'Optional'}
											autocomplete="new-password"
											class="h-9 font-mono text-[13px]"
										/>
									</div>
								</section>
								<section
									class="grid gap-4 border-t border-border pt-5"
									aria-labelledby="settings-downloads-heading"
								>
									<h4
										id="settings-downloads-heading"
										class="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground"
									>
										Downloads
									</h4>
									<div class="grid gap-5 sm:grid-cols-[minmax(0,4fr)_minmax(8rem,1fr)]">
										<div class="grid gap-2">
											<label for="download-folder" class="text-[13px] leading-none font-medium">
												Download folder
											</label>
											<Input
												id="download-folder"
												bind:value={settings.download_folder}
												disabled={saving}
												required
												autocomplete="off"
												spellcheck="false"
												placeholder="/downloads"
												class="h-8 font-mono text-[13px]"
											/>
										</div>
										<div class="grid gap-2">
											<label for="max-concurrent" class="text-[13px] leading-none font-medium">
												Concurrent
											</label>
											<Input
												id="max-concurrent"
												type="number"
												min="1"
												max="20"
												inputmode="numeric"
												bind:value={settings.max_concurrent_downloads}
												disabled={saving}
												required
												class="h-8 w-24 tabular-nums"
											/>
										</div>
									</div>
									<div class="grid gap-3 sm:grid-cols-3">
										<div class="grid gap-2">
											<label for="auto-retry-max" class="text-[13px] leading-none font-medium">
												Auto-retries
											</label>
											<Input
												id="auto-retry-max"
												type="number"
												min="0"
												max="10"
												inputmode="numeric"
												bind:value={settings.auto_retry_max}
												disabled={saving}
												required
												class="h-8 tabular-nums"
											/>
											<p class="text-xs leading-4 text-muted-foreground">0 disables retries</p>
										</div>
										<div class="grid gap-2">
											<label for="auto-retry-backoff" class="text-[13px] leading-none font-medium">
												Initial backoff (s)
											</label>
											<Input
												id="auto-retry-backoff"
												type="number"
												min="1"
												max="300"
												inputmode="numeric"
												bind:value={settings.auto_retry_backoff_seconds}
												disabled={saving}
												required
												class="h-8 tabular-nums"
											/>
										</div>
										<div class="grid gap-2">
											<label for="auto-retry-max-backoff" class="text-[13px] leading-none font-medium">
												Max backoff (s)
											</label>
											<Input
												id="auto-retry-max-backoff"
												type="number"
												min="1"
												max="3600"
												inputmode="numeric"
												bind:value={settings.auto_retry_max_backoff_seconds}
												disabled={saving}
												required
												class="h-8 tabular-nums"
											/>
										</div>
									</div>
									<div class="grid gap-2.5 pt-1">
										<div class="flex items-center justify-between gap-3">
											<div class="grid gap-0.5">
												<span class="text-[13px] leading-none font-medium">
													Destination presets
												</span>
												<span class="text-xs leading-4 text-muted-foreground">
													One-click server folders shown in the folder picker
												</span>
											</div>
											<Button
												type="button"
												variant="outline"
												size="sm"
												class="h-7 shrink-0 gap-1 px-2.5 text-xs"
												disabled={saving || settings.folder_presets.length >= 50}
												onclick={addPreset}
											>
												<Plus class="size-3.5" /> Add preset
											</Button>
										</div>
										{#if settings.folder_presets.length === 0}
											<p
												class="rounded-lg border border-border bg-muted/30 px-3 py-2.5 text-xs leading-4 text-muted-foreground"
											>
												No presets saved yet. Add favorite paths like Downloads, Archives, or NAS.
											</p>
										{:else}
											<div class="grid gap-2">
												{#each settings.folder_presets as preset, index (index)}
													<div
														class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 rounded-lg border border-border bg-muted/20 p-2 sm:grid-cols-[8.5rem_minmax(0,1fr)_auto] sm:border-0 sm:bg-transparent sm:p-0"
													>
														<Input
															bind:value={preset.name}
															disabled={saving}
															maxlength={64}
															autocomplete="off"
															placeholder="Downloads"
															aria-label={`Preset ${index + 1} name`}
															class="h-8 text-[13px]"
														/>
														<div class="col-span-2 flex min-w-0 items-center gap-1.5 sm:col-span-1">
															<Input
																bind:value={preset.path}
																disabled={saving}
																maxlength={1024}
																autocomplete="off"
																spellcheck="false"
																placeholder="/Volumes/Media/Downloads"
																aria-label={`Preset ${index + 1} path`}
																class="h-8 min-w-0 flex-1 font-mono text-[13px]"
															/>
															<Button
																type="button"
																variant="outline"
																size="icon-sm"
																disabled={saving}
																onclick={() => browseForPreset(index)}
																aria-label={`Browse folder for preset ${preset.name.trim() || index + 1}`}
																title="Browse server folders"
																class="size-8 shrink-0"
															>
																<FolderOpen class="size-3.5" />
															</Button>
														</div>
														<Button
															type="button"
															variant="ghost"
															size="icon-sm"
															disabled={saving}
															onclick={() => removePreset(index)}
															aria-label={`Remove preset ${preset.name.trim() || index + 1}`}
															title="Remove preset"
															class="col-start-2 row-start-1 size-8 shrink-0 text-muted-foreground hover:text-destructive sm:col-start-auto sm:row-start-auto"
														>
															<Trash class="size-3.5" />
														</Button>
													</div>
												{/each}
											</div>
										{/if}
									</div>
								</section>
								<section
									class="grid gap-4 border-t border-border pt-5"
									aria-labelledby="settings-webhooks-heading"
								>
									<h4
										id="settings-webhooks-heading"
										class="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground"
									>
										Webhooks
									</h4>
									<div class="grid gap-5">
										<div class="grid gap-1.5">
											<label for="webhook-url" class="text-[13px] leading-none font-medium">
												Completion webhook
											</label>
											<div class="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
												<Input
													id="webhook-url"
													bind:value={settings.webhook_url}
													disabled={saving}
													type="url"
													placeholder="https://ntfy.example.com/downloads"
													autocomplete="off"
													class="h-8 font-mono text-[13px]"
												/>
												<Button
													variant="outline"
													size="sm"
													class="h-8"
													disabled={testingWebhook || !settings.webhook_url}
													onclick={testWebhook}
												>
													{#if testingWebhook}
														<span class="sm:hidden">Sending…</span>
														<span class="hidden sm:inline">Testing…</span>
													{:else}
														<span class="sm:hidden">Send test</span>
														<span class="hidden sm:inline">Test</span>
													{/if}
												</Button>
											</div>
											<p class="text-xs leading-4 text-muted-foreground">
												POSTs when a download completes
											</p>
										</div>
										<div class="grid gap-2">
											<label for="webhook-token" class="text-[13px] leading-none font-medium">
												Webhook bearer token
											</label>
											<Input
												id="webhook-token"
												type="password"
												bind:value={webhookToken}
												disabled={saving}
												placeholder={settings.webhook_token_set
													? 'Leave blank to keep current'
													: 'Optional'}
												autocomplete="new-password"
												class="h-8 font-mono text-[13px]"
											/>
										</div>
										<fieldset class="grid gap-2">
											<legend class="pb-2 text-[13px] leading-none font-medium">
												Notify me about
											</legend>
											<div class="grid gap-2 rounded-lg border border-border bg-muted/30 p-3">
												{#each webhookEventOptions as [event, label]}
													{const checked = $derived(settings.webhook_events.includes(event))}
													<button
														type="button"
														role="checkbox"
														aria-checked={checked}
														disabled={saving}
														onclick={() => {
															const events = new Set(settings.webhook_events);
															if (checked) events.delete(event);
															else events.add(event);
															settings.webhook_events = [...events];
														}}
														class="flex cursor-pointer items-center gap-2 text-left text-[13px] disabled:cursor-not-allowed disabled:opacity-50"
													>
														<Checkbox
															{checked}
															tabindex={-1}
															class="pointer-events-none"
															aria-hidden="true"
														/>
														{label}
													</button>
												{/each}
											</div>
										</fieldset>
									</div>
								</section>
								<section
									class="grid gap-4 border-t border-border pt-5"
									aria-labelledby="settings-discovery-heading"
								>
									<h4
										id="settings-discovery-heading"
										class="text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground"
									>
										Discovery
									</h4>
									<fieldset class="grid gap-2">
										<legend class="sr-only">Discovery providers</legend>
										<div class="grid gap-5">
											<div class="grid gap-2">
												<label for="prowlarr-url" class="text-[13px] leading-none font-medium">
													Prowlarr URL
												</label>
												<Input
													id="prowlarr-url"
													bind:value={settings.prowlarr_url}
													disabled={saving}
													type="url"
													placeholder="http://localhost:9696"
													autocomplete="off"
													class="h-8 font-mono text-[13px]"
												/>
											</div>
											<div class="grid gap-2">
												<label for="prowlarr-key" class="text-[13px] leading-none font-medium">
													Prowlarr API key
												</label>
												<Input
													id="prowlarr-key"
													type="password"
													bind:value={prowlarrApiKey}
													disabled={saving}
													placeholder={settings.prowlarr_api_key_set
														? 'Leave blank to keep current'
														: 'Optional'}
													autocomplete="new-password"
													class="h-8 font-mono text-[13px]"
												/>
											</div>
											<div class="grid gap-2">
												<label for="prowlarr-limit" class="text-[13px] leading-none font-medium">
													Prowlarr result limit
												</label>
												<Input
													id="prowlarr-limit"
													type="number"
													min="1"
													max="500"
													inputmode="numeric"
													bind:value={settings.prowlarr_result_limit}
													disabled={saving}
													class="h-8 w-24 tabular-nums"
												/>
											</div>
											<div class="grid gap-2">
												<label for="torrentio-url" class="text-[13px] leading-none font-medium">
													Torrentio URL
												</label>
												<Input
													id="torrentio-url"
													bind:value={settings.torrentio_url}
													disabled={saving}
													type="url"
													placeholder="https://torrentio.strem.fun"
													autocomplete="off"
													class="h-8 font-mono text-[13px]"
												/>
											</div>
											<div class="grid gap-2">
												<label for="torrentio-filter" class="text-[13px] leading-none font-medium">
													Torrentio filter
												</label>
												<Input
													id="torrentio-filter"
													bind:value={settings.torrentio_filter}
													disabled={saving}
													placeholder="sort=qualitysize|…"
													autocomplete="off"
													class="h-8 font-mono text-[13px]"
												/>
												<p class="text-xs leading-4 text-muted-foreground">
													{settings.torrentio_credentials_set
														? 'A provider key is configured, hidden here, and applied on the server.'
														: 'This field shows the current filter. No provider key is configured in it.'}
												</p>
											</div>
										</div>
									</fieldset>
								</section>
							</div>
						</form>
					</div>
				{/if}
			</div>

			<div class="flex min-h-12 items-center gap-3 border-t border-border bg-muted/30 px-4 py-3">
				<div class="min-w-0 flex-1">
					{#if settingsMessage}
						<p
							class="flex items-center gap-1.5 text-xs leading-4 {settingsMessage.type === 'success'
								? 'text-success'
								: 'text-destructive'}"
							role={settingsMessage.type === 'error' ? 'alert' : 'status'}
							aria-live={settingsMessage.type === 'error' ? 'assertive' : 'polite'}
						>
							{#if settingsMessage.type === 'success'}
								<Check class="size-3.5 shrink-0" />
							{:else}
								<WarningCircle class="size-3.5 shrink-0" />
							{/if}
							<span class="truncate">{settingsMessage.text}</span>
						</p>
					{/if}
				</div>
				<div class="flex shrink-0 items-center gap-2">
					<Button variant="outline" size="sm" class="h-8" onclick={requestSettingsClose}>
						Cancel
					</Button>
					<Button
						type="submit"
						form="settings-form"
						size="sm"
						class="h-8 min-w-28"
						disabled={saving || settingsLoading || !!settingsLoadError || !settingsDirty}
					>
						{#if saving}<CircleNotch class="size-3.5 animate-spin" /> Saving…{:else}
							Save changes
						{/if}
					</Button>
				</div>
			</div>
		{/if}
	</Dialog.Content>
</Dialog.Root>

<FolderBrowserDialog
	bind:open={folderBrowserOpen}
	initialPath={folderBrowserInitialPath}
	title="Choose preset folder"
	description="Navigate to a server folder to save as a one-click destination preset."
	showPresets={false}
	onSelect={handleFolderBrowserSelect}
/>
