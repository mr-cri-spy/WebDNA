"""Drive the local MCP server over actual stdio, not direct Python calls."""

import asyncio
import hashlib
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
            self.assertEqual([t.name for t in tools], ["replay_saved_facts", "replay_saved_html"])
            for tool in tools:
                self.assertTrue(tool.annotations.readOnlyHint)
                self.assertFalse(tool.annotations.openWorldHint)
                self.assertFalse(tool.annotations.destructiveHint)
            self.assertEqual(set(tools[1].inputSchema["properties"]),
                             {"source", "before_html", "after_html", "answers"})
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


    async def test_saved_html_direct_replay(self):
        async def exercise(session):
            fixture = ROOT / "examples/html"
            data = dict(source="https://example.test/catalog",
                        before_html=(fixture / "before.html").read_bytes().decode("utf-8"),
                        after_html=(fixture / "after.html").read_bytes().decode("utf-8"),
                        answers=json.loads((fixture / "answers.json").read_text()))
            result = await session.call_tool("replay_saved_html", data)
            self.assertFalse(result.isError, result.content)
            flags = result.structuredContent["flags"]
            self.assertEqual([(f["answer_id"], f["status"]) for f in flags],
                             [("A-price", "changed")])
            self.assertIn('"price":"500.00"', flags[0]["before"])
            self.assertIn('"price":550', flags[0]["after"])
            for field, arg in (("before_ref", "before_html"), ("after_ref", "after_html")):
                digest = hashlib.sha256(data[arg].encode("utf-8")).hexdigest()
                self.assertEqual(flags[0][field], f"sha256:{digest}#jsonld-1")
            result = await session.call_tool("replay_saved_html", dict(data, after_html="<p>Missing</p>"))
            self.assertFalse(result.isError, result.content)
            self.assertEqual({f["status"] for f in result.structuredContent["flags"]},
                             {"needs_verification"})
        await asyncio.wait_for(self.run_session(exercise), timeout=30)

    async def test_saved_html_url_ambiguity_and_bounds(self):
        async def exercise(session):
            source = "https://example.test/catalog"
            url = "https://example.test/coat?variant=blue"
            def html(offers):
                return '<script type="application/ld+json">' + json.dumps({
                    "@context": "https://schema.org/", "@graph": offers
                }) + "</script>"
            offer = {"@type": "Offer", "url": url, "price": "10", "priceCurrency": "USD"}
            data = dict(source=source, before_html=html([offer]),
                        after_html=html([dict(offer, price="12")]),
                        answers=[dict(answer_id="blue", source=source,
                                      entity=url, field="offer_url_price")])
            result = await session.call_tool("replay_saved_html", data)
            self.assertFalse(result.isError, result.content)
            self.assertEqual(result.structuredContent["flags"][0]["status"], "changed")
            ambiguous = dict(data, after_html=html([offer, dict(offer, price="12")]))
            result = await session.call_tool("replay_saved_html", ambiguous)
            self.assertFalse(result.isError, result.content)
            self.assertEqual(result.structuredContent["flags"][0]["status"], "needs_verification")
            large_offer = dict(offer, description="x" * 10000)
            repeated = dict(data, before_html=html([large_offer]),
                            after_html=html([dict(large_offer, price="12")]),
                            answers=[dict(data["answers"][0], answer_id=str(i)) for i in range(100)])
            invalid = (
                (dict(data, before_html="x" * (256 * 1024)), "Replay input exceeds"),
                (dict(data, answers=data["answers"] * 101), "At most 100"),
                (dict(data, answers=[dict(data["answers"][0], source="other")]), "supplied source"),
                (dict(data, after_html='<script type="application/ld+json">{'), "Unclosed JSON-LD"),
                (repeated, "Replay result exceeds"),
            )
            for case, message in invalid:
                with self.subTest(message=message):
                    result = await session.call_tool("replay_saved_html", case)
                    self.assertTrue(result.isError, result.content)
                    self.assertIn(message, result.content[0].text)
            result = await session.call_tool("replay_saved_html", data)
            self.assertFalse(result.isError, result.content)
        await asyncio.wait_for(self.run_session(exercise), timeout=30)
