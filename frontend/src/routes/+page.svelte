<script lang="ts">
	import { onMount } from 'svelte';
	import AddDownload from '$lib/components/download-manager/add-download.svelte';
	import DownloadQueue from '$lib/components/download-manager/download-queue.svelte';
	import SetupScreen from '$lib/components/download-manager/setup-screen.svelte';
	import LoginScreen from '$lib/components/download-manager/login-screen.svelte';
	import DownloadDialogs from '$lib/components/download-manager/download-dialogs.svelte';
	import { CircleNotch } from 'phosphor-svelte';
	import * as Tooltip from '$lib/components/ui/tooltip';
	import { pathLabel } from '$lib/format';
	import { formatSize } from '$lib/components/download-manager/size-format';
	import { toast } from 'svelte-sonner';
	import SiteHeader from '$lib/components/site-header.svelte';

	import type { Download, FileEntry } from '$lib/components/download-manager/types';

	let downloads = $state<Record<string, Download>>({});

	let link = $state('');
	let downloadFolder = $state('');
	let formMessage = $state('');

	let adding = $state(false);
	let clearingCompleted = $state(false);
	let bulkBusy = $state(false);
	let initialLoading = $state(true);
	let cancelDialogOpen = $state(false);
	let pendingCancelId = $state<string | null>(null);
	let clearCompletedDialogOpen = $state(false);
	let actionInFlight = $state<string | null>(null);
	let authenticated = $state(false);
	let authChecked = $state(false);
	let password = $state('');
	let showPassword = $state(false);
	let capsLockOn = $state(false);
	let loginError = $state('');
	let loggingIn = $state(false);
	let selectionDialogOpen = $state(false);
	let selectionDownload = $state<Download | null>(null);
	let selectionDismissedId = $state<string | null>(null);
	let selectedFileIds = $state<number[]>([]);
	let loadingSelection = $state(false);
	let submittingSelection = $state(false);
	let deleteDialogOpen = $state(false);
	let pendingDeleteId = $state<string | null>(null);
	let deleteLocalFiles = $state(false);
	let copiedLinkId = $state<string | null>(null);
	let copiedPathId = $state<string | null>(null);
	let setupRequired = $state(false);
	let setupChecked = $state(false);
	let setupKey = $state('');
	let setupFolder = $state('');
	let setupDefaultFolder = $state('');
	let setupConcurrent = $state(3);
	let setupPassword = $state('');
	let setupProwlarrUrl = $state('');
	let setupProwlarrKey = $state('');
	let setupTorrentioUrl = $state('https://torrentio.strem.fun');
	let setupTorrentioFilter = $state('');
	let setupWebhookUrl = $state('');
	let setupError = $state('');
	let setupSaving = $state(false);

	type RdCheckResult =
		| { state: 'loading' }
		| { state: 'ok'; username: string; accountType: string; expiration: string }
		| { state: 'error'; message: string };
	let rdCheck = $state<RdCheckResult | null>(null);
	let webhookTesting = $state(false);
	let webhookTest = $state<{ ok: boolean; message: string } | null>(null);

	const torrentioSorts = [
		{ value: 'qualitysize', label: 'Best quality first, then biggest file' },
		{ value: 'quality', label: 'Best quality first, then most seeders' },
		{ value: 'seeders', label: 'Most seeders first' },
		{ value: 'size', label: 'Biggest file first' }
	] as const;
	const torrentioExcludes = [
		{ value: 'cam', label: 'CAM', hint: 'Audience recordings' },
		{ value: 'scr', label: 'Screener', hint: 'Unfinished preview copies' },
		{ value: 'threed', label: '3D', hint: 'Stereoscopic releases' },
		{ value: 'unknown', label: 'Unknown', hint: 'No quality tagged' },
		{ value: 'other', label: 'Other rips', hint: 'DVD, HD and unclassified rips' },
		{ value: '480p', label: '480p', hint: 'Low-resolution files' }
	] as const;
	let builderSort = $state<string>('qualitysize');
	let builderExcludes = $state<string[]>(['cam', 'scr', 'threed', 'unknown', 'other']);
	let builderUseRdKey = $state(true);
	const builderPreview = $derived(
		[
			`sort=${builderSort}`,
			...(builderExcludes.length ? [`qualityfilter=${[...builderExcludes].sort().join(',')}`] : []),
			...(builderUseRdKey && setupKey.trim() ? [`realdebrid=${setupKey.trim()}`] : [])
		].join('|')
	);

	function toggleBuilderExclude(value: string) {
		builderExcludes = builderExcludes.includes(value)
			? builderExcludes.filter((item) => item !== value)
			: [...builderExcludes, value];
	}

	$effect(() => {
		setupTorrentioFilter = builderPreview;
	});

	async function checkRdKey() {
		if (!setupKey.trim() || rdCheck?.state === 'loading') return;
		rdCheck = { state: 'loading' };
		try {
			const data = await request('/api/setup/check-rd', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ rd_api_key: setupKey.trim() })
			});
			rdCheck = {
				state: 'ok',
				username: typeof data.username === 'string' ? data.username : 'Unknown account',
				accountType: typeof data.type === 'string' ? data.type : '',
				expiration: typeof data.expiration === 'string' ? data.expiration : ''
			};
		} catch (error) {
			rdCheck = {
				state: 'error',
				message: error instanceof Error ? error.message : 'Key check failed'
			};
		}
	}

	async function testSetupWebhook() {
		if (!setupWebhookUrl.trim() || webhookTesting) return;
		webhookTesting = true;
		webhookTest = null;
		try {
			await request('/api/setup/test-webhook', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ url: setupWebhookUrl.trim() })
			});
			webhookTest = { ok: true, message: 'Test delivered — check your receiver' };
		} catch (error) {
			webhookTest = {
				ok: false,
				message: error instanceof Error ? error.message : 'Webhook test failed'
			};
		} finally {
			webhookTesting = false;
		}
	}

	let socket: WebSocket | null = null;
	let reconnectAttempts = 0;
	let socketConnected = $state(false);

	const orderedDownloads = $derived(
		Object.values(downloads).sort((a, b) => (b.added_time ?? 0) - (a.added_time ?? 0))
	);
	const activeDownloads = $derived(orderedDownloads.filter((d) => isActive(d.status)).length);
	const completedDownloads = $derived(
		orderedDownloads.filter((d) => d.status === 'completed').length
	);
	const failedDownloads = $derived(
		orderedDownloads.filter((d) => d.status === 'failed' || d.status === 'rd_error').length
	);

	const linkType = $derived(classifyLink(link));
	const canAdd = $derived(linkType === 'magnet' || linkType === 'direct');

	function showError(message: string) {
		toast.error(message);
	}

	function showSuccess(message: string) {
		toast.success(message);
	}

	function classifyLink(value: string) {
		const trimmed = value.trim();
		if (!trimmed) return 'empty' as const;
		if (/^magnet:\?/i.test(trimmed)) return 'magnet' as const;
		if (/^https?:\/\/.+/i.test(trimmed)) return 'direct' as const;
		return 'invalid' as const;
	}

	function isActive(status: string) {
		return !['completed', 'added_to_rd', 'failed', 'cancelled', 'rd_error'].includes(status);
	}

	async function request(path: string, init: RequestInit = {}) {
		const response = await fetch(path, init);
		const data = await response.json().catch(() => ({}));
		if (!response.ok) {
			if (response.status === 401) authenticated = false;
			throw new Error(data.detail || 'Request failed');
		}
		return data;
	}

	async function login() {
		if (!password || loggingIn) return;
		loggingIn = true;
		loginError = '';
		try {
			await request('/api/auth/login', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ password })
			});
			authenticated = true;
			password = '';
			connectWebSocket();
		} catch (error) {
			const raw = error instanceof Error ? error.message : 'Login failed';
			loginError = raw === 'Invalid password' ? 'Incorrect password. Try again.' : raw;
		} finally {
			loggingIn = false;
		}
	}

	function handleLogout() {
		socket?.close();
		authenticated = false;
	}

	function handlePasswordKey(event: KeyboardEvent) {
		capsLockOn = event.getModifierState?.('CapsLock') ?? false;
	}

	function handlePasswordPointer(event: MouseEvent) {
		capsLockOn = event.getModifierState?.('CapsLock') ?? false;
	}

	function handlePasswordFocus(event: FocusEvent) {
		// Focus events don't expose modifier state in most browsers, but try
		// anyway — the click and key handlers cover the rest.
		const query = (event as unknown as Partial<KeyboardEvent>).getModifierState;
		if (typeof query === 'function') {
			try {
				capsLockOn = query.call(event, 'CapsLock');
			} catch {
				// Ignore; state stays as-is until a key or pointer event arrives.
			}
		}
	}

	function connectWebSocket() {
		if (!authenticated) return;
		const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
		socket = new WebSocket(`${protocol}//${location.host}/ws`);

		socket.onopen = () => {
			reconnectAttempts = 0;
			socketConnected = true;
		};
		socket.onmessage = (event) => {
			const data = JSON.parse(event.data);
			if (data.type === 'full_state') {
				downloads = data.downloads;
				initialLoading = false;
				const pendingSelection = (Object.values(data.downloads) as Download[]).find(
					(download) => download.status === 'selecting_files'
				);
				if (
					pendingSelection &&
					!selectionDialogOpen &&
					selectionDismissedId !== pendingSelection.id
				)
					void openSelection(pendingSelection);
			}
			if (data.type === 'update') {
				downloads[data.download.id] = data.download;
				if (data.download.status !== 'selecting_files' && selectionDismissedId === data.download.id)
					selectionDismissedId = null;
				if (
					data.download.status === 'selecting_files' &&
					!selectionDialogOpen &&
					selectionDismissedId !== data.download.id
				)
					void openSelection(data.download);
			}
		};
		socket.onclose = () => {
			socket = null;
			socketConnected = false;
			if (reconnectAttempts < 10) {
				reconnectAttempts += 1;
				setTimeout(connectWebSocket, Math.min(1000 * 2 ** reconnectAttempts, 30000));
			} else {
				showError('Disconnected. Refresh the page to reconnect.');
			}
		};
	}

	async function addDownload() {
		if (!canAdd || adding) return;
		adding = true;
		formMessage = '';
		try {
			const body = new FormData();
			body.append('link', link.trim());
			if (downloadFolder.trim()) body.append('download_folder', downloadFolder.trim());
			await request('/api/download', { method: 'POST', body });
			link = '';
			downloadFolder = '';
		} catch (error) {
			formMessage = error instanceof Error ? error.message : 'Failed to add download';
		} finally {
			adding = false;
		}
	}

	async function openSelection(download: Download) {
		selectionDownload = download;
		selectionDismissedId = null;
		selectionDialogOpen = true;
		loadingSelection = true;
		try {
			const data = await request(`/api/download/${download.id}/files`);
			selectionDownload = { ...download, files: data.files ?? [] };
			selectedFileIds = (data.files ?? [])
				.filter((file: FileEntry) => file.selected)
				.map((file: FileEntry) => file.id)
				.filter((id: number | undefined): id is number => id != null);
		} catch (error) {
			showError(error instanceof Error ? error.message : 'Could not load torrent files');
			selectionDialogOpen = false;
		} finally {
			loadingSelection = false;
		}
	}

	function dismissSelection() {
		selectionDismissedId = selectionDownload?.id ?? null;
		selectionDialogOpen = false;
	}

	function toggleFile(id?: number) {
		if (id == null) return;
		selectedFileIds = selectedFileIds.includes(id)
			? selectedFileIds.filter((value) => value !== id)
			: [...selectedFileIds, id];
	}

	async function submitSelection() {
		if (!selectionDownload || !selectedFileIds.length || submittingSelection) return;
		submittingSelection = true;
		try {
			await request(`/api/download/${selectionDownload.id}/files`, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ file_ids: selectedFileIds })
			});
			selectionDownload = { ...selectionDownload, status: 'starting' };
			selectionDialogOpen = false;
			showSuccess('Torrent selection saved.');
		} catch (error) {
			showError(error instanceof Error ? error.message : 'Could not select files');
		} finally {
			submittingSelection = false;
		}
	}

	async function pasteLink() {
		try {
			const text = await navigator.clipboard.readText();
			if (text) {
				link = text.trim();
				formMessage = '';
			}
		} catch {
			formMessage = 'Clipboard access is unavailable.';
		}
	}

	async function copyOriginalLink(download: Download) {
		if (!download.original_link) {
			showError('No link available for this download.');
			return;
		}
		try {
			await navigator.clipboard.writeText(download.original_link);
		} catch {
			const textarea = document.createElement('textarea');
			textarea.value = download.original_link;
			textarea.style.position = 'fixed';
			textarea.style.opacity = '0';
			document.body.appendChild(textarea);
			textarea.select();
			try {
				document.execCommand('copy');
			} catch {
				textarea.remove();
				showError('Could not copy link.');
				return;
			}
			textarea.remove();
		}
		copiedLinkId = download.id;
		showSuccess(download.type === 'magnet' ? 'Magnet link copied.' : 'Download link copied.');
		setTimeout(() => {
			if (copiedLinkId === download.id) copiedLinkId = null;
		}, 1500);
	}

	async function copySavePath(download: Download) {
		if (!download.output_path) {
			showError('No save path for this download.');
			return;
		}
		try {
			await navigator.clipboard.writeText(pathLabel(download.output_path));
			copiedPathId = download.id;
			showSuccess('Save path copied.');
			setTimeout(() => {
				if (copiedPathId === download.id) copiedPathId = null;
			}, 1500);
		} catch {
			showError('Could not copy save path.');
		}
	}

	function clearLink() {
		link = '';
		formMessage = '';
	}

	async function downloadAction(id: string, action: 'pause' | 'resume' | 'cancel') {
		if (actionInFlight) return;
		actionInFlight = `${id}:${action}`;
		try {
			await request(`/api/download/${id}/${action}`, { method: 'POST' });
			showSuccess(
				action === 'pause'
					? 'Download paused.'
					: action === 'resume'
						? 'Download resumed.'
						: 'Download cancelled.'
			);
		} catch (error) {
			showError(error instanceof Error ? error.message : 'Action failed');
		} finally {
			actionInFlight = null;
		}
	}

	function fileName(file: FileEntry) {
		return (file.name ?? 'Unnamed file').split('/').pop() ?? 'Unnamed file';
	}

	function fileSize(file: FileEntry) {
		return file.size && file.size > 0 ? formatSize(file.size) : 'Size unknown';
	}

	async function clearDownload(id: string, deleteLocal = false) {
		try {
			const data = await request(`/api/download/${id}${deleteLocal ? '?delete_local=true' : ''}`, {
				method: 'DELETE'
			});
			delete downloads[id];
			if (data.warnings?.length) showError(data.warnings.join(' '));
		} catch (error) {
			showError(error instanceof Error ? error.message : 'Delete failed');
		}
	}

	function requestDelete(id: string) {
		pendingDeleteId = id;
		deleteLocalFiles = false;
		deleteDialogOpen = true;
	}

	async function confirmDelete() {
		if (!pendingDeleteId) return;
		await clearDownload(pendingDeleteId, deleteLocalFiles);
		deleteDialogOpen = false;
		pendingDeleteId = null;
	}

	async function clearCompleted() {
		const targets = orderedDownloads.filter((d) => d.status === 'completed');
		if (!targets.length) return;
		clearingCompleted = true;
		await Promise.all(targets.map((d) => clearDownload(d.id)));
		clearingCompleted = false;
	}

	async function bulkAction(action: 'pause' | 'resume' | 'cancel' | 'retry') {
		if (bulkBusy) return;
		bulkBusy = true;
		try {
			await request('/api/downloads/bulk-action', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ action })
			});
			showSuccess(
				action === 'pause'
					? 'Pausing all active downloads.'
					: action === 'resume'
						? 'Resuming downloads.'
						: action === 'retry'
							? 'Retrying failed downloads.'
							: 'Cancelling downloads.'
			);
		} catch (error) {
			showError(error instanceof Error ? error.message : 'Bulk action failed');
		} finally {
			bulkBusy = false;
		}
	}

	async function confirmClearCompleted() {
		clearCompletedDialogOpen = false;
		await clearCompleted();
	}

	function requestCancel(id: string) {
		pendingCancelId = id;
		cancelDialogOpen = true;
	}

	async function confirmCancel() {
		if (!pendingCancelId) return;
		await downloadAction(pendingCancelId, 'cancel');
		cancelDialogOpen = false;
		pendingCancelId = null;
	}

	async function submitSetup() {
		if (!setupKey.trim() || setupSaving) return;
		setupSaving = true;
		setupError = '';
		const optional = (value: string) => (value.trim() ? value.trim() : undefined);
		try {
			const data = await request('/api/setup', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					rd_api_key: setupKey.trim(),
					download_folder: optional(setupFolder),
					max_concurrent_downloads: Number(setupConcurrent) || undefined,
					app_password: optional(setupPassword),
					webhook_url: optional(setupWebhookUrl),
					prowlarr_url: optional(setupProwlarrUrl),
					prowlarr_api_key: optional(setupProwlarrKey),
					torrentio_url: optional(setupTorrentioUrl),
					torrentio_filter: optional(setupTorrentioFilter)
				})
			});
			setupRequired = false;
			setupKey = '';
			setupPassword = '';
			showSuccess('Setup complete.');
			// A password may now protect the UI — re-check the session.
			try {
				const session = await request('/api/auth/session');
				authenticated = session.authenticated;
				if (authenticated) connectWebSocket();
			} catch {
				authenticated = false;
			}
			return data;
		} catch (error) {
			setupError = error instanceof Error ? error.message : 'Setup failed';
		} finally {
			setupSaving = false;
		}
	}

	async function pasteSetupKey() {
		try {
			const text = await navigator.clipboard.readText();
			if (text) {
				setupKey = text.trim();
				setupError = '';
				await checkRdKey();
			}
		} catch {
			setupError = 'Clipboard access is unavailable.';
		}
	}

	onMount(() => {
		request('/api/setup/status')
			.then((data) => {
				setupRequired = data.setup_required === true;
				setupDefaultFolder =
					typeof data.default_download_folder === 'string' ? data.default_download_folder : '';
				if (setupDefaultFolder) setupFolder = setupDefaultFolder;
				if (typeof data.default_max_concurrent_downloads === 'number') {
					setupConcurrent = data.default_max_concurrent_downloads;
				}
			})
			.catch(() => {})
			.finally(() => {
				setupChecked = true;
			});
		request('/api/auth/session')
			.then((data) => {
				authenticated = data.authenticated;
				authChecked = true;
				if (authenticated) {
					connectWebSocket();
				}
			})
			.catch(() => {
				authChecked = true;
				loginError = 'Unable to contact the server.';
			});
		return () => {
			socket?.close();
		};
	});
</script>

<svelte:head>
	<title>RMT-Debrid</title>
	<meta name="description" content="Real-Debrid download manager." />
</svelte:head>

{#if !authChecked || !setupChecked}
	<main class="grid min-h-dvh place-items-center bg-background px-4 text-foreground">
		<CircleNotch class="size-5 animate-spin text-muted-foreground" aria-label="Loading" />
	</main>
{:else if setupRequired}
	<SetupScreen
		bind:setupKey
		bind:setupFolder
		bind:setupConcurrent
		bind:setupPassword
		bind:setupProwlarrUrl
		bind:setupProwlarrKey
		bind:setupTorrentioUrl
		bind:setupTorrentioFilter
		bind:setupWebhookUrl
		bind:setupError
		bind:rdCheck
		bind:builderSort
		bind:builderUseRdKey
		{setupDefaultFolder}
		{setupSaving}
		{webhookTesting}
		{webhookTest}
		{builderExcludes}
		{builderPreview}
		{torrentioSorts}
		{torrentioExcludes}
		{submitSetup}
		{checkRdKey}
		{pasteSetupKey}
		{testSetupWebhook}
		{toggleBuilderExclude}
	/>
{:else if authChecked && authenticated}
	<Tooltip.Provider>
		<main class="min-h-dvh bg-background text-foreground">
			<SiteHeader onLogout={handleLogout} />

			<div class="page-shell">
				<div class="page-heading">
					<div>
						<h1 class="text-[22px] leading-7 font-semibold tracking-tight text-foreground">
							Downloads
						</h1>
						<p class="mt-1 font-mono text-xs tabular-nums text-muted-foreground">
							{#if orderedDownloads.length}
								{activeDownloads} active / {completedDownloads} done{#if failedDownloads}{' / '}{failedDownloads}
									failed{/if}
							{:else}
								Paste a magnet or direct link to start.
							{/if}
						</p>
					</div>
				</div>

				<AddDownload
					bind:link
					bind:downloadFolder
					{formMessage}
					{linkType}
					{canAdd}
					{adding}
					{addDownload}
					{pasteLink}
					{clearLink}
				/>

				<DownloadQueue
					bind:clearCompletedDialogOpen
					{orderedDownloads}
					{activeDownloads}
					{completedDownloads}
					{failedDownloads}
					{initialLoading}
					{clearingCompleted}
					{bulkBusy}
					{copiedLinkId}
					{copiedPathId}
					{actionInFlight}
					{isActive}
					{bulkAction}
					{copyOriginalLink}
					{copySavePath}
					{downloadAction}
					{requestDelete}
					{openSelection}
					{requestCancel}
					{fileName}
					{fileSize}
				/>
			</div>
		</main>
		<DownloadDialogs
			bind:clearCompletedDialogOpen
			bind:cancelDialogOpen
			bind:selectionDialogOpen
			bind:deleteDialogOpen
			bind:deleteLocalFiles
			{selectionDownload}
			bind:selectedFileIds
			{loadingSelection}
			{submittingSelection}
			{confirmClearCompleted}
			{confirmCancel}
			{toggleFile}
			{fileName}
			{fileSize}
			{dismissSelection}
			{submitSelection}
			{confirmDelete}
		/>
	</Tooltip.Provider>
{:else if authChecked}
	<LoginScreen
		bind:password
		bind:showPassword
		bind:capsLockOn
		bind:loginError
		{loggingIn}
		{login}
		{handlePasswordKey}
		{handlePasswordPointer}
		{handlePasswordFocus}
	/>
{/if}
