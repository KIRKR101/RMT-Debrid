import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
from sqlalchemy import text
from sqlmodel import create_engine

_test_root = tempfile.mkdtemp(prefix="rmt-migrations-")
os.environ.setdefault("CONFIG_FILE", os.path.join(_test_root, "config.toml"))
os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(_test_root, "downloads.db"))
os.environ.setdefault("RD_API_KEY", "test-token")
os.environ.setdefault("DOWNLOAD_FOLDER", os.path.join(_test_root, "downloads"))

import config
import database
import main
from models import DownloadTask


class SchemaMigrationTests(unittest.TestCase):
    def test_fresh_db_applies_migrations_and_creates_indexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = create_engine(f"sqlite:///{os.path.join(tmp, 'fresh.db')}")
            database.create_db_and_tables(eng)
            self.assertEqual(database.get_schema_version(eng), database.LATEST_SCHEMA_VERSION)
            with eng.connect() as conn:
                indexes = {
                    row[1]
                    for row in conn.execute(text("PRAGMA index_list(downloadtask)")).fetchall()
                }
            self.assertIn("ix_downloadtask_status", indexes)
            self.assertIn("ix_downloadtask_added_time", indexes)
            self.assertIn("ix_downloadtask_status_added_time", indexes)
            # Re-running migrations is idempotent.
            self.assertEqual(database.run_migrations(eng), database.LATEST_SCHEMA_VERSION)

    def test_legacy_db_missing_columns_and_indexes_upgrades_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = create_engine(f"sqlite:///{os.path.join(tmp, 'legacy.db')}")
            with eng.connect() as conn:
                conn.execute(
                    text(
                        "CREATE TABLE downloadtask ("
                        "id VARCHAR PRIMARY KEY, "
                        "type VARCHAR NOT NULL, "
                        "original_link VARCHAR NOT NULL, "
                        "name VARCHAR NOT NULL, "
                        "status VARCHAR NOT NULL, "
                        "progress FLOAT NOT NULL, "
                        "speed_mbps FLOAT NOT NULL, "
                        "size_mb FLOAT NOT NULL, "
                        "added_time FLOAT NOT NULL"
                        ")"
                    )
                )
                conn.commit()
            database.create_db_and_tables(eng)
            self.assertEqual(database.get_schema_version(eng), database.LATEST_SCHEMA_VERSION)
            with eng.connect() as conn:
                columns = {
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(downloadtask)")).fetchall()
                }
                indexes = {
                    row[1]
                    for row in conn.execute(text("PRAGMA index_list(downloadtask)")).fetchall()
                }
            self.assertIn("download_to_server", columns)
            self.assertIn("retry_count", columns)
            self.assertIn("ix_downloadtask_status", indexes)
            self.assertIn("ix_downloadtask_added_time", indexes)


class PaginationTests(unittest.IsolatedAsyncioTestCase):
    async def test_v1_downloads_and_history_pagination(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = create_engine(f"sqlite:///{os.path.join(tmp, 'page.db')}")
            database.create_db_and_tables(eng)
            with patch.object(database, "engine", eng), \
                 patch.object(config, "APP_PASSWORD", ""), \
                 patch.object(main.manager, "tasks", {}):
                for i in range(5):
                    database.save_task(
                        DownloadTask(
                            id=f"done-{i}",
                            type="http",
                            original_link=f"https://example.test/{i}",
                            name=f"Done {i}",
                            status="completed",
                            added_time=1000.0 + i,
                        )
                    )
                database.save_task(
                    DownloadTask(
                        id="active-1",
                        type="http",
                        original_link="https://example.test/active",
                        name="Active 1",
                        status="downloading",
                        added_time=2000.0,
                    )
                )
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=main.app), base_url="http://test"
                ) as client:
                    # /api/v1/downloads pagination
                    p1 = (await client.get("/api/v1/downloads?limit=2&offset=0")).json()
                    self.assertEqual([d["id"] for d in p1["downloads"]], ["active-1", "done-4"])
                    self.assertEqual(p1["total"], 6)
                    self.assertTrue(p1["has_more"])

                    p2 = (await client.get("/api/v1/downloads?limit=2&offset=4")).json()
                    self.assertEqual([d["id"] for d in p2["downloads"]], ["done-1", "done-0"])
                    self.assertFalse(p2["has_more"])

                    # /api/downloads/history pagination & time range filter
                    h1 = (await client.get("/api/downloads/history?limit=2&offset=0")).json()
                    self.assertEqual([d["id"] for d in h1["downloads"]], ["done-4", "done-3"])
                    self.assertEqual(h1["total"], 5)
                    self.assertTrue(h1["has_more"])

                    h_range = (
                        await client.get("/api/downloads/history?from_time=1001&to_time=1004")
                    ).json()
                    self.assertEqual([d["id"] for d in h_range["downloads"]], ["done-3", "done-2", "done-1"])
                    self.assertEqual(h_range["total"], 3)
                    self.assertFalse(h_range["has_more"])
