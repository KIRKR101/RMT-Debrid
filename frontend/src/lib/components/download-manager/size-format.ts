const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];

function parts(bytes: number) {
	let unit = 0;
	while (bytes >= 1000 && unit < units.length - 1) {
		bytes /= 1000;
		unit++;
	}
	// Avoid displaying 1000 of one unit when rounding reaches the next one.
	if (Number(bytes.toFixed(1)) >= 1000 && unit < units.length - 1) {
		bytes /= 1000;
		unit++;
	}
	return { value: Number(bytes.toFixed(1)).toString(), unit: units[unit] };
}

export function formatSize(bytes: number) {
	const value = parts(bytes);
	return `${value.value} ${value.unit}`;
}

export function formatSizePair(downloaded: number | null, total: number | null) {
	const from =
		downloaded != null && Number.isFinite(downloaded) && downloaded >= 0 ? parts(downloaded) : null;
	const to = total != null && Number.isFinite(total) && total >= 0 ? parts(total) : null;
	if (from && to && from.unit === to.unit) return `${from.value} / ${to.value} ${to.unit}`;
	return `${from ? `${from.value} ${from.unit}` : '—'} / ${to ? `${to.value} ${to.unit}` : '—'}`;
}
