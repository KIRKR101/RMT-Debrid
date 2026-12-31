<script lang="ts" module>
	import type { Account } from './settings-dialog.svelte';

	let cachedAccount: Account | null = null;
</script>

<script lang="ts">
	import { onMount } from 'svelte';
	import { HardDrives, Gear, List, SignOut } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import * as DropdownMenu from '$lib/components/ui/dropdown-menu';
	import * as Tooltip from '$lib/components/ui/tooltip';
	import { formatDateShort } from '$lib/format';
	import SiteNav from '$lib/components/site-nav.svelte';
	import StorageDialog from '$lib/components/storage-dialog.svelte';
	import SettingsDialog from '$lib/components/settings-dialog.svelte';

	let { onLogout }: { onLogout: () => void } = $props();

	// Seed from the module-level cache so switching pages doesn't flicker
	// through an empty account state; refreshed in the background on mount.
	let account = $state<Account | null>(cachedAccount);
	let accountError = $state('');
	let settingsDialogOpen = $state(false);
	let storageDialogOpen = $state(false);

	async function request(path: string, init: RequestInit = {}) {
		const response = await fetch(path, init);
		const data = await response.json().catch(() => ({}));
		if (!response.ok) {
			if (response.status === 401) onLogout();
			throw new Error(data.detail || 'Request failed');
		}
		return data;
	}

	async function logout() {
		await request('/api/auth/logout', { method: 'POST' }).catch(() => undefined);
		onLogout();
	}

	async function fetchAccount() {
		try {
			const data = await request('/api/account/info');
			if (!data.user || typeof data.user.username !== 'string')
				throw new Error('Invalid account response');
			cachedAccount = data.user;
			account = data.user;
			accountError = '';
		} catch {
			// Keep the cached profile instead of flickering to an error state.
			if (!cachedAccount) {
				account = null;
				accountError = 'Account unavailable';
			}
		}
	}

	onMount(() => {
		fetchAccount();
		const timer = setInterval(fetchAccount, 300000);
		return () => clearInterval(timer);
	});
</script>

<Tooltip.Provider>
	<header class="sticky top-0 z-40 border-b border-border bg-background">
		<div
			class="mx-auto flex h-14 w-full max-w-6xl items-center justify-between gap-3 px-4 sm:gap-5 sm:px-8"
		>
			<div class="flex min-w-0 flex-1 items-center gap-1 sm:gap-2">
				<a href="/" class="flex shrink-0 items-center no-underline" aria-label="RMT-Debrid home">
					<span class="text-xs font-medium tracking-normal text-muted-foreground">RMT-Debrid</span>
				</a>
				<span class="mx-1 hidden h-4 w-px bg-border sm:block" aria-hidden="true"></span>
				<SiteNav />
			</div>

			<div class="hidden shrink-0 items-center gap-0.5 sm:gap-1.5 min-[640px]:flex">
				{#if account}
					<DropdownMenu.Root>
						<DropdownMenu.Trigger
							class="flex h-8 cursor-pointer items-center gap-1.5 rounded-[min(var(--radius-md),10px)] px-1.5 py-1 text-left transition hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground max-[419px]:hidden sm:px-2 dark:hover:bg-muted/50"
							aria-label="Open account menu"
						>
							<span class="hidden text-right leading-tight lg:block">
								<span class="block text-xs font-semibold text-foreground capitalize"
									>{account.type}</span
								>
								<span class="mt-0.5 block text-[11px] tabular-nums text-muted-foreground"
									>expires {formatDateShort(account.expiration)}</span
								>
							</span>
							<span
								class="grid size-7 place-items-center rounded-sm border border-border bg-muted font-mono text-[10px] font-semibold text-foreground"
								title={account.username}
							>
								{account.username.slice(0, 2).toUpperCase()}
							</span>
						</DropdownMenu.Trigger>
						<DropdownMenu.Content align="end" class="min-w-44">
							<DropdownMenu.Label class="font-mono text-[11px] text-muted-foreground"
								>{account.username}</DropdownMenu.Label
							>
							<DropdownMenu.Separator />
							<DropdownMenu.Item onclick={logout}
								><SignOut class="size-3.5" />Sign out</DropdownMenu.Item
							>
						</DropdownMenu.Content>
					</DropdownMenu.Root>
				{:else if accountError}
					<span class="hidden text-xs text-muted-foreground sm:block">{accountError}</span>
				{/if}
				<Tooltip.Root>
					<Tooltip.Trigger>
						{#snippet child({ props })}
							<Button
								{...props}
								variant="ghost"
								size="icon-sm"
								aria-label="Open storage diagnostics"
								onclick={() => (storageDialogOpen = true)}
								class="size-7 text-muted-foreground max-[359px]:hidden"
							>
								<HardDrives class="size-3.5" />
							</Button>
						{/snippet}
					</Tooltip.Trigger>
					<Tooltip.Content>Storage</Tooltip.Content>
				</Tooltip.Root>
				<Tooltip.Root>
					<Tooltip.Trigger>
						{#snippet child({ props })}
							<Button
								{...props}
								variant="ghost"
								size="icon-sm"
								aria-label="Open settings"
								onclick={() => (settingsDialogOpen = true)}
								class="size-7 text-muted-foreground"
							>
								<Gear class="size-3.5" />
							</Button>
						{/snippet}
					</Tooltip.Trigger>
					<Tooltip.Content>Settings</Tooltip.Content>
				</Tooltip.Root>
			</div>
			<div class="min-[640px]:hidden">
				<DropdownMenu.Root>
					<DropdownMenu.Trigger
						class="grid size-9 place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground aria-expanded:bg-muted"
						aria-label="Open account and app menu"
					>
						<List class="size-4" />
					</DropdownMenu.Trigger>
					<DropdownMenu.Content align="end" class="min-w-48">
						<DropdownMenu.Label class="font-mono text-[11px] text-muted-foreground"
							>{account?.username ?? 'RMT-Debrid'}</DropdownMenu.Label
						>
						<DropdownMenu.Separator />
						<DropdownMenu.Item onclick={() => (storageDialogOpen = true)}
							><HardDrives class="size-3.5" />Storage</DropdownMenu.Item
						>
						<DropdownMenu.Item onclick={() => (settingsDialogOpen = true)}
							><Gear class="size-3.5" />Settings</DropdownMenu.Item
						>
						<DropdownMenu.Separator />
						<DropdownMenu.Item onclick={logout}
							><SignOut class="size-3.5" />Sign out</DropdownMenu.Item
						>
					</DropdownMenu.Content>
				</DropdownMenu.Root>
			</div>
		</div>
	</header>
</Tooltip.Provider>

<StorageDialog bind:open={storageDialogOpen} onUnauthorized={onLogout} />
<SettingsDialog
	bind:open={settingsDialogOpen}
	{account}
	{accountError}
	onUnauthorized={onLogout}
	onSaved={fetchAccount}
/>
