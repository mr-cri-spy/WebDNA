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

    def run_html_cli(self, before, after, answers):
        with tempfile.TemporaryDirectory() as folder:
            old, new, deps = (Path(folder) / n for n in ("before.html", "after.html", "answers.json"))
            old.write_bytes(before)
            new.write_bytes(after)
            deps.write_text(json.dumps(answers), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(ROOT / "webdna_html.py"), SOURCE,
                 str(old), str(new), str(deps)], check=True, capture_output=True, text=True,
            )
        return json.loads(result.stdout)

    def test_cli_opt_in_exact_offer_url_without_id(self):
        # Synthetic example following Google's merchant listing shape:
        # a Product has a nested Offer with url and no @id.
        url = "https://example.test/coat?variant=blue"
        other = "https://example.test/coat?variant=red"
        a = {"@type": "Offer", "url": url, "price": "39.99", "priceCurrency": "USD"}
        b = dict(a, url=other)
        before = page({"@type": "Product", "offers": [a, b]})
        after = page({"@type": "Product", "offers": [dict(b, price=39.990), dict(a, price=45)]})
        dep = dict(answer_id="blue", source=SOURCE, entity=url, field="offer_url_price")
        deps = [dep, dict(dep, answer_id="red", entity=other)]
        flags = self.run_html_cli(before, after, deps)
        self.assertEqual([(f["answer_id"], f["status"]) for f in flags], [("blue", "changed")])
        self.assertIn('"price": "39.99"', flags[0]["before"])
        self.assertIn('"price": 45', flags[0]["after"])
        self.assertNotEqual(flags[0]["before_ref"], flags[0]["after_ref"])
        # The original explicit-ID field must not silently match a URL.
        self.assertEqual(extract_offers(before, SOURCE), [])
        self.assertEqual(self.run_html_cli(before, after, [dict(dep, field="offer_price")])[0]["status"],
                         "needs_verification")

    def test_cli_offer_url_requires_unique_exact_match_on_both_sides(self):
        url = "https://example.test/coat?variant=blue"
        a = {"@type": "Offer", "url": url, "price": 39, "priceCurrency": "USD"}
        dep = dict(answer_id="blue", source=SOURCE, entity=url, field="offer_url_price")
        before = page(a)
        for changed in (
            page(dict(a, url="https://example.test/coat?variant=red", price=45)),
            page({k: v for k, v in a.items() if k != "url"}),
            page([a, dict(a, price=45)]),
            page([a, dict(a, **{"@id": "different-id", "price": 45})]),
            page(dict(a, priceSpecification={"price": 45})),
        ):
            with self.subTest(changed=changed):
                flags = self.run_html_cli(before, changed, [dep])
                self.assertEqual(flags[0]["status"], "needs_verification")
        duplicate_before = page([a, dict(a, price=45)])
        self.assertEqual(self.run_html_cli(duplicate_before, before, [dep])[0]["status"],
                         "needs_verification")
        # Explicit IDs remain independent of the URL lookup, even when the same
        # URL belongs to two offers.
        explicit = dict(a, **{"@id": "id-a"})
        flags = self.run_html_cli(page([explicit, a]), page([dict(explicit, price=45), a]),
                                  [dep, dict(dep, answer_id="id", entity="id-a", field="offer_price")])
        self.assertEqual([(f["answer_id"], f["status"]) for f in flags],
                         [("blue", "needs_verification"), ("id", "changed")])

    def test_url_lookup_is_source_scoped_and_does_not_normalize(self):
        url = "https://example.test/item?variant=1&size=m"
        a = {"@type": "Offer", "url": url, "price": 5, "priceCurrency": "USD"}
        dep = dict(answer_id="quote", source=SOURCE, entity=url, field="offer_url_price")
        before = page(a)
        after = page(dict(a, price=6))
        deps = [dict(dep, source="https://elsewhere.test/catalog"),
                dict(dep, answer_id="reordered", entity="https://example.test/item?size=m&variant=1")]
        flags = self.run_html_cli(before, after, deps)
        self.assertTrue(all(f["status"] == "needs_verification" for f in flags))
        # A selected URL occurring in separate script blocks is ambiguous too.
        self.assertEqual(self.run_html_cli(before, after + after, [dep])[0]["status"],
                         "needs_verification")
        relative = "/item?variant=1"
        self.assertEqual(self.run_html_cli(page(dict(a, url=relative)),
                                           page(dict(a, url=relative, price=6)),
                                           [dict(dep, entity=relative)])[0]["status"],
                         "needs_verification")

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
