import asyncio
import os
import plistlib
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, mock_open, patch


TEST_ROOT = tempfile.mkdtemp(prefix="rmt-debrid-test-")
os.environ["CONFIG_FILE"] = os.path.join(TEST_ROOT, "config.toml")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(TEST_ROOT, "downloads.db")
os.environ["RD_API_KEY"] = "test-token"
os.environ["DOWNLOAD_FOLDER"] = os.path.join(TEST_ROOT, "downloads")

import config  # noqa: E402
import database  # noqa: E402
import httpx  # noqa: E402
import rd_api  # noqa: E402
import scrapers  # noqa: E402
import torrentio  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from downloader import DownloadManager, delete_local_artifacts, local_file_is_complete, sanitize_filename  # noqa: E402
from models import DownloadTask, RuntimeState  # noqa: E402
import main
from routers import downloads as downloads_router
from routers import rd_torrents as rd_torrents_router
from routers import settings as settings_router
from routers import v1 as v1_router  # noqa: E402


class HttpDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_host_patterns_are_cached_and_select_matching_links(self):
        response = httpx.Response(200, json=[r"/(http|https):\/\/(\w+\.)?example\.com\/file\/[0-9]+/"], request=httpx.Request("GET", "https://api.real-debrid.com/"))
        client = AsyncMock()
        client.get.return_value = response
        with patch.object(rd_api, "http_client", client), \
             patch.object(rd_api, "_host_patterns", None), \
             patch.object(rd_api, "_host_patterns_expiry", 0.0):
            self.assertTrue(await rd_api.matches_supported_host("https://example.com/file/123"))
            self.assertFalse(await rd_api.matches_supported_host("https://example.com/other"))
            client.get.assert_awaited_once()
            self.assertNotIn("headers", client.get.await_args.kwargs)

    async def test_auto_routes_matches_and_plain_links(self):
        with patch.object(config, "RD_API_KEY", "key"), \
             patch.object(rd_api, "matches_supported_host", new_callable=AsyncMock, side_effect=[True, False]), \
             patch.object(main.manager, "register_task", new_callable=AsyncMock) as register, \
             patch.object(main.manager, "start_task", new_callable=AsyncMock):
            await main.add_new_download(link="https://example.test/file", download_folder=None, auth=None)
            await main.add_new_download(link="https://example.test/plain", download_folder=None, auth=None)
        self.assertEqual([call.args[0].type for call in register.await_args_list], ["direct", "http"])

    async def test_auto_without_key_does_not_fetch_host_patterns(self):
        with patch.object(config, "RD_API_KEY", ""), \
             patch.object(rd_api, "matches_supported_host", new_callable=AsyncMock) as match, \
             patch.object(main.manager, "register_task", new_callable=AsyncMock) as register, \
             patch.object(main.manager, "start_task", new_callable=AsyncMock):
            await main.add_new_download(link="https://example.test/file", download_folder=None, auth=None)
        match.assert_not_awaited()
        self.assertEqual(register.await_args.args[0].type, "http")

    async def test_http_download_without_real_debrid(self):
        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="http-test", type="http", original_link="https://example.test/file%20name.txt?token=x", download_folder=folder)
            manager = DownloadManager()
            manager.runtime_states[task.id] = RuntimeState()
            client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"hello")))
            with patch("downloader.httpx.AsyncClient", return_value=client), \
                 patch("downloader.save_task"), \
                 patch.object(rd_api, "unrestrict_link", new_callable=AsyncMock) as unrestrict, \
                 patch.object(rd_api, "http_client", None):
                await manager.process_http_link(task)
            self.assertEqual(task.status, "completed")
            with open(os.path.join(folder, "file name.txt"), "rb") as downloaded:
                self.assertEqual(downloaded.read(), b"hello")
            unrestrict.assert_not_awaited()

    async def test_disconnected_server_reports_actionable_failure(self):
        def disconnect(request):
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.", request=request)

        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="broken-http", type="http", original_link="https://example.test/file", download_folder=folder)
            manager = DownloadManager()
            manager.runtime_states[task.id] = RuntimeState()
            manager.update_callback = AsyncMock()
            client = httpx.AsyncClient(transport=httpx.MockTransport(disconnect))
            with patch("downloader.httpx.AsyncClient", return_value=client), \
                 patch("downloader.save_task"), \
                 patch.object(config, "AUTO_RETRY_MAX", 0):
                await manager.process_http_link(task)
            self.assertEqual(task.status, "failed")
            self.assertIn("Check the link", task.error_message)
            self.assertIn("closed the connection", task.error_message)
            self.assertEqual(manager.update_callback.await_args.args[0].status, "failed")

    async def test_http_not_found_reports_actionable_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="missing-http", type="http", original_link="https://example.test/file", download_folder=folder)
            manager = DownloadManager()
            manager.runtime_states[task.id] = RuntimeState()
            client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(404)))
            with patch("downloader.httpx.AsyncClient", return_value=client), patch("downloader.save_task"):
                await manager.process_http_link(task)
            self.assertEqual(task.status, "failed")
            self.assertIn("HTTP 404", task.error_message)
            self.assertIn("new one", task.error_message)

    async def test_http_api_does_not_require_real_debrid(self):
        with patch.object(config, "RD_API_KEY", ""), \
             patch.object(main.manager, "register_task", new_callable=AsyncMock) as register, \
             patch.object(main.manager, "start_task", new_callable=AsyncMock):
            result = await main.add_new_download(link="https://example.test/file", download_folder=None, auth=None, source="http")
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(register.await_args.args[0].type, "http")


class DownloadApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_clearing_history_keeps_failed_downloads_in_queue(self):
        tasks = [DownloadTask(id=status, type="http", original_link="https://example.test/file", status=status)
                 for status in ("completed", "added_to_rd", "cancelled", "failed", "rd_error")]
        with patch.object(config, "APP_PASSWORD", ""), \
             patch.object(database, "get_all_tasks", return_value=tasks), \
             patch.object(database, "get_task", side_effect=lambda task_id: next((task for task in tasks if task.id == task_id), None)), \
             patch.object(database, "delete_task_db", return_value=True) as delete, \
             patch.object(main.manager, "cancel_task", new_callable=AsyncMock), \
             patch.object(main, "broadcast_state_update", new_callable=AsyncMock):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                for status in ("failed", "rd_error"):
                    self.assertEqual((await client.delete(f"/api/downloads/history/{status}")).status_code, 404)
                response = await client.delete("/api/downloads/history")
        self.assertEqual(response.json()["removed"], 3)
        self.assertEqual({call.args[0] for call in delete.call_args_list}, {"completed", "added_to_rd", "cancelled"})

    async def test_json_create_inspect_pause_resume_and_cancel(self):
        manager = DownloadManager()
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(downloads_router, "manager", manager), \
             patch.object(v1_router, "manager", manager), \
             patch.object(config, "APP_PASSWORD", ""), \
             patch.object(config, "RD_API_KEY", ""), \
             patch("downloader.save_task"), \
             patch.object(manager, "start_task", new_callable=AsyncMock), \
             patch.object(database, "query_tasks", return_value=([], 0)):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                created = await client.post("/api/v1/downloads", json={"link": "https://example.test/file", "download_folder": "/tmp/api-downloads"})
                self.assertEqual(created.status_code, 202)
                task_id = created.json()["id"]
                self.assertEqual(created.headers["location"], f"/api/v1/downloads/{task_id}")
                self.assertEqual(created.json()["download_folder"], "/tmp/api-downloads")
                self.assertEqual((await client.get(f"/api/v1/downloads/{task_id}")).json()["type"], "http")
                self.assertEqual(len((await client.get("/api/v1/downloads?status=pending")).json()["downloads"]), 1)
                self.assertEqual((await client.post(f"/api/v1/downloads/{task_id}/resume")).status_code, 409)
                manager.tasks[task_id].status = "downloading"
                paused = await client.post(f"/api/v1/downloads/{task_id}/pause")
                self.assertEqual(paused.json()["status"], "paused")
                self.assertFalse(manager.runtime_states[task_id].resume_event.is_set())
                self.assertEqual((await client.post(f"/api/v1/downloads/{task_id}/resume")).status_code, 200)
                self.assertTrue(manager.runtime_states[task_id].resume_event.is_set())
                self.assertEqual((await client.post(f"/api/v1/downloads/{task_id}/cancel")).json()["status"], "cancelled")
                self.assertEqual((await client.get("/api/v1/downloads/missing")).status_code, 404)

    async def test_json_api_requires_authentication_when_configured(self):
        with patch.object(config, "APP_PASSWORD", "password"), patch.object(config, "API_KEY", "api-secret"):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                self.assertEqual((await client.get("/api/v1/downloads")).status_code, 401)
                with patch.object(database, "get_all_tasks", return_value=[]), patch.object(main.manager, "tasks", {}):
                    self.assertEqual((await client.get("/api/v1/downloads", headers={"X-API-Key": "api-secret"})).status_code, 200)

    async def test_delete_preserves_local_files_by_default_and_surfaces_warnings(self):
        with patch.object(config, "APP_PASSWORD", ""), \
             patch.object(downloads_router, "delete_download", new_callable=AsyncMock, return_value={"success": True, "warnings": ["Remote cleanup failed"]}) as delete:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                response = await client.delete("/api/v1/downloads/abc")
                self.assertEqual(response.json()["warnings"], ["Remote cleanup failed"])
                self.assertFalse(delete.await_args.kwargs["delete_local"])
                await client.delete("/api/v1/downloads/abc?delete_local=true")
                self.assertTrue(delete.await_args.kwargs["delete_local"])

    async def test_torrent_selection_route_and_validation(self):
        with patch.object(config, "APP_PASSWORD", ""), \
             patch.object(downloads_router, "select_download_files", new_callable=AsyncMock, return_value={"success": True}) as select:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                response = await client.post("/api/v1/downloads/abc/files", json={"file_ids": [1, 2]})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(select.await_args.args[1].file_ids, [1, 2])
                self.assertEqual((await client.post("/api/v1/downloads", json={"link": "https://example.test", "source": "bad"})).status_code, 422)


class CoreTests(unittest.TestCase):
    def test_folder_browser_lists_only_directories_and_parent(self):
        with tempfile.TemporaryDirectory() as root:
            os.mkdir(os.path.join(root, "Folder B"))
            os.mkdir(os.path.join(root, "folder a"))
            with open(os.path.join(root, "file.txt"), "w") as handle:
                handle.write("file")
            result = main.browse_folders(path=root, auth=None)
            self.assertEqual([entry["name"] for entry in result["directories"]], ["folder a", "Folder B"])
            self.assertEqual(result["parent"], os.path.dirname(root))
            self.assertEqual(result["directories"][0]["path"], os.path.join(root, "folder a"))

    def test_folder_browser_reports_missing_folder(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(HTTPException) as raised:
                main.browse_folders(path=os.path.join(root, "missing"), auth=None)
        self.assertEqual(raised.exception.status_code, 404)

    def test_sanitize_filename_blocks_path_components(self):
        self.assertEqual(sanitize_filename("../../movie:?.mkv"), "movie__.mkv")

    def test_delete_local_artifacts_stays_inside_download_root(self):
        output = os.path.join(config.DOWNLOAD_FOLDER, "movie.mkv")
        os.makedirs(config.DOWNLOAD_FOLDER, exist_ok=True)
        with open(output, "w", encoding="utf-8") as handle:
            handle.write("partial")
        task = DownloadTask(id="1", type="direct", original_link="https://example.test/movie", output_path=output)
        self.assertIsNone(delete_local_artifacts(task))
        self.assertFalse(os.path.exists(output))

    def test_delete_local_artifacts_rejects_outside_path(self):
        task = DownloadTask(id="1", type="direct", original_link="https://example.test/movie", output_path=os.path.join(TEST_ROOT, "outside.mkv"))
        self.assertIn("outside", delete_local_artifacts(task))

    def test_delete_local_artifacts_uses_task_folder(self):
        folder = os.path.join(TEST_ROOT, "custom")
        os.makedirs(folder, exist_ok=True)
        output = os.path.join(folder, "movie.mkv")
        with open(output, "w", encoding="utf-8") as handle:
            handle.write("file")
        task = DownloadTask(id="custom", type="direct", original_link="https://example.test", download_folder=folder, output_path=output)
        self.assertIsNone(delete_local_artifacts(task))
        self.assertFalse(os.path.exists(output))
        task.output_path = folder
        self.assertIsNotNone(delete_local_artifacts(task))

    def test_resume_does_not_trust_stale_completed_file_flag(self):
        destination = os.path.join(TEST_ROOT, "resume")
        os.makedirs(destination, exist_ok=True)
        path = os.path.join(destination, "episode.mkv")
        with open(path, "wb") as handle:
            handle.write(b"partial")
        file = {"name": "episode.mkv", "local_path": path, "size": 100, "status": "completed"}
        self.assertFalse(local_file_is_complete(file, destination))

    @patch("routers.settings.subprocess.run")
    def test_darwin_volume_reads_apfs_from_diskutil_plist(self, run):
        run.return_value.stdout = plistlib.dumps({
            "VolumeName": "Macintosh HD",
            "FileSystemPersonality": "APFS",
            "SolidState": True,
        })
        self.assertEqual(main._darwin_volume("/"), ("Macintosh HD", "APFS", "SSD"))

    @patch("routers.settings.subprocess.run")
    def test_darwin_volume_falls_back_to_text_output(self, run):
        run.side_effect = [
            subprocess.CalledProcessError(1, ["diskutil"]),
            subprocess.CompletedProcess(
                ["diskutil"], 0,
                stdout="Volume Name: Macintosh HD\nFile System Personality: APFS\n",
            ),
        ]
        self.assertEqual(main._darwin_volume("/"), ("Macintosh HD", "APFS", "HDD"))

    def test_darwin_filters_devicefs_but_keeps_external_volume_with_spaces(self):
        df = ("Filesystem 1024-blocks Used Available Capacity Mounted on\n"
              "/dev/disk1 100 20 80 20% /\n"
              "devices 100 0 100 0% /Users/test/DeviceFS\n"
              "/dev/disk3 300 290 10 97% /private/var/run/com.apple.security.cryptexd/mnt/MetalToolchain\n"
              "/dev/disk4 10 3 7 30% /System/Developer\n"
              "/dev/disk2 200 40 160 20% /Volumes/My Drive\n")
        mounts = ("/dev/disk1 on / (apfs, local)\n"
                  "devices on /Users/test/DeviceFS (devicefs, local)\n"
                  "/dev/disk3 on /private/var/run/com.apple.security.cryptexd/mnt/MetalToolchain (apfs, local)\n"
                  "/dev/disk4 on /System/Developer (apfs, local)\n"
                  "/dev/disk2 on /Volumes/My Drive (apfs, local)\n")
        with patch.object(settings_router.sys, "platform", "darwin"), \
             patch.object(settings_router, "_command", side_effect=[df, mounts]), \
             patch.object(settings_router.shutil, "disk_usage", side_effect=[
                 SimpleNamespace(total=100, used=20, free=80),
                 SimpleNamespace(total=200, used=40, free=160),
             ]):
            self.assertEqual(main.volume_mountpoints(), ["/", "/Volumes/My Drive"])

    def test_linux_filters_virtual_mounts_and_keeps_container_root(self):
        df = ("Filesystem 1024-blocks Used Available Capacity Mounted on\n"
              "overlay 100 20 80 20% /\n"
              "tmpfs 100 0 100 0% /run\n"
              "/dev/sdb 200 40 160 20% /media/My Drive\n")
        mountinfo = ("1 0 0:1 / / rw - overlay overlay rw\n"
                     "2 1 0:2 / /run rw - tmpfs tmpfs rw\n"
                     "3 1 8:1 / /media/My\\040Drive rw - ext4 /dev/sdb rw\n")
        with patch.object(settings_router.sys, "platform", "linux"), \
             patch.object(settings_router, "_command", return_value=df), \
             patch("builtins.open", mock_open(read_data=mountinfo)):
            self.assertEqual(main.volume_mountpoints(), ["/", "/media/My Drive"])


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_direct_download_keeps_chosen_folder(self):
        folder = os.path.join(TEST_ROOT, "chosen")
        with patch.object(main.manager, "register_task", new=AsyncMock()) as register, \
             patch.object(main.manager, "start_task", new=AsyncMock()):
            await main.add_new_download(link="https://example.test/file", download_folder=folder, auth=None)
        self.assertEqual(register.await_args.args[0].download_folder, folder)

    async def test_discovery_forwards_chosen_folder(self):
        folder = os.path.join(TEST_ROOT, "chosen")
        request = main.DiscoveryDownload(info_hash="a" * 40, download_folder=folder)
        with patch.object(downloads_router, "add_new_download", new=AsyncMock(return_value={})) as add:
            await main.download_discovered(request, auth=None)
        self.assertEqual(add.await_args.kwargs["download_folder"], folder)


    async def test_magnet_enqueue_stops_for_immediate_file_selection(self):
        info = {
            "status": "waiting_files_selection",
            "filename": "Example",
            "bytes": 1024,
            "files": [{"id": 1, "path": "movie.mkv", "bytes": 1024, "selected": 0}],
        }
        with patch.object(rd_api, "add_magnet", new=AsyncMock(return_value="rd-1")), \
             patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)), \
             patch.object(main.manager, "register_task", new=AsyncMock()) as register, \
             patch.object(main.manager, "start_task", new=AsyncMock()) as start:
            result = await main._enqueue_magnet("magnet:?xt=urn:btih:abc", download_to_server=False)
        task = register.await_args.args[0]
        self.assertEqual(result["rd_id"], "rd-1")
        self.assertEqual(task.status, "selecting_files")
        self.assertFalse(task.download_to_server)
        start.assert_not_awaited()

    async def test_infringing_magnet_is_deleted_and_rejected(self):
        with patch.object(rd_api, "add_magnet", new=AsyncMock(return_value="rd-1")), \
             patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value={"error_code": 35, "error": "infringing_file"})), \
             patch.object(rd_api, "delete_torrent", new=AsyncMock(return_value=True)) as delete:
            with self.assertRaises(HTTPException) as raised:
                await main._enqueue_magnet("magnet:?xt=urn:btih:abc", download_to_server=False)
        delete.assert_awaited_once_with("rd-1")
        self.assertIn("infringing", raised.exception.detail)

    async def test_torrentio_normalizes_hash_from_resolve_url(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return {"streams": [{
                    "title": "Movie 1080p\nextra",
                    "url": "https://torrentio.example/resolve/realdebrid/key/0123456789abcdef0123456789abcdef01234567/null/0/file.mkv",
                }]}

        client = AsyncMock()
        client.get.return_value = Response()
        with patch.object(rd_api, "http_client", client):
            results = await torrentio.search("movie", "tt1234567")
        self.assertEqual(results[0]["info_hash"], "0123456789abcdef0123456789abcdef01234567")
        self.assertEqual(results[0]["magnet"], "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567")

    async def test_torrentio_keeps_unfiltered_series_whole(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return {"streams": []}

        client = AsyncMock()
        client.get.return_value = Response()
        with patch.object(rd_api, "http_client", client):
            await torrentio.search("series", "tt1234567")
        self.assertIn("/stream/series/tt1234567.json", client.get.await_args.args[0])

    async def test_failed_torrent_metadata_probe_cleans_up_remote_torrent(self):
        with patch.object(rd_api, "add_magnet", new=AsyncMock(return_value="rd-1")), \
             patch.object(rd_api, "get_torrent_info", new=AsyncMock(side_effect=RuntimeError("network error"))), \
             patch.object(rd_api, "delete_torrent", new=AsyncMock(return_value=True)) as delete:
            with self.assertRaisesRegex(RuntimeError, "network error"):
                await main._enqueue_magnet("magnet:?xt=urn:btih:abc", download_to_server=False)
        delete.assert_awaited_once_with("rd-1")

    async def test_torrentio_title_search_keeps_tv_series(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return {"d": [{"id": "tt1234567", "l": "Example Show", "q": "TV series", "y": 2024}]}

        client = AsyncMock()
        client.get.return_value = Response()
        with patch.object(rd_api, "http_client", client):
            results = await torrentio.search_titles("example show", media_type="series")
        self.assertEqual(results[0]["media_type"], "series")

    async def test_scrapers_merge_and_deduplicate_sources(self):
        duplicate_hash = "0123456789abcdef0123456789abcdef01234567"
        with patch.object(torrentio, "search", new=AsyncMock(return_value=[{
            "info_hash": duplicate_hash,
            "magnet": f"magnet:?xt=urn:btih:{duplicate_hash}",
            "title": "Torrentio release",
            "name": "Torrentio release",
            "source": "Torrentio",
        }])), patch.object(scrapers, "_search_prowlarr", new=AsyncMock(return_value=[{
            "info_hash": duplicate_hash,
            "magnet": f"magnet:?xt=urn:btih:{duplicate_hash}",
            "title": "Prowlarr release",
            "name": "Prowlarr release",
            "source": "Prowlarr",
        }])):
            results = await scrapers.search("movie", "tt1234567")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["sources"], ["Torrentio", "Prowlarr"])

    async def test_prowlarr_search_uses_api_key_and_normalizes_magnet(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return [{
                    "title": "Example 1080p",
                    "magnetUrl": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                }]

        client = AsyncMock()
        client.get.return_value = Response()
        with patch.object(config, "PROWLARR_URL", "http://prowlarr:9696"), \
             patch.object(config, "PROWLARR_API_KEY", "secret"), \
             patch.object(rd_api, "http_client", client):
            results = await scrapers._search_prowlarr("tt1234567", title="Example", season=2, episode=3)
        self.assertEqual(results[0]["source"], "Prowlarr")
        self.assertEqual(client.get.await_args.kwargs["headers"]["X-Api-Key"], "secret")
        self.assertEqual(client.get.await_args.kwargs["params"]["query"], "Example S02E03")

    async def test_prowlarr_search_extracts_hash_from_download_redirect(self):
        info_hash = "0123456789abcdef0123456789abcdef01234567"

        class SearchResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return [{"title": "Example", "downloadUrl": "http://prowlarr/download"}]

        class RedirectResponse:
            is_redirect = True
            headers = {"location": f"magnet:?xt=urn:btih:{info_hash}"}

            def raise_for_status(self):
                return None

        client = AsyncMock()
        client.get.side_effect = [SearchResponse(), RedirectResponse()]
        with patch.object(config, "PROWLARR_URL", "http://prowlarr:9696"), \
             patch.object(config, "PROWLARR_API_KEY", "secret"), \
             patch.object(rd_api, "http_client", client):
            results = await scrapers._search_prowlarr("tt1234567", title="Example")
        self.assertEqual(results[0]["info_hash"], info_hash)

    async def test_prowlarr_search_filters_unrelated_title_matches(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return [
                    {"title": "The Office US S01E01", "infoHash": "0123456789abcdef0123456789abcdef01234567"},
                    {"title": "The Office S01", "infoHash": "0123456789abcdef0123456789abcdef01234568"},
                    {"title": "Isekai Office Worker S01E01", "infoHash": "abcdef0123456789abcdef0123456789abcdef01"},
                ]

        client = AsyncMock()
        client.get.return_value = Response()
        with patch.object(config, "PROWLARR_URL", "http://prowlarr:9696"), \
             patch.object(config, "PROWLARR_API_KEY", "secret"), \
             patch.object(rd_api, "http_client", client):
            results = await scrapers._search_prowlarr("tt1234567", title="The Office")
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "The Office US S01E01")

    async def test_prowlarr_search_reports_more_results(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return [
                    {"title": "Example 1080p", "infoHash": "0123456789abcdef0123456789abcdef01234567"},
                    {"title": "Example 720p", "infoHash": "abcdef0123456789abcdef0123456789abcdef01"},
                ]

        client = AsyncMock()
        client.get.return_value = Response()
        with patch.object(config, "PROWLARR_URL", "http://prowlarr:9696"), \
             patch.object(config, "PROWLARR_API_KEY", "secret"), \
             patch.object(config, "PROWLARR_RESULT_LIMIT", 1), \
             patch.object(rd_api, "http_client", client):
            results = await scrapers._search_prowlarr("tt1234567", title="Example")
        self.assertTrue(results.has_more)

    async def test_completion_webhook_posts_task_summary(self):
        task = DownloadTask(id="webhook-1", type="direct", original_link="https://example.test/file", name="file.zip", status="completed", total_size_mb=12.5)
        manager = DownloadManager()
        with patch.object(config, "WEBHOOK_URL", "https://hooks.example.test/download"), \
             patch.object(config, "WEBHOOK_TOKEN", "secret"), \
             patch("downloader.httpx.AsyncClient") as client_factory:
            client = client_factory.return_value.__aenter__.return_value
            client.post = AsyncMock()
            client.post.return_value.raise_for_status = lambda: None
            manager.runtime_states[task.id] = RuntimeState()
            await manager.notify_webhook("download.completed", task)

        client.post.assert_awaited_once()
        self.assertEqual(client.post.await_args.kwargs["headers"]["Authorization"], "Bearer secret")
        self.assertEqual(client.post.await_args.kwargs["json"]["event"], "download.completed")
        self.assertIsNone(client.post.await_args.kwargs["json"]["status"])
        self.assertIsNone(client.post.await_args.kwargs["json"]["progress"])

    async def test_webhook_retries_transient_read_error(self):
        task = DownloadTask(id="webhook-retry", type="direct", original_link="https://example.test/file", name="file.zip", status="completed", total_size_mb=1.0)
        manager = DownloadManager()
        delivered = AsyncMock()
        delivered.raise_for_status = lambda: None
        with patch.object(config, "WEBHOOK_URL", "https://hooks.example.test/download"), \
             patch("downloader.httpx.AsyncClient") as client_factory:
            client = client_factory.return_value.__aenter__.return_value
            client.post = AsyncMock(side_effect=[httpx.ReadError("connection reset"), delivered])
            manager.runtime_states[task.id] = RuntimeState()
            await manager.notify_webhook("download.completed", task)
        self.assertEqual(client.post.await_count, 2)

    async def test_webhook_failure_logs_warning_without_raising(self):
        task = DownloadTask(id="webhook-down", type="direct", original_link="https://example.test/file", name="file.zip", status="completed", total_size_mb=1.0)
        manager = DownloadManager()
        with patch.object(config, "WEBHOOK_URL", "https://hooks.example.test/download"), \
             patch("downloader.httpx.AsyncClient") as client_factory, \
             self.assertLogs(level="WARNING") as logs:
            client = client_factory.return_value.__aenter__.return_value
            client.post = AsyncMock(side_effect=httpx.ReadError("connection reset"))
            manager.runtime_states[task.id] = RuntimeState()
            await manager.notify_webhook("download.completed", task)
        self.assertEqual(client.post.await_count, 3)
        self.assertTrue(any("delivery failed" in message for message in logs.output))

    async def test_retry_waits_for_failed_worker_and_starts_once(self):
        manager = DownloadManager()
        task = DownloadTask(id="retry-race", type="http", original_link="https://example.test/file", status="failed")
        runtime = RuntimeState()
        manager.tasks[task.id] = task
        manager.runtime_states[task.id] = runtime
        release = asyncio.Event()
        restarted = asyncio.Event()

        async def finishing_worker():
            await release.wait()

        async def new_worker(_task):
            restarted.set()

        runtime.task_handle = asyncio.create_task(finishing_worker())
        with patch("downloader.save_task"), patch.object(manager, "process_http_link", new=new_worker):
            first = asyncio.create_task(manager.resume_task(task.id))
            second = asyncio.create_task(manager.resume_task(task.id))
            await asyncio.sleep(0)
            self.assertEqual(task.status, "failed")
            self.assertFalse(restarted.is_set())
            release.set()
            await asyncio.gather(first, second)
            await runtime.task_handle
        self.assertTrue(restarted.is_set())
        self.assertEqual(task.status, "pending")
        self.assertEqual(task.retry_count, 1)

    async def test_cancelled_retry_does_not_cancel_finishing_worker(self):
        manager = DownloadManager()
        task = DownloadTask(id="retry-cancel", type="http", original_link="https://example.test/file", status="failed")
        runtime = RuntimeState()
        manager.tasks[task.id] = task
        manager.runtime_states[task.id] = runtime
        release = asyncio.Event()
        runtime.task_handle = asyncio.create_task(release.wait())
        retry = asyncio.create_task(manager.resume_task(task.id))
        await asyncio.sleep(0)
        retry.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await retry
        self.assertFalse(runtime.task_handle.cancelled())
        release.set()
        await runtime.task_handle
        self.assertEqual(task.status, "failed")

    async def test_resume_restarts_paused_task_after_server_restart(self):
        database.create_db_and_tables()
        manager = DownloadManager()
        task = DownloadTask(
            id="paused-after-restart",
            type="direct",
            original_link="https://example.test/movie",
            status="paused",
        )
        manager.tasks[task.id] = task
        manager.runtime_states[task.id] = RuntimeState()
        started = []

        async def fake_start(task_id):
            started.append(task_id)

        manager.start_task = fake_start

        await manager.resume_task(task.id)

        self.assertEqual(started, [task.id])
        self.assertEqual(task.status, "pending")
        self.assertTrue(manager.runtime_states[task.id].resume_event.is_set())

    async def test_rd_torrents_endpoint_reports_has_more(self):
        items = [
            {"id": str(index), "filename": f"torrent-{index}.mkv", "bytes": 1000, "progress": 100, "status": "downloaded"}
            for index in range(51)
        ]
        with patch.object(rd_api, "rd_request", new=AsyncMock(return_value=items)):
            out = await main.list_rd_torrents(limit=50, page=2, filter=None)
        self.assertEqual(out["torrents"], items[:50])
        self.assertEqual(out["page"], 2)
        self.assertEqual(out["limit"], 50)
        self.assertEqual(out["returned_count"], 50)
        self.assertIsNone(out["total"])
        self.assertIsNone(out["page_count"])
        self.assertTrue(out["has_more"])
        self.assertTrue(out["has_next"])

    async def test_rd_torrents_endpoint_last_page_has_no_more(self):
        items = [{"id": "only", "filename": "single.mkv", "bytes": 1000, "progress": 50, "status": "downloading"}]
        with patch.object(rd_api, "rd_request", new=AsyncMock(return_value=items)) as fake_request:
            out = await main.list_rd_torrents(limit=50, page=1, filter="active")
        self.assertEqual(out["torrents"], items)
        self.assertEqual(out["returned_count"], 1)
        self.assertEqual(out["total"], 1)
        self.assertEqual(out["page_count"], 1)
        self.assertFalse(out["has_more"])
        self.assertFalse(out["has_next"])
        self.assertEqual(fake_request.await_args.kwargs["params"], {"limit": 51, "page": 1, "filter": "active"})

    async def test_rd_torrents_endpoint_maps_rd_errors(self):
        with patch.object(rd_api, "rd_request", new=AsyncMock(return_value={"error": "bad token", "status_code": 401})):
            with self.assertRaises(HTTPException) as raised:
                await main.list_rd_torrents(limit=50, page=1, filter=None)
        self.assertEqual(raised.exception.status_code, 502)

    async def test_rd_torrent_details_returns_constituent_files(self):
        info = {"id": "t1", "status": "downloaded", "links": ["https://example.test/a"], "files": [
            {"id": 1, "path": "folder/a.mkv", "bytes": 123, "selected": 1, "extra": "hidden"},
            {"id": 2, "path": "folder/b.mkv", "bytes": 456, "selected": 0},
        ]}
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)):
            out = await main.get_rd_torrent("t1")
        self.assertEqual(out, {"files": [{"id": 1, "path": "folder/a.mkv", "bytes": 123, "selected": 1, "individually_downloadable": True}]})

    async def test_rd_torrent_file_download_enqueues_direct_task(self):
        info = {
            "id": "t1", "status": "downloaded",
            "files": [{"id": 1, "path": "folder/a.mkv", "selected": 1}, {"id": 2, "path": "folder/b.mkv", "selected": 1}],
            "links": ["https://example.test/a", "https://example.test/b"],
        }
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)), \
             patch.object(main.manager, "register_task", new=AsyncMock()) as register, \
             patch.object(main.manager, "start_task", new=AsyncMock()):
            out = await main.download_rd_torrent_file("t1", 2)
        task = register.await_args.args[0]
        self.assertEqual(out["added"], 1)
        self.assertEqual(task.type, "direct")
        self.assertEqual(task.original_link, "https://example.test/b")
        self.assertEqual(task.name, "folder/b.mkv")

    async def test_rd_torrent_details_marks_playable_files_individually(self):
        info = {
            "id": "t1", "status": "downloaded",
            "files": [
                {"id": 1, "path": "folder/movie.mkv", "selected": 1},
                {"id": 2, "path": "folder/info.nfo", "selected": 1},
            ],
            "links": ["https://example.test/movie", "https://example.test/info"],
        }
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)):
            out = await main.get_rd_torrent("t1")
        self.assertEqual([file["individually_downloadable"] for file in out["files"]], [True, False])

    async def test_rd_torrent_details_selects_files_once(self):
        info = {
            "id": "t1", "status": "downloaded",
            "files": [{"id": i, "path": f"{i}.mkv", "selected": 1} for i in range(100)],
            "links": ["link"] * 100,
        }
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)), \
             patch.object(rd_torrents_router, "_selected_torrent_files", wraps=rd_torrents_router._selected_torrent_files) as selected:
            out = await main.get_rd_torrent("t1")
        self.assertEqual(len(out["files"]), 100)
        self.assertTrue(all(file["individually_downloadable"] for file in out["files"]))
        selected.assert_called_once_with(info)

    async def test_rd_torrent_details_requires_matching_link_count(self):
        info = {"id": "t1", "status": "downloaded", "files": [
            {"id": 1, "path": "movie.mkv"}, {"id": 2, "path": "other.mp4"},
        ], "links": ["only-one"]}
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)):
            out = await main.get_rd_torrent("t1")
        self.assertEqual([file["individually_downloadable"] for file in out["files"]], [False, False])

    async def test_rd_torrent_streaming_returns_real_debrid_urls(self):
        info = {
            "id": "t1", "status": "downloaded",
            "files": [{"id": 1, "path": "folder/movie.mkv", "selected": 1}],
            "links": ["https://example.test/movie"],
        }
        unrestricted = {
            "id": "file-1", "download": "https://rd.example/direct", "streamable": 1,
            "alternative": [{"id": "alt-1", "download": "https://rd.example/alt", "type": "1080p"}],
        }
        media_infos = {"type": "movie", "details": {"audio": {}, "subtitles": {}}}
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)), \
             patch.object(rd_api, "unrestrict_link", new=AsyncMock(return_value=unrestricted)) as unrestrict, \
             patch.object(rd_api, "get_streaming_media_infos", new=AsyncMock(return_value=media_infos)):
            out = await main.get_rd_torrent_file_streaming("t1", 1)
        unrestrict.assert_awaited_once_with("https://example.test/movie")
        self.assertEqual(out["streaming_url"], "https://real-debrid.com/streaming-file-1")
        self.assertEqual(out["media_infos"], media_infos)

    async def test_rd_torrent_file_download_rejects_archive_selection(self):
        info = {
            "id": "t1", "status": "downloaded",
            "files": [{"id": 1, "path": "info.txt", "selected": 1}, {"id": 2, "path": "episode.mkv", "selected": 1}],
            "links": ["https://example.test/archive"],
        }
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)):
            with self.assertRaises(HTTPException) as raised:
                await main.download_rd_torrent_file("t1", 1)
        self.assertEqual(raised.exception.status_code, 409)

    async def test_rd_torrent_file_download_rejects_unselected_file(self):
        info = {
            "id": "t1", "status": "downloaded",
            "files": [{"id": 1, "path": "folder/a.mkv", "selected": 0}],
            "links": ["https://example.test/a"],
        }
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)):
            with self.assertRaises(HTTPException) as raised:
                await main.download_rd_torrent_file("t1", 1)
        self.assertEqual(raised.exception.status_code, 404)

    async def test_rd_torrent_file_download_rejects_multipart_rar(self):
        info = {
            "id": "t1", "status": "downloaded",
            "files": [
                {"id": 1, "path": "release.part01.rar", "selected": 1},
                {"id": 2, "path": "release.part02.rar", "selected": 1},
            ],
            "links": ["https://example.test/part1", "https://example.test/part2"],
        }
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)):
            with self.assertRaises(HTTPException) as raised:
                await main.download_rd_torrent_file("t1", 1)
        self.assertEqual(raised.exception.status_code, 409)

    async def test_import_rd_torrent_enqueues_one_bundled_torrent(self):
        info = {"id": "t1", "filename": "pack", "status": "downloaded",
                "links": ["https://example.test/a", "https://example.test/b"]}
        started = []
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)), \
             patch.object(main.manager, "register_task", new=AsyncMock()) as register, \
             patch.object(main.manager, "start_task", new=AsyncMock(side_effect=lambda task_id: started.append(task_id))):
            out = await main.import_rd_torrent("t1")
        self.assertEqual(out["added"], 1)
        self.assertEqual(len(out["ids"]), 1)
        self.assertEqual(register.await_count, 1)
        self.assertEqual(started, out["ids"])
        task = register.await_args.args[0]
        self.assertEqual(task.type, "magnet")
        self.assertEqual(task.original_link, "rd://t1")
        self.assertEqual(task.rd_id, "t1")
        self.assertEqual(task.name, "pack")

    async def test_import_rd_torrent_rejects_undownloaded(self):
        info = {"id": "t1", "status": "downloading", "links": []}
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value=info)):
            with self.assertRaises(HTTPException) as raised:
                await main.import_rd_torrent("t1")
        self.assertEqual(raised.exception.status_code, 409)

    async def test_import_rd_torrent_maps_missing_torrent(self):
        with patch.object(rd_api, "get_torrent_info", new=AsyncMock(return_value={"error": "unknown resource", "status_code": 404})):
            with self.assertRaises(HTTPException) as raised:
                await main.import_rd_torrent("missing")
        self.assertEqual(raised.exception.status_code, 404)

    async def test_delete_rd_torrent_success(self):
        with patch.object(rd_api, "rd_request", new=AsyncMock(return_value={"success": True, "status_code": 204})):
            out = await main.delete_rd_torrent("t1")
        self.assertEqual(out, {"success": True, "id": "t1"})

    async def test_delete_rd_torrent_maps_not_found(self):
        with patch.object(rd_api, "rd_request", new=AsyncMock(return_value={"error": "unknown resource", "status_code": 404})):
            with self.assertRaises(HTTPException) as raised:
                await main.delete_rd_torrent("missing")
        self.assertEqual(raised.exception.status_code, 404)

    async def test_select_torrent_files_sends_comma_separated_ids(self):
        calls = []

        async def fake_request(endpoint, method="GET", params=None, data=None):
            calls.append((endpoint, method, data))
            return {"success": True, "status_code": 204}

        original = rd_api.rd_request
        rd_api.rd_request = fake_request
        try:
            self.assertTrue(await rd_api.select_torrent_files("torrent-1", [4, 9]))
        finally:
            rd_api.rd_request = original
        self.assertEqual(calls, [("/torrents/selectFiles/torrent-1", "POST", {"files": "4,9"})])


if __name__ == "__main__":
    unittest.main()
