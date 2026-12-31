export type FolderPreset = {
	name: string;
	path: string;
};

export function normalizeFolderPresets(value: unknown): FolderPreset[] {
	if (!Array.isArray(value)) return [];
	const normalized: FolderPreset[] = [];
	for (const entry of value) {
		if (!entry || typeof entry !== 'object') continue;
		const record = entry as Record<string, unknown>;
		const name = typeof record.name === 'string' ? record.name.trim() : '';
		const path = typeof record.path === 'string' ? record.path.trim() : '';
		if (name && path) {
			normalized.push({ name, path });
		}
	}
	return normalized;
}

class FolderPresetsStore {
	items = $state<FolderPreset[]>([]);
	loaded = $state(false);
	private inflight: Promise<FolderPreset[]> | null = null;

	set(presets: unknown) {
		this.items = normalizeFolderPresets(presets);
		this.loaded = true;
	}

	async ensureLoaded(force = false): Promise<FolderPreset[]> {
		if (this.loaded && !force) return this.items;
		if (this.inflight && !force) return this.inflight;

		const request = (async () => {
			try {
				const response = await fetch('/api/settings');
				if (!response.ok) return this.items;
				const data = await response.json().catch(() => ({}));
				this.items = normalizeFolderPresets((data as { folder_presets?: unknown }).folder_presets);
				this.loaded = true;
				return this.items;
			} catch {
				return this.items;
			}
		})();

		this.inflight = request;
		void request.finally(() => {
			if (this.inflight === request) {
				this.inflight = null;
			}
		});
		return request;
	}
}

export const folderPresetsStore = new FolderPresetsStore();

export function setFolderPresets(presets: unknown) {
	folderPresetsStore.set(presets);
}

export function ensureFolderPresetsLoaded(force = false) {
	return folderPresetsStore.ensureLoaded(force);
}
