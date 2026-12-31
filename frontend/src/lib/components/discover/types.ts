export type Title = {
	imdb_id: string;
	title: string;
	year: string;
	media_type: 'movie' | 'series';
	poster?: string;
};

export type TitleDetails = {
	name: string;
	genres: string[];
	runtime: string;
	description: string;
	rating: string;
	poster: string;
	year: string;
};

export type Release = {
	info_hash: string;
	title: string;
	name: string;
	source: string;
	sources?: string[];
};

export type SelectionFile = {
	id?: number;
	name?: string;
	size?: number;
	selected?: number;
};
