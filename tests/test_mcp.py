"""Drive the local MCP server over actual stdio, not direct Python calls."""

import asyncio
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

from webdna import replay

ROOT = Path(__file__).resolve().parents[1]
HAS_MCP = importlib.util.find_spec("mcp") is not None


@unittest.skipUnless(HAS_MCP, "Install optional requirements-mcp.txt for protocol tests")
class TestMCP(unittest.IsolatedAsyncioTestCase):
    async def run_session(self, exercise):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory() as cwd:
            params = StdioServerParameters(command=sys.executable,
                                           args=[str(ROOT / "webdna_mcp.py")], cwd=cwd)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    await exercise(session)

    async def test_document_revision_and_read_only_contract(self):
        async def exercise(session):
            tools = (await session.list_tools()).tools
            self.assertEqual([t.name for t in tools], ["replay_saved_facts"])
            self.assertTrue(tools[0].annotations.readOnlyHint)
            self.assertFalse(tools[0].annotations.openWorldHint)
            self.assertFalse(tools[0].annotations.destructiveHint)
            self.assertEqual(set(tools[0].inputSchema["properties"]), {"before", "after", "answers"})
            fixture = json.loads((ROOT / "examples/api_status.json").read_text())
            expected = replay(**fixture)
            result = await session.call_tool("replay_saved_facts", fixture)
            self.assertFalse(result.isError, result.content)
            self.assertEqual(result.structuredContent, {"flags": expected})
            self.assertEqual(len(expected), 1)
            self.assertEqual(expected[0]["answer_id"], "legacy-api-status")
            self.assertIn("before_ref", expected[0])
            self.assertIn("after_ref", expected[0])
            # Missing evidence is distinct from a verified change.
            fixture["after"] = []
            result = await session.call_tool("replay_saved_facts", fixture)
            self.assertFalse(result.isError)
            self.assertEqual({f["status"] for f in result.structuredContent["flags"]},
                             {"needs_verification"})
        await asyncio.wait_for(self.run_session(exercise), timeout=30)

    async def test_bad_and_oversized_inputs_fail_without_losing_session(self):
        async def exercise(session):
            data = json.loads((ROOT / "examples/quote.json").read_text())
            malformed = dict(data, before=[data["before"][0], data["before"][0]])
            too_many = dict(data, answers=data["answers"] * 101)
            too_large = dict(data, before=[dict(data["before"][0], evidence="x" * (256 * 1024))])
            e = "x" * 10000
            many_deps = dict(
                before=[dict(data["before"][0], evidence=e)],
                after=[dict(data["after"][0], evidence=e)],
                answers=[dict(data["answers"][0], answer_id=str(i)) for i in range(100)],
            )
            for case, message in ((malformed, "Duplicate fact"),
                                  (too_many, "At most 200 facts"),
                                  (too_large, "Replay input exceeds"),
                                  (many_deps, "Replay result exceeds")):
                with self.subTest(message=message):
                    result = await session.call_tool("replay_saved_facts", case)
                    self.assertTrue(result.isError)
                    self.assertIn(message, result.content[0].text)
            result = await session.call_tool("replay_saved_facts", data)
            self.assertFalse(result.isError, result.content)
            self.assertEqual(result.structuredContent, {"flags": replay(**data)})
        await asyncio.wait_for(self.run_session(exercise), timeout=30)
