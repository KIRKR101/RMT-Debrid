<script lang="ts">
	import { WarningCircle, Clipboard, CircleNotch, Check, CaretRight } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import { Input } from '$lib/components/ui/input';
	import * as Select from '$lib/components/ui/select';
	import { Checkbox } from '$lib/components/ui/checkbox';
	import FolderPicker from '$lib/components/folder-picker.svelte';
	let {
		setupKey = $bindable(),
		setupFolder = $bindable(),
		setupConcurrent = $bindable(),
		setupPassword = $bindable(),
		setupProwlarrUrl = $bindable(),
		setupProwlarrKey = $bindable(),
		setupTorrentioUrl = $bindable(),
		setupTorrentioFilter = $bindable(),
		setupWebhookUrl = $bindable(),
		setupError = $bindable(),
		rdCheck = $bindable(),
		builderSort = $bindable(),
		builderUseRdKey = $bindable(),
		setupDefaultFolder,
		setupSaving,
		webhookTesting,
		webhookTest,
		builderExcludes,
		builderPreview,
		torrentioSorts,
		torrentioExcludes,
		submitSetup,
		checkRdKey,
		pasteSetupKey,
		testSetupWebhook,
		toggleBuilderExclude
	}: {
		setupKey: string;
		setupFolder: string;
		setupConcurrent: number;
		setupPassword: string;
		setupProwlarrUrl: string;
		setupProwlarrKey: string;
		setupTorrentioUrl: string;
		setupTorrentioFilter: string;
		setupWebhookUrl: string;
		setupError: string;
		rdCheck:
			| { state: 'loading' }
			| { state: 'ok'; username: string; accountType: string; expiration: string }
			| { state: 'error'; message: string }
			| null;
		builderSort: string;
		builderUseRdKey: boolean;
		setupDefaultFolder: string;
		setupSaving: boolean;
		webhookTesting: boolean;
		webhookTest: { ok: boolean; message: string } | null;
		builderExcludes: string[];
		builderPreview: string;
		torrentioSorts: readonly { value: string; label: string }[];
		torrentioExcludes: readonly { value: string; label: string; hint: string }[];
		submitSetup: () => void;
		checkRdKey: () => void;
		pasteSetupKey: () => void;
		testSetupWebhook: () => void;
		toggleBuilderExclude: (value: string) => void;
	} = $props();
</script>

<main class="min-h-dvh bg-background text-foreground">
	<div class="mx-auto w-full max-w-3xl px-4 py-10 sm:px-8 sm:py-14">
		<div class="mb-8">
			<h1 class="text-2xl font-semibold tracking-tight text-foreground">Set up RMT-Debrid</h1>
			<p class="mt-1 text-sm text-muted-foreground">
				Connect Real-Debrid and choose where downloads are saved.
			</p>
		</div>
		<form
			class="grid gap-4"
			onsubmit={(event) => {
				event.preventDefault();
				submitSetup();
			}}
		>
			<section
				aria-labelledby="setup-rd-heading"
				class="rounded-lg border border-border bg-card p-5 sm:p-6"
			>
				<div class="flex items-baseline gap-2.5">
					<h2 id="setup-rd-heading" class="text-sm font-semibold tracking-tight">Real-Debrid</h2>
				</div>
				<div class="mt-4 grid gap-1.5">
					<label for="setup-key" class="text-[13px] leading-none font-medium">API key</label>
					<div class="relative">
						<Input
							id="setup-key"
							type="password"
							bind:value={setupKey}
							placeholder="Paste your API key"
							autocomplete="off"
							autofocus
							aria-describedby="setup-key-help"
							aria-invalid={setupError ? 'true' : undefined}
							class={`h-11 border-transparent bg-muted/60 pr-10 font-mono text-[13px] ${setupError ? '!border-destructive/60 !bg-destructive/[0.04]' : ''}`}
							oninput={() => {
								if (setupError) setupError = '';
								rdCheck = null;
							}}
							onblur={checkRdKey}
						/>
						<div class="absolute top-1/2 right-2 flex -translate-y-1/2 items-center gap-0.5">
							<button
								type="button"
								onclick={pasteSetupKey}
								aria-label="Paste from clipboard"
								title="Paste from clipboard"
								class="grid size-7 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
							>
								<Clipboard class="size-4" />
							</button>
						</div>
					</div>
					{#if rdCheck?.state !== 'ok'}
						<p id="setup-key-help" class="text-xs leading-4 text-muted-foreground">
							Get your key from
							<a
								href="https://real-debrid.com/apitoken"
								target="_blank"
								rel="noopener noreferrer"
								class="underline underline-offset-2 hover:text-foreground">Real-Debrid →</a
							>
						</p>
					{/if}
					<div class="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
						{#if rdCheck?.state === 'loading'}
							<p class="flex items-center gap-1.5 text-xs text-muted-foreground" role="status">
								<CircleNotch class="size-3.5 animate-spin" /> Checking…
							</p>
						{:else if rdCheck?.state === 'ok'}
							<p class="flex items-center gap-1.5 text-xs text-foreground" role="status">
								<Check class="size-3.5" aria-hidden="true" />
								<span>Connected as {rdCheck.username}</span>
							</p>
						{:else if rdCheck?.state === 'error'}
							<p class="text-xs text-destructive" role="alert">{rdCheck.message}</p>
						{/if}
					</div>
				</div>
			</section>

			<section
				aria-labelledby="setup-downloads-heading"
				class="rounded-lg border border-border bg-card p-5"
			>
				<div class="flex items-baseline gap-2.5">
					<h2 id="setup-downloads-heading" class="text-sm font-semibold tracking-tight">
						Downloads
					</h2>
				</div>
				<div class="mt-4 grid gap-4 sm:grid-cols-[4fr_1fr]">
					<div class="grid min-w-0 gap-1.5">
						<label for="setup-folder" class="text-[13px] leading-none font-medium"
							>Download folder</label
						>
						<Input
							id="setup-folder"
							bind:value={setupFolder}
							placeholder={setupDefaultFolder || 'Default folder'}
							autocomplete="off"
							spellcheck="false"
							class="h-11 border-transparent bg-muted/60 font-mono text-[13px]"
						/>
					</div>
					<div class="grid content-start gap-1.5">
						<label for="setup-concurrent" class="text-[13px] leading-none font-medium"
							>Concurrent limit</label
						>
						<Input
							id="setup-concurrent"
							type="number"
							min="1"
							max="20"
							inputmode="numeric"
							bind:value={setupConcurrent}
							class="h-10 w-24 border-transparent bg-muted/60 tabular-nums"
						/>
					</div>
				</div>
			</section>

			<details class="group/optional rounded-lg border border-border bg-card">
				<summary
					aria-labelledby="setup-optional-heading"
					class="flex cursor-pointer items-baseline gap-2.5 p-4 [&::-webkit-details-marker]:hidden"
				>
					<CaretRight
						class="size-3.5 shrink-0 self-center text-muted-foreground transition-transform duration-200 group-open/optional:rotate-90"
						aria-hidden="true"
					/>
					<span
						id="setup-optional-heading"
						role="heading"
						aria-level="2"
						class="text-sm font-semibold tracking-tight">Optional settings</span
					>
				</summary>
				<div class="divide-y divide-border border-t border-border">
					<details class="group/option" name="setup-option">
						<summary
							class="flex cursor-pointer items-baseline gap-2.5 px-4 py-3 [&::-webkit-details-marker]:hidden"
						>
							<CaretRight
								class="size-3.5 shrink-0 self-center text-muted-foreground transition-transform duration-200 group-open/option:rotate-90"
								aria-hidden="true"
							/>
							<span class="text-sm font-medium">Password</span>
						</summary>
						<div class="grid gap-1.5 px-4 pb-4">
							<label for="setup-password" class="text-[13px] leading-none font-medium"
								>Password</label
							>
							<Input
								id="setup-password"
								type="password"
								bind:value={setupPassword}
								placeholder="Leave blank for no sign-in"
								autocomplete="new-password"
								class="h-10 border-transparent bg-muted/60 font-mono text-[13px]"
							/>
						</div>
					</details>

					<details class="group/option" name="setup-option">
						<summary
							aria-labelledby="setup-discover-heading"
							class="flex cursor-pointer items-baseline gap-2.5 px-4 py-3 [&::-webkit-details-marker]:hidden"
						>
							<CaretRight
								class="size-3.5 shrink-0 self-center text-muted-foreground transition-transform duration-200 group-open/option:rotate-90"
								aria-hidden="true"
							/>
							<span
								id="setup-discover-heading"
								role="heading"
								aria-level="2"
								class="text-sm font-semibold tracking-tight"
							>
								Discovery
							</span>
						</summary>
						<div class="px-4 pb-4">
							<div class="grid gap-4">
								<div class="grid gap-1.5">
									<label for="setup-prowlarr-url" class="text-[13px] leading-none font-medium"
										>Prowlarr URL</label
									>
									<Input
										id="setup-prowlarr-url"
										bind:value={setupProwlarrUrl}
										type="url"
										placeholder="http://localhost:9696"
										autocomplete="off"
										spellcheck="false"
										class="h-10 border-transparent bg-muted/60 font-mono text-[13px]"
									/>
								</div>
								<div class="grid gap-1.5">
									<label for="setup-prowlarr-key" class="text-[13px] leading-none font-medium"
										>Prowlarr API key</label
									>
									<Input
										id="setup-prowlarr-key"
										bind:value={setupProwlarrKey}
										type="password"
										placeholder="Found in Prowlarr → Settings → General"
										autocomplete="off"
										class="h-10 border-transparent bg-muted/60 font-mono text-[13px]"
									/>
								</div>
								<div class="grid gap-1.5">
									<label for="setup-torrentio-url" class="text-[13px] leading-none font-medium"
										>Torrentio server</label
									>
									<Input
										id="setup-torrentio-url"
										bind:value={setupTorrentioUrl}
										type="url"
										placeholder="https://torrentio.strem.fun"
										autocomplete="off"
										spellcheck="false"
										class="h-10 border-transparent bg-muted/60 font-mono text-[13px]"
									/>
									<p class="text-xs leading-4 text-muted-foreground">
										Leave blank for the public server
									</p>
								</div>
								<div class="grid gap-1.5">
									<label for="setup-torrentio-filter" class="text-[13px] leading-none font-medium"
										>Torrentio filter</label
									>
									<Input
										id="setup-torrentio-filter"
										bind:value={setupTorrentioFilter}
										placeholder="Generated from the options below"
										autocomplete="off"
										spellcheck="false"
										class="h-10 border-transparent bg-muted/60 font-mono text-[13px]"
									/>
									<div class="rounded-lg border border-border bg-muted/30 p-3">
										<p class="text-xs font-medium text-foreground">Filter builder</p>
										<p class="mt-0.5 text-xs leading-4 text-muted-foreground">
											Decides which Torrentio results show up in Discover
										</p>
										<div class="mt-3 grid gap-1.5">
											<span class="text-xs font-medium" id="builder-sort-label">Sort results</span>
											<Select.Root type="single" bind:value={builderSort} name="builder-sort">
												<Select.Trigger
													aria-labelledby="builder-sort-label"
													class="h-8 w-full text-xs"
													><span data-slot="select-value"
														>{torrentioSorts.find((option) => option.value === builderSort)
															?.label}</span
													></Select.Trigger
												>
												<Select.Content>
													{#each torrentioSorts as option}
														<Select.Item value={option.value} label={option.label}
															>{option.label}</Select.Item
														>
													{/each}
												</Select.Content>
											</Select.Root>
										</div>
										<fieldset class="mt-3 grid gap-1.5">
											<legend class="text-xs font-medium">Hide these qualities</legend>
											<div class="grid gap-1 sm:grid-cols-2">
												{#each torrentioExcludes as option}
													{@const checked = builderExcludes.includes(option.value)}
													<button
														type="button"
														role="checkbox"
														aria-checked={checked}
														onclick={() => toggleBuilderExclude(option.value)}
														title={option.hint}
														class="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1.5 text-left text-[13px] hover:bg-muted"
													>
														<Checkbox
															{checked}
															tabindex={-1}
															class="pointer-events-none"
															aria-hidden="true"
														/>
														<span class="min-w-0 flex-1 truncate">{option.label}</span>
														<span
															class="hidden shrink-0 text-[11px] text-muted-foreground lg:inline"
															>{option.hint}</span
														>
													</button>
												{/each}
											</div>
										</fieldset>
										<button
											type="button"
											role="checkbox"
											aria-checked={builderUseRdKey}
											onclick={() => (builderUseRdKey = !builderUseRdKey)}
											class="mt-2 flex cursor-pointer items-center gap-2 rounded px-1.5 py-1.5 text-left text-[13px] hover:bg-muted"
										>
											<Checkbox
												checked={builderUseRdKey}
												tabindex={-1}
												class="pointer-events-none"
												aria-hidden="true"
											/>
											<span class="min-w-0 flex-1">Pass my Real-Debrid key to Torrentio</span>
										</button>
										<p class="-mt-0.5 px-1.5 text-xs leading-4 text-muted-foreground">
											Lets Torrentio return links your account can use directly
										</p>
									</div>
								</div>
							</div>
						</div>
					</details>

					<details class="group/option" name="setup-option">
						<summary
							aria-labelledby="setup-notify-heading"
							class="flex cursor-pointer items-baseline gap-2.5 px-4 py-3 [&::-webkit-details-marker]:hidden"
						>
							<CaretRight
								class="size-3.5 shrink-0 self-center text-muted-foreground transition-transform duration-200 group-open/option:rotate-90"
								aria-hidden="true"
							/>
							<span
								id="setup-notify-heading"
								role="heading"
								aria-level="2"
								class="text-sm font-semibold tracking-tight"
							>
								Webhooks
							</span>
						</summary>
						<div class="grid gap-1.5 px-4 pb-4">
							<div class="grid gap-1.5">
								<label for="setup-webhook" class="text-[13px] leading-none font-medium"
									>Completion webhook</label
								>
								<div class="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
									<Input
										id="setup-webhook"
										bind:value={setupWebhookUrl}
										type="url"
										placeholder="https://ntfy.example.com/downloads"
										autocomplete="off"
										spellcheck="false"
										class="h-10 border-transparent bg-muted/60 font-mono text-[13px]"
									/>
									<Button
										type="button"
										variant="outline"
										size="sm"
										class="h-7 text-xs"
										disabled={!setupWebhookUrl.trim() || webhookTesting}
										onclick={testSetupWebhook}
									>
										{#if webhookTesting}
											<CircleNotch class="size-3.5 animate-spin" />
											<span class="sm:hidden">Sending…</span>
											<span class="hidden sm:inline">Testing…</span>
										{:else}
											<span class="sm:hidden">Send test</span>
											<span class="hidden sm:inline">Test</span>
										{/if}
									</Button>
									{#if webhookTest}
										<p
											class={webhookTest.ok
												? 'text-xs text-foreground'
												: 'text-xs text-destructive'}
											role={webhookTest.ok ? 'status' : 'alert'}
										>
											{webhookTest.message}
										</p>
									{/if}
								</div>
								<p class="text-xs leading-4 text-muted-foreground">Sent when a download finishes</p>
							</div>
						</div>
					</details>
				</div>
			</details>

			{#if setupError}
				<div
					role="alert"
					class="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/[0.06] px-3 py-2.5 text-[13px] leading-5 text-destructive"
				>
					<WarningCircle class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
					<p>{setupError}</p>
				</div>
			{/if}
			<div class="grid gap-3 pt-1">
				<Button type="submit" class="h-11 w-full" disabled={setupSaving || !setupKey.trim()}
					>{#if setupSaving}<CircleNotch class="size-4 animate-spin" /> Saving…{:else}Continue{/if}</Button
				>
			</div>
			<p class="text-center text-xs text-muted-foreground">
				You can change these later in Settings
			</p>
		</form>
	</div>
</main>
