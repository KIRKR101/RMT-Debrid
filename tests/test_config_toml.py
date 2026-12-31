import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

# Mirror test_core: pin env BEFORE importing config so the engine and config
# resolution never touch the real repo files, regardless of import order.
TEST_ROOT = tempfile.mkdtemp(prefix="rmt-toml-test-")
os.environ["CONFIG_FILE"] = os.path.join(TEST_ROOT, "config.toml")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(TEST_ROOT, "downloads.db")
os.environ["RD_API_KEY"] = "test-token"
os.environ["DOWNLOAD_FOLDER"] = os.path.join(TEST_ROOT, "downloads")

import config as config_module  # noqa: E402


class TomlConfigTests(unittest.TestCase):
    def setUp(self):
        self._globals = {
            name: getattr(config_module, name)
            for name in (
                "RD_API_KEY", "DOWNLOAD_FOLDER", "FOLDER_PRESETS", "MAX_CONCURRENT_DOWNLOADS",
                "WEBHOOK_URL", "WEBHOOK_TOKEN", "WEBHOOK_EVENTS",
                "TORRENTIO_FILTER", "TORRENTIO_URL",
                "_CONFIG_PATH",
            )
        }
        self._saved = dict(config_module._saved)
        self.addCleanup(self._restore)

    def _restore(self):
        for name, value in self._globals.items():
            setattr(config_module, name, value)
        config_module._saved.clear()
        config_module._saved.update(self._saved)

    def test_normalize_keeps_canonical_keys(self):
        out = config_module._normalize_keys({
            "rd_api_key": "key", "download_folder": "/tmp/x",
            "max_concurrent": 5, "webhook_events": ["download.completed"],
        })
        self.assertEqual(out, {
            "rd_api_key": "key", "download_folder": "/tmp/x",
            "max_concurrent": 5, "webhook_events": ["download.completed"],
        })

    def test_env_beats_config_file(self):
        with patch.object(config_module, "_saved", {"rd_api_key": "file-key"}):
            with patch.dict(os.environ, {"RD_API_KEY": "env-key"}):
                self.assertEqual(config_module._setting("rd_api_key"), "env-key")

    def test_file_beats_code_default(self):
        with patch.object(config_module, "_saved", {"max_concurrent": "7"}):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("MAX_CONCURRENT", None)
                os.environ.pop("MAX_CONCURRENT_DOWNLOADS", None)
                self.assertEqual(config_module._setting("max_concurrent", "3"), "7")

    def test_explicit_path_wins_resolution(self):
        with patch.dict(os.environ, {"RMT_CONFIG_FILE": "/tmp/custom/config.toml"}):
            self.assertEqual(
                config_module._resolve_config_path(), Path("/tmp/custom/config.toml")
            )

    def test_non_toml_override_is_stored_as_toml(self):
        with patch.dict(os.environ, {"RMT_CONFIG_FILE": "/tmp/custom/settings.json"}):
            self.assertEqual(
                config_module._resolve_config_path(), Path("/tmp/custom/settings.toml")
            )

    def test_update_settings_round_trips_toml(self):
        tmp = Path(tempfile.mkdtemp(prefix="rmt-toml-"))
        downloads = tmp / "downloads"
        with patch.object(config_module, "_CONFIG_PATH", tmp / "config.toml"):
            result = config_module.update_settings(
                rd_api_key="toml-test-key", download_folder=str(downloads),
                max_concurrent_downloads=4, app_password="household",
                prowlarr_url="http://prowlarr:9696", prowlarr_api_key="prowlarr-secret",
                torrentio_url="https://torrentio.strem.fun",
            )
        self.assertTrue(result["rd_api_key_set"])
        self.assertTrue(result["auth_configured"])
        self.assertEqual(result["prowlarr_url"], "http://prowlarr:9696")
        self.assertTrue(result["prowlarr_api_key_set"])
        import tomli

        with open(tmp / "config.toml", "rb") as handle:
            stored = tomli.load(handle)
        self.assertEqual(stored["rd_api_key"], "toml-test-key")
        self.assertEqual(stored["max_concurrent"], 4)
        self.assertIsInstance(stored["webhook_events"], list)
        self.assertEqual(stored["app_password"], "household")
        self.assertEqual(stored["prowlarr_api_key"], "prowlarr-secret")

    def test_update_settings_rejects_bad_prowlarr_url(self):
        tmp = Path(tempfile.mkdtemp(prefix="rmt-toml-"))
        with patch.object(config_module, "_CONFIG_PATH", tmp / "config.toml"):
            with self.assertRaises(ValueError):
                config_module.update_settings(
                    rd_api_key="toml-test-key",
                    download_folder=str(tmp / "downloads"),
                    prowlarr_url="not-a-url",
                )

    def test_torrentio_secrets_are_hidden_and_preserved_when_filter_changes(self):
        tmp = Path(tempfile.mkdtemp(prefix="rmt-toml-"))
        with patch.object(config_module, "_CONFIG_PATH", tmp / "config.toml"), \
             patch.dict(os.environ, {"TORRENTIO_FILTER": ""}):
            os.environ.pop("TORRENTIO_FILTER")
            first = config_module.update_settings(
                rd_api_key="key", download_folder=str(tmp / "downloads"),
                torrentio_filter="sort=quality|realdebrid=private-token|qualityfilter=cam",
            )
            self.assertEqual(first["torrentio_filter"], "sort=quality|qualityfilter=cam")
            self.assertTrue(first["torrentio_credentials_set"])
            second = config_module.update_settings(torrentio_filter="sort=seeders")
            self.assertEqual(second["torrentio_filter"], "sort=seeders")
            self.assertTrue(second["torrentio_credentials_set"])
            self.assertEqual(config_module.TORRENTIO_FILTER, "sort=seeders|realdebrid=private-token")

    def test_folder_presets_round_trip_and_preserve_on_other_updates(self):
        tmp = Path(tempfile.mkdtemp(prefix="rmt-presets-"))
        unmounted_nas = tmp / "unmounted-nas"
        presets = [
            {"name": "Downloads", "path": str(tmp / "downloads")},
            {"name": "Archives", "path": str(tmp / "archives")},
            {"name": "NAS", "path": str(unmounted_nas)},
        ]
        with patch.object(config_module, "_CONFIG_PATH", tmp / "config.toml"):
            first = config_module.update_settings(
                rd_api_key="key",
                download_folder=str(tmp / "downloads"),
                folder_presets=presets,
            )
            self.assertEqual(first["folder_presets"], presets)
            # Preset paths must not be auto-created (e.g. unmounted NAS shares).
            self.assertFalse(unmounted_nas.exists())

            # Updating another setting without passing folder_presets preserves them.
            second = config_module.update_settings(max_concurrent_downloads=5)
            self.assertEqual(second["folder_presets"], presets)

            # Passing an empty list clears presets.
            third = config_module.update_settings(folder_presets=[])
            self.assertEqual(third["folder_presets"], [])

    def test_folder_presets_validation_rejects_invalid_entries(self):
        tmp = Path(tempfile.mkdtemp(prefix="rmt-presets-invalid-"))
        with patch.object(config_module, "_CONFIG_PATH", tmp / "config.toml"):
            with self.assertRaises(ValueError):
                config_module.update_settings(
                    rd_api_key="key",
                    download_folder=str(tmp / "downloads"),
                    folder_presets=[{"name": "   ", "path": "/tmp/a"}],
                )
            with self.assertRaises(ValueError):
                config_module.update_settings(
                    rd_api_key="key",
                    download_folder=str(tmp / "downloads"),
                    folder_presets=[
                        {"name": "NAS", "path": "/mnt/nas1"},
                        {"name": "nas", "path": "/mnt/nas2"},
                    ],
                )
            with self.assertRaises(ValueError):
                config_module.update_settings(
                    rd_api_key="key",
                    download_folder=str(tmp / "downloads"),
                    folder_presets=[{"name": "Bad", "path": "/mnt/\x00nas"}],
                )


class SetupEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._globals = {
            name: getattr(config_module, name)
            for name in (
                "RD_API_KEY", "DOWNLOAD_FOLDER", "FOLDER_PRESETS", "MAX_CONCURRENT_DOWNLOADS",
                "WEBHOOK_URL", "WEBHOOK_TOKEN", "WEBHOOK_EVENTS", "APP_PASSWORD",
                "PROWLARR_URL", "PROWLARR_API_KEY", "PROWLARR_RESULT_LIMIT",
                "TORRENTIO_URL", "TORRENTIO_FILTER",
                "_CONFIG_PATH",
            )
        }
        self._saved = dict(config_module._saved)
        self.addCleanup(self._restore)

    def _restore(self):
        for name, value in self._globals.items():
            setattr(config_module, name, value)
        config_module._saved.clear()
        config_module._saved.update(self._saved)

    async def test_setup_persists_full_payload(self):
        import main

        tmp = Path(tempfile.mkdtemp(prefix="rmt-setup-"))
        with patch.object(config_module, "RD_API_KEY", ""), \
             patch.object(config_module, "_CONFIG_PATH", tmp / "config.toml"):
            out = await main.setup(main.SetupRequest(
                rd_api_key="setup-key", app_password="household",
                prowlarr_url="http://prowlarr:9696",
                download_folder=str(tmp / "downloads"),
            ))
        self.assertFalse(out["setup_required"])
        self.assertTrue(out["auth_configured"])
        self.assertEqual(config_module.APP_PASSWORD, "household")
        self.assertEqual(config_module.PROWLARR_URL, "http://prowlarr:9696")

    async def test_setup_check_rd_reports_account(self):
        import main
        import rd_api

        payload = {"username": "homelab", "type": "premium", "expiration": "2027-01-01", "points": 100}
        with patch.object(config_module, "is_configured", return_value=False), \
             patch.object(rd_api, "validate_token", new=AsyncMock(return_value=payload)):
            out = await main.setup_check_rd(main.RdKeyCheck(rd_api_key="good-key"))
        self.assertEqual(out["username"], "homelab")
        self.assertEqual(out["type"], "premium")

    async def test_setup_check_rd_rejects_bad_key(self):
        import main
        import rd_api
        from fastapi import HTTPException

        with patch.object(config_module, "is_configured", return_value=False), \
             patch.object(rd_api, "validate_token",
                          new=AsyncMock(return_value={"error": "bad", "status_code": 401})):
            with self.assertRaises(HTTPException) as raised:
                await main.setup_check_rd(main.RdKeyCheck(rd_api_key="bad-key"))
        self.assertEqual(raised.exception.status_code, 401)

    async def test_setup_helpers_lock_once_configured(self):
        import main
        from fastapi import HTTPException

        with patch.object(config_module, "is_configured", return_value=True):
            with self.assertRaises(HTTPException):
                await main.setup_check_rd(main.RdKeyCheck(rd_api_key="key"))
            with self.assertRaises(HTTPException):
                await main.setup_test_webhook(main.TestWebhookRequest(url="https://example.test/hook"))

    async def test_setup_test_webhook_delivers(self):
        import main
        from routers import settings as settings_router

        with patch.object(config_module, "is_configured", return_value=False), \
             patch.object(settings_router, "_deliver_test_webhook", new=AsyncMock()) as deliver:
            out = await main.setup_test_webhook(main.TestWebhookRequest(url="https://example.test/hook"))
        self.assertEqual(out, {"success": True})
        deliver.assert_awaited_once_with("https://example.test/hook")

    async def test_settings_endpoint_saves_folder_presets(self):
        from routers import settings as settings_router

        tmp = Path(tempfile.mkdtemp(prefix="rmt-settings-presets-"))
        with patch.object(config_module, "_CONFIG_PATH", tmp / "config.toml"):
            out = await settings_router.update_settings(
                settings_router.SettingsUpdate(
                    rd_api_key="key",
                    download_folder=str(tmp / "downloads"),
                    folder_presets=[
                        settings_router.FolderPreset(name="Downloads", path=str(tmp / "downloads")),
                        settings_router.FolderPreset(name="Archives", path=str(tmp / "archives")),
                    ],
                ),
                auth=None,
            )
        self.assertEqual(
            out["folder_presets"],
            [
                {"name": "Downloads", "path": str(tmp / "downloads")},
                {"name": "Archives", "path": str(tmp / "archives")},
            ],
        )


class ValidateTokenTests(unittest.IsolatedAsyncioTestCase):
    async def test_validate_token_rejects_unauthorized(self):
        import rd_api

        response = AsyncMock()
        response.status_code = 401
        client = AsyncMock()
        client.get.return_value = response
        with patch.object(rd_api, "http_client", client):
            out = await rd_api.validate_token("bad-key")
        self.assertIn("error", out)
        self.assertEqual(out["status_code"], 401)

    async def test_validate_token_returns_user(self):
        import rd_api
        from unittest.mock import MagicMock

        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"username": "homelab", "type": "premium"}
        client = AsyncMock()
        client.get.return_value = response
        with patch.object(rd_api, "http_client", client):
            out = await rd_api.validate_token("good-key")
        self.assertEqual(out["username"], "homelab")


if __name__ == "__main__":
    unittest.main()
