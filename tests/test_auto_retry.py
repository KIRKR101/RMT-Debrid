import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

TEST_ROOT = tempfile.mkdtemp(prefix="rmt-retry-test-")
os.environ.setdefault("CONFIG_FILE", os.path.join(TEST_ROOT, "config.toml"))
os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(TEST_ROOT, "downloads.db"))
os.environ.setdefault("RD_API_KEY", "test-token")
os.environ.setdefault("DOWNLOAD_FOLDER", os.path.join(TEST_ROOT, "downloads"))

import config  # noqa: E402
import httpx  # noqa: E402
from downloader import (  # noqa: E402
    DownloadManager,
    compute_retry_delay,
    is_retryable_download_error,
)
from models import DownloadTask, RuntimeState  # noqa: E402
from routers import settings as settings_router  # noqa: E402


class _FailingStream(httpx.AsyncByteStream):
    def __init__(self, first_chunk: bytes, request: httpx.Request):
        self._first_chunk = first_chunk
        self._request = request

    async def __aiter__(self):
        yield self._first_chunk
        raise httpx.ReadError("Connection dropped mid-stream", request=self._request)


class RetryClassificationTests(unittest.TestCase):
    def _status_error(self, status_code: int, headers=None) -> httpx.HTTPStatusError:
        request = httpx.Request("GET", "https://example.test/file")
        response = httpx.Response(status_code, headers=headers or {}, request=request)
        return httpx.HTTPStatusError(f"HTTP {status_code}", request=request, response=response)

    def test_retryable_errors_classified_correctly(self):
        req = httpx.Request("GET", "https://example.test/file")
        self.assertTrue(is_retryable_download_error(httpx.ConnectError("refused", request=req)))
        self.assertTrue(is_retryable_download_error(httpx.ReadTimeout("timeout", request=req)))
        self.assertTrue(is_retryable_download_error(httpx.RemoteProtocolError("reset", request=req)))
        self.assertTrue(is_retryable_download_error(httpx.ReadError("dropped", request=req)))
        self.assertTrue(is_retryable_download_error(self._status_error(429)))
        self.assertTrue(is_retryable_download_error(self._status_error(500)))
        self.assertTrue(is_retryable_download_error(self._status_error(502)))
        self.assertTrue(is_retryable_download_error(self._status_error(503)))
        self.assertTrue(is_retryable_download_error(self._status_error(504)))

    def test_non_retryable_errors_classified_correctly(self):
        req = httpx.Request("GET", "https://example.test/file")
        self.assertFalse(is_retryable_download_error(self._status_error(400)))
        self.assertFalse(is_retryable_download_error(self._status_error(401)))
        self.assertFalse(is_retryable_download_error(self._status_error(403)))
        self.assertFalse(is_retryable_download_error(self._status_error(404)))
        self.assertFalse(is_retryable_download_error(self._status_error(410)))
        self.assertFalse(is_retryable_download_error(httpx.UnsupportedProtocol("ftp", request=req)))
        self.assertFalse(is_retryable_download_error(httpx.TooManyRedirects("loop", request=req)))
        self.assertFalse(is_retryable_download_error(httpx.InvalidURL("bad")))
        self.assertFalse(is_retryable_download_error(OSError("disk full")))

    def test_exponential_backoff_and_retry_after(self):
        req = httpx.Request("GET", "https://example.test/file")
        err = httpx.ConnectError("refused", request=req)
        with patch.object(config, "AUTO_RETRY_BACKOFF_SECONDS", 5.0), \
             patch.object(config, "AUTO_RETRY_MAX_BACKOFF_SECONDS", 30.0):
            self.assertEqual(compute_retry_delay(1, err), 5.0)
            self.assertEqual(compute_retry_delay(2, err), 10.0)
            self.assertEqual(compute_retry_delay(3, err), 20.0)
            self.assertEqual(compute_retry_delay(4, err), 30.0)

            err_429 = self._status_error(429, headers={"Retry-After": "12"})
            self.assertEqual(compute_retry_delay(1, err_429), 12.0)

            err_huge = self._status_error(429, headers={"Retry-After": "9999"})
            self.assertEqual(compute_retry_delay(1, err_huge), 30.0)

            future = datetime.now(timezone.utc) + timedelta(seconds=15)
            err_date = self._status_error(503, headers={"Retry-After": format_datetime(future, usegmt=True)})
            delay = compute_retry_delay(1, err_date)
            self.assertGreaterEqual(delay, 10.0)
            self.assertLessEqual(delay, 20.0)


class AutoRetryDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_transient_transport_error_and_succeeds(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise httpx.RemoteProtocolError("Server disconnected", request=request)
            return httpx.Response(200, content=b"recovered", headers={"content-length": "9"})

        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="retry-transport", type="http", original_link="https://example.test/file.bin", download_folder=folder)
            manager = DownloadManager()
            manager.runtime_states[task.id] = RuntimeState()
            statuses = []
            manager.update_callback = AsyncMock(side_effect=lambda t: statuses.append(t.status))
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            with patch("downloader.httpx.AsyncClient", return_value=client), \
                 patch("downloader.save_task"), \
                 patch.object(config, "AUTO_RETRY_MAX", 3), \
                 patch.object(config, "AUTO_RETRY_BACKOFF_SECONDS", 0.0), \
                 patch.object(config, "AUTO_RETRY_MAX_BACKOFF_SECONDS", 0.0):
                await manager.process_http_link(task)

            self.assertEqual(attempts, 3)
            self.assertEqual(task.status, "completed")
            self.assertEqual(task.retry_count, 2)
            self.assertIsNotNone(task.last_retry_time)
            self.assertIsNone(task.error_message)
            self.assertIn("retrying", statuses)
            with open(os.path.join(folder, "file.bin"), "rb") as handle:
                self.assertEqual(handle.read(), b"recovered")

    async def test_retries_429_and_5xx_then_succeeds(self):
        responses = [
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(503),
            httpx.Response(200, content=b"ok", headers={"content-length": "2"}),
        ]
        calls = 0

        def handler(request):
            nonlocal calls
            resp = responses[calls]
            calls += 1
            return resp

        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="retry-http-codes", type="http", original_link="https://example.test/data.txt", download_folder=folder)
            manager = DownloadManager()
            manager.runtime_states[task.id] = RuntimeState()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            with patch("downloader.httpx.AsyncClient", return_value=client), \
                 patch("downloader.save_task"), \
                 patch.object(config, "AUTO_RETRY_MAX", 3), \
                 patch.object(config, "AUTO_RETRY_BACKOFF_SECONDS", 0.0), \
                 patch.object(config, "AUTO_RETRY_MAX_BACKOFF_SECONDS", 0.0):
                await manager.process_http_link(task)

            self.assertEqual(calls, 3)
            self.assertEqual(task.status, "completed")
            self.assertEqual(task.retry_count, 2)
            self.assertIsNotNone(task.last_retry_time)
            self.assertIsNone(task.error_message)

    async def test_does_not_retry_404(self):
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            return httpx.Response(404)

        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="no-retry-404", type="http", original_link="https://example.test/missing.txt", download_folder=folder)
            manager = DownloadManager()
            manager.runtime_states[task.id] = RuntimeState()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            with patch("downloader.httpx.AsyncClient", return_value=client), \
                 patch("downloader.save_task"), \
                 patch.object(config, "AUTO_RETRY_MAX", 3), \
                 patch.object(config, "AUTO_RETRY_BACKOFF_SECONDS", 0.0):
                await manager.process_http_link(task)

            self.assertEqual(calls, 1)
            self.assertEqual(task.status, "failed")
            self.assertEqual(task.retry_count, 0)
            self.assertIsNone(task.last_retry_time)

    async def test_exhausted_retries_marks_failed(self):
        calls = 0

        def handler(request):
            nonlocal calls
            calls += 1
            return httpx.Response(503)

        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="retry-exhausted", type="http", original_link="https://example.test/down.bin", download_folder=folder)
            manager = DownloadManager()
            manager.runtime_states[task.id] = RuntimeState()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            with patch("downloader.httpx.AsyncClient", return_value=client), \
                 patch("downloader.save_task"), \
                 patch("downloader.CHUNK_SIZE", 6), \
                 patch.object(config, "AUTO_RETRY_MAX", 2), \
                 patch.object(config, "AUTO_RETRY_BACKOFF_SECONDS", 0.0), \
                 patch.object(config, "AUTO_RETRY_MAX_BACKOFF_SECONDS", 0.0):
                await manager.process_http_link(task)

            self.assertEqual(calls, 3)
            self.assertEqual(task.status, "failed")
            self.assertEqual(task.retry_count, 2)
            self.assertIsNotNone(task.last_retry_time)
            self.assertIn("HTTP 503", task.error_message)

    async def test_resumes_partial_file_after_mid_stream_read_error(self):
        seen_ranges = []

        def handler(request):
            seen_ranges.append(request.headers.get("range"))
            if len(seen_ranges) == 1:
                return httpx.Response(
                    200,
                    headers={"content-length": "11"},
                    stream=_FailingStream(b"hello ", request),
                )
            return httpx.Response(
                206,
                content=b"world",
                headers={"content-length": "5", "content-range": "bytes 6-10/11"},
            )

        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="retry-resume", type="http", original_link="https://example.test/partial.txt", download_folder=folder)
            manager = DownloadManager()
            manager.runtime_states[task.id] = RuntimeState()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            with patch("downloader.httpx.AsyncClient", return_value=client), \
                 patch("downloader.save_task"), \
                 patch("downloader.CHUNK_SIZE", 6), \
                 patch.object(config, "AUTO_RETRY_MAX", 2), \
                 patch.object(config, "AUTO_RETRY_BACKOFF_SECONDS", 0.0), \
                 patch.object(config, "AUTO_RETRY_MAX_BACKOFF_SECONDS", 0.0):
                await manager.process_http_link(task)

            self.assertEqual(seen_ranges, [None, "bytes=6-"])
            self.assertEqual(task.status, "completed")
            self.assertEqual(task.retry_count, 1)
            with open(os.path.join(folder, "partial.txt"), "rb") as handle:
                self.assertEqual(handle.read(), b"hello world")

    async def test_cancel_during_retry_backoff_exits_promptly(self):
        retrying_started = asyncio.Event()

        def handler(request):
            return httpx.Response(503)

        async def on_update(task):
            if task.status == "retrying":
                retrying_started.set()

        with tempfile.TemporaryDirectory() as folder:
            task = DownloadTask(id="retry-cancel", type="http", original_link="https://example.test/slow.bin", download_folder=folder)
            manager = DownloadManager()
            manager.tasks[task.id] = task
            manager.runtime_states[task.id] = RuntimeState()
            manager.update_callback = on_update
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            with patch("downloader.httpx.AsyncClient", return_value=client), \
                 patch("downloader.save_task"), \
                 patch.object(config, "AUTO_RETRY_MAX", 3), \
                 patch.object(config, "AUTO_RETRY_BACKOFF_SECONDS", 30.0), \
                 patch.object(config, "AUTO_RETRY_MAX_BACKOFF_SECONDS", 60.0):
                worker = asyncio.create_task(manager.process_http_link(task))
                await asyncio.wait_for(retrying_started.wait(), timeout=2.0)
                await manager.cancel_task(task.id)
                await asyncio.wait_for(worker, timeout=2.0)

            self.assertEqual(task.status, "cancelled")
            self.assertEqual(task.retry_count, 1)


class AutoRetryConfigTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._globals = {
            name: getattr(config, name)
            for name in (
                "RD_API_KEY", "DOWNLOAD_FOLDER", "MAX_CONCURRENT_DOWNLOADS",
                "AUTO_RETRY_MAX", "AUTO_RETRY_BACKOFF_SECONDS", "AUTO_RETRY_MAX_BACKOFF_SECONDS",
                "_CONFIG_PATH",
            )
        }
        self._saved = dict(config._saved)
        self.addCleanup(self._restore)

    def _restore(self):
        for name, value in self._globals.items():
            setattr(config, name, value)
        config._saved.clear()
        config._saved.update(self._saved)

    async def test_settings_round_trip_and_zero_retries(self):
        tmp = Path(tempfile.mkdtemp(prefix="rmt-retry-cfg-"))
        with patch.object(config, "_CONFIG_PATH", tmp / "config.toml"):
            out = await settings_router.update_settings(
                settings_router.SettingsUpdate(
                    rd_api_key="key",
                    download_folder=str(tmp / "downloads"),
                    auto_retry_max=0,
                    auto_retry_backoff_seconds=2,
                    auto_retry_max_backoff_seconds=15,
                ),
                auth=None,
            )
            self.assertEqual(out["auto_retry_max"], 0)
            self.assertEqual(out["auto_retry_backoff_seconds"], 2.0)
            self.assertEqual(out["auto_retry_max_backoff_seconds"], 15.0)

            # Subsequent update without auto_retry_max preserves 0 (not reset to default 3).
            out2 = await settings_router.update_settings(
                settings_router.SettingsUpdate(max_concurrent_downloads=4),
                auth=None,
            )
            self.assertEqual(out2["auto_retry_max"], 0)

            with self.assertRaises(ValueError):
                config.update_settings(
                    auto_retry_backoff_seconds=30,
                    auto_retry_max_backoff_seconds=10,
                )


if __name__ == "__main__":
    unittest.main()
