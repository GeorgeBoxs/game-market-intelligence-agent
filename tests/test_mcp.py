"""MCP transport and permission boundaries. No tokens or provider calls."""

import importlib.util
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import patch

from chartharbor import db, mcp_server
from chartharbor.models import Entry, Snapshot


class ReadOnlyTests(unittest.TestCase):
    def test_existing_database_is_read_only_even_if_query_only_is_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample #1.sqlite"
            with closing(sqlite3.connect(path)) as writable:
                writable.execute("CREATE TABLE sample (n INTEGER)")

            def attempt_write(conn):
                self.assertEqual(conn.execute("PRAGMA query_only").fetchone()[0], 1)
                conn.execute("PRAGMA query_only=OFF")
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("INSERT INTO sample VALUES (1)")
                return []

            self.assertEqual(mcp_server._read(path, attempt_write)["data"], [])

    def test_missing_database_is_neither_created_nor_disclosed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "missing.sqlite"
            with self.assertRaises(ValueError) as error:
                mcp_server._read(path, lambda conn: [])
            self.assertNotIn(path.name, str(error.exception))
            self.assertFalse(path.exists())

    def test_result_limits_and_untrusted_text_warning(self):
        answer = mcp_server._result([{"name": "a" * 800}] * 200)
        self.assertIn("untrusted", answer["notice"])
        self.assertTrue(answer["truncated"])
        self.assertEqual(len(answer["data"]), 100)
        self.assertEqual(len(answer["data"][0]["name"]), 256)

    def test_missing_extra_has_an_actionable_message(self):
        with patch.dict(sys.modules, {"mcp.server.fastmcp": None}):
            with self.assertRaisesRegex(ValueError, "pip install"):
                mcp_server.build_server(Path("unused"))

    def test_serve_only_uses_stdio(self):
        with patch.object(mcp_server, "build_server") as build:
            mcp_server.serve(Path("unused"))
            build.return_value.run.assert_called_once_with(transport="stdio")


@unittest.skipUnless(importlib.util.find_spec("mcp"), "Optional MCP SDK is absent")
class SDKTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sample.sqlite"
        self.server = mcp_server.build_server(self.path)

    async def call(self, name, **kwargs):
        result = await self.server.call_tool(name, kwargs)
        structured = result[1] if isinstance(result, tuple) else result
        return structured["data"]

    async def test_only_read_only_tools_are_exposed(self):
        tools = await self.server.list_tools()
        self.assertEqual(
            {tool.name for tool in tools},
            {
                "list_charts",
                "chart_movers",
                "game_profile",
                "market_brief",
                "cross_market_movers",
                "creative_evidence",
                "gameplay_summary",
            },
        )
        for tool in tools:
            self.assertTrue(tool.annotations.readOnlyHint)
            self.assertFalse(tool.annotations.openWorldHint)
            self.assertFalse(set(tool.inputSchema["properties"]) & {"path", "sql", "db_path"})

    async def test_all_tools_query_local_snapshots(self):
        def chart(day, ids):
            entries = tuple(
                Entry(str(i), f"Parcel {i}", "Parcel Studio", rank) for rank, i in enumerate(ids, 1)
            )
            return Snapshot("sample", "ios", "CA", "games", date(2024, 8, day), 7, entries)

        with closing(db.connect(self.path)) as conn:
            db.save_charts(conn, [chart(1, range(1, 8)), chart(8, [2, 3, 4, 5, 6, 7, 1])])

        charts = await self.call("list_charts")
        self.assertEqual(await self.call("creative_evidence"), [])
        self.assertEqual(await self.call("gameplay_summary", store="ios", app_id="1"), [])
        self.assertEqual(charts[0]["samples"], 2)
        movements = await self.call(
            "chart_movers",
            provider="sample",
            store="ios",
            country="CA",
            category="games",
            depth=7,
            day="2024-08-08",
        )
        self.assertEqual(movements["baseline"], "2024-08-01")
        self.assertEqual(movements["entries"][0]["gain"], 1)
        profile = await self.call("game_profile", store="ios", app_id="1")
        self.assertEqual([row["rank"] for row in profile["ranks"]], [7, 1])
        self.assertEqual(len(await self.call("market_brief")), 5)
        self.assertEqual(await self.call("cross_market_movers", end="2024-08-08"), [])
