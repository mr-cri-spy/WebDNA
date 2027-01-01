import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from webdna import replay
from webdna_html import extract_offers

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/html"
SOURCE = "https://example.test/catalog"


def page(offer):
    if isinstance(offer, list):
        offer = {"@graph": offer}
    offer = {"@context": "https://schema.org", **offer}
    return ('<script type="application/ld+json">'
            + json.dumps(offer) + '</script>').encode()


class HtmlReplayTest(unittest.TestCase):
    def test_cli_only_flags_changed_offer(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "webdna_html.py"), SOURCE,
             str(EXAMPLE / "before.html"), str(EXAMPLE / "after.html"),
             str(EXAMPLE / "answers.json")],
            check=True, capture_output=True, text=True,
        )
        flags = json.loads(result.stdout)
        self.assertEqual([f["answer_id"] for f in flags], ["A-price"])
        self.assertEqual(flags[0]["status"], "changed")
        self.assertIn('"price":"500.00"', flags[0]["before"])
        self.assertIn('"price":550', flags[0]["after"])
        self.assertNotEqual(flags[0]["before_ref"], flags[0]["after_ref"])

    def test_nested_offer_and_unrelated_script(self):
        raw = (b'<script>throw new Error("never run")</script>' +
               page({"@type": "ItemPage", "mainEntity": {"@type": "Product",
                     "offers": {"@type": "Offer", "@id": "#nested",
                                "price": "12.50", "priceCurrency": "USD"}}}))
        facts = extract_offers(raw, SOURCE)
        self.assertEqual([(f["entity"], f["value"], f["unit"]) for f in facts],
                         [("#nested", "12.5", "USD")])

    def test_trailing_slash_contexts_in_saved_shopify_style_pages(self):
        # Shopify's structured_data filter emits a literal HTTP context with a
        # trailing slash, a nested Offer, and a relative ID. Use synthetic data.
        entity = "/products/sample?variant=42#offer"
        product = {"@type": "Product", "@id": "/products/sample#product",
                   "offers": {"@type": "Offer", "@id": entity,
                              "price": "12.50", "priceCurrency": "CAD"}}
        before = page(dict(product, **{"@context": "http://schema.org/"}))
        same = page(dict(product, **{"@context": "https://schema.org/"}))
        facts = extract_offers(before, SOURCE)
        self.assertEqual([(f["entity"], f["value"], f["unit"]) for f in facts],
                         [(entity, "12.5", "CAD")])
        answer = dict(answer_id="quote", source=SOURCE, entity=entity,
                      field="offer_price")
        self.assertEqual(replay(facts, extract_offers(same, SOURCE), [answer]), [])
        changed = page(dict(product, offers=dict(product["offers"], price="13.00"),
                            **{"@context": "https://schema.org/"}))
        with tempfile.TemporaryDirectory() as folder:
            old, new, dependencies = (Path(folder) / name for name in
                                      ("before.html", "after.html", "answers.json"))
            old.write_bytes(before)
            new.write_bytes(changed)
            dependencies.write_text(json.dumps([answer]), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(ROOT / "webdna_html.py"), SOURCE,
                 str(old), str(new), str(dependencies)],
                check=True, capture_output=True, text=True,
            )
        flags = json.loads(result.stdout)
        self.assertEqual([(f["answer_id"], f["status"]) for f in flags],
                         [("quote", "changed")])
        self.assertIn('"price": "12.50"', flags[0]["before"])
        self.assertIn('"price": "13.00"', flags[0]["after"])
        self.assertNotEqual(flags[0]["before_ref"], flags[0]["after_ref"])

    def test_schema_context_aliases_do_not_enable_other_contexts(self):
        offer = {"@type": "Offer", "@id": "a", "price": "5", "priceCurrency": "CAD"}
        for context in ("https://schema.org.evil.test/", "https://schema.org//",
                        "https://schema.org/?x=1", {"@vocab": "https://schema.org/"},
                        ["https://schema.org/"]):
            with self.subTest(context=context):
                self.assertEqual(extract_offers(page(dict(offer, **{"@context": context})),
                                               SOURCE), [])
        missing_id = dict(offer)
        del missing_id["@id"]
        self.assertEqual(extract_offers(page(dict(missing_id, **{"@context":
                         "https://schema.org/"})), SOURCE), [])
        nested_override = {"@context": "https://schema.org/",
                           "offers": dict(offer, **{"@context": "https://other.test/"})}
        self.assertEqual(extract_offers(page(nested_override), SOURCE), [])

    def test_currency_and_number_normalization(self):
        base = {"@type": "Offer", "@id": "#offer-a", "price": "500.00",
                "priceCurrency": "INR"}
        old = extract_offers(page(base), SOURCE)
        same = extract_offers(page(dict(base, price=500)), SOURCE)
        answer = dict(answer_id="a", source=SOURCE, entity="#offer-a", field="offer_price")
        self.assertEqual(replay(old, same, [answer]), [])
        differ = extract_offers(page(dict(base, priceCurrency="USD")), SOURCE)
        self.assertEqual(replay(old, differ, [answer])[0]["status"], "changed")

    def test_missing_or_ambiguous_data_not_guessed(self):
        base = {"@type": "Offer", "@id": "a", "price": "500", "priceCurrency": "INR"}
        old = extract_offers(page(base), SOURCE)
        answer = dict(answer_id="a", source=SOURCE, entity="a", field="offer_price")
        for update in ({"price": True}, {"priceCurrency": None},
                       {"price": "1e10000"}, {"priceSpecification": {"price": 500}},
                       {"eligibleQuantity": {"value": 2}},
                       {"@context": "https://example.test/other-vocab"}):
            with self.subTest(update=update):
                new = extract_offers(page(base | update), SOURCE)
                self.assertEqual(replay(old, new, [answer])[0]["status"], "needs_verification")
        missing = extract_offers(page({k:v for k,v in base.items() if k != "@id"}), SOURCE)
        self.assertEqual(replay(old, missing, [answer])[0]["status"], "needs_verification")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            extract_offers(page([base, base]), SOURCE)

    def test_invalid_or_oversized_html_is_rejected(self):
        for raw in (b'<script type="application/ld+json">{bad}</script>',
                    b'<script type="application/ld+json">{}</script' ,
                    b'<script type="application/ld+json">{"a":1,"a":2}</script>'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    extract_offers(raw, SOURCE)
        with self.assertRaisesRegex(ValueError, "size"):
            extract_offers(b'x' * (2 * 1024 * 1024 + 1), SOURCE)
