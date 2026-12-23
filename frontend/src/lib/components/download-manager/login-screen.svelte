<script lang="ts">
	import { WarningCircle, CircleNotch, Eye, EyeSlash, ArrowFatLineUp } from 'phosphor-svelte';
	import { Button } from '$lib/components/ui/button';
	import { Input } from '$lib/components/ui/input';
	let {
		password = $bindable(),
		showPassword = $bindable(),
		capsLockOn = $bindable(),
		loginError = $bindable(),
		loggingIn,
		login,
		handlePasswordKey,
		handlePasswordPointer,
		handlePasswordFocus
	}: {
		password: string;
		showPassword: boolean;
		capsLockOn: boolean;
		loginError: string;
		loggingIn: boolean;
		login: () => void;
		handlePasswordKey: (event: KeyboardEvent) => void;
		handlePasswordPointer: (event: MouseEvent) => void;
		handlePasswordFocus: (event: FocusEvent) => void;
	} = $props();
</script>

<main class="grid min-h-dvh place-items-center bg-background px-4 py-12 text-foreground sm:py-16">
	<div class="w-full max-w-sm">
		<div class="ledger p-5 sm:p-6">
			<h1 class="text-lg font-semibold tracking-tight">Sign in</h1>
			<p class="mt-1 text-[13px] text-muted-foreground">
				Enter the household password to continue.
			</p>
			<form
				class="mt-5 grid gap-3"
				onsubmit={(event) => {
					event.preventDefault();
					login();
				}}
			>
				<div class="grid gap-1.5">
					<label for="login-password" class="text-[13px] font-medium">Password</label>
					<div class="relative">
						<Input
							id="login-password"
							type={showPassword ? 'text' : 'password'}
							bind:value={password}
							autocomplete="current-password"
							autofocus
							enterkeyhint="go"
							aria-invalid={loginError ? 'true' : undefined}
							aria-describedby={loginError ? 'login-error' : undefined}
							class={`h-10 border-transparent bg-muted/60 ${capsLockOn ? 'pr-16' : 'pr-10'} ${loginError ? '!border-destructive/60 !bg-destructive/[0.04]' : ''}`}
							onkeydown={handlePasswordKey}
							onkeyup={handlePasswordKey}
							onclick={handlePasswordPointer}
							onfocus={handlePasswordFocus}
							onblur={() => (capsLockOn = false)}
							oninput={() => {
								if (loginError) loginError = '';
							}}
						/>
						<div class="absolute top-1/2 right-2 flex -translate-y-1/2 items-center gap-0.5">
							{#if capsLockOn}
								<span
									role="status"
									title="Caps lock is on"
									aria-label="Caps lock is on"
									class="grid size-7 place-items-center text-muted-foreground"
								>
									<ArrowFatLineUp class="size-4" aria-hidden="true" />
								</span>
							{/if}
							<button
								type="button"
								onclick={() => (showPassword = !showPassword)}
								aria-label={showPassword ? 'Hide password' : 'Show password'}
								aria-pressed={showPassword}
								class="grid size-7 cursor-pointer place-items-center rounded-md text-muted-foreground transition hover:bg-muted hover:text-foreground"
							>
								{#if showPassword}<EyeSlash class="size-4" />{:else}<Eye class="size-4" />{/if}
							</button>
						</div>
					</div>
				</div>
				{#if loginError}
					<div
						id="login-error"
						role="alert"
						class="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/[0.06] px-3 py-2.5 text-[13px] leading-5 text-destructive"
					>
						<WarningCircle class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
						<p>{loginError}</p>
					</div>
				{/if}
				<Button type="submit" class="h-10 w-full" disabled={loggingIn || !password}
					>{#if loggingIn}<CircleNotch class="size-4 animate-spin" /> Signing in…{:else}Sign in{/if}</Button
				>
			</form>
		</div>
	</div>
</main>
