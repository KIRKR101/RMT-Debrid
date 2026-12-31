export type RdTorrent = {
	id: string;
	filename: string;
	hash?: string;
	bytes: number;
	host?: string;
	progress: number;
	status: string;
	added?: string;
	links?: string[];
	ended?: string;
	speed?: number;
	seeders?: number;
};

export type RdFile = {
	id?: number;
	path?: string;
	bytes?: number;
	selected?: number;
	status?: string;
	individually_downloadable?: boolean;
};

export type StreamState = { status: 'loading' | 'ready' };

export type StreamOptions = {
	streamable: boolean;
	streaming_url: string;
	media_infos?: Record<string, unknown>;
};
