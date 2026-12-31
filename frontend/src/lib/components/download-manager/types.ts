export type Download = {
	id: string;
	name: string;
	type: string;
	original_link?: string | null;
	status: string;
	progress: number;
	added_time?: number;
	added_time_str: string;
	size_mb: number;
	total_size_mb: number;
	current_file_size_mb: number;
	current_file_name?: string | null;
	speed_mbps: number;
	rd_total_size_bytes: number;
	rd_speed_bps: number;
	error_message?: string | null;
	error_code?: number | null;
	total_files: number;
	completed_files: number;
	output_path?: string | null;
	seeders?: number | null;
	rd_status?: string | null;
	retry_count?: number;
	last_retry_time?: number | null;
	files?: FileEntry[];
};

export type FileEntry = {
	id?: number;
	name?: string;
	size?: number;
	selected?: number;
	progress?: number;
	speed_mbps?: number;
	status?: string;
};
