"""Compare direct, identified JSON-LD offer prices in two saved HTML files."""
import argparse
from decimal import Decimal
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re

from webdna import replay

MAX_HTML = 2 * 1024 * 1024
MAX_SCRIPT = 64 * 1024
MAX_OFFERS = 100


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.current = None
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type", "") == "application/ld+json":
            self.current = []

    def handle_data(self, text):
        if self.current is not None:
            self.current.append(text)

    def handle_endtag(self, tag):
        if tag == "script" and self.current is not None:
            raw = "".join(self.current)
            if len(raw.encode("utf-8")) > MAX_SCRIPT:
                raise ValueError("JSON-LD script size exceeds 64 KiB")
            self.blocks.append(raw)
            self.current = None


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON-LD property")
        obj[key] = value
    return obj


def invalid_constant(value):
    raise ValueError("Invalid JSON-LD number")


def objects(root):
    pending = [(root, False)]
    while pending:
        obj, schema_context = pending.pop()
        if isinstance(obj, dict):
            if "@context" in obj:
                schema_context = obj["@context"] in (
                    "https://schema.org", "http://schema.org",
                    "https://schema.org/", "http://schema.org/",
                )
            if schema_context:
                yield obj
            pending.extend((value, schema_context) for key, value in obj.items()
                           if key != "@context")
        elif isinstance(obj, list):
            pending.extend((value, schema_context) for value in obj)


def price_value(value):
    if type(value) not in (str, int, Decimal):
        return None
    text = str(value)
    if len(text) > 100 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        return None
    whole, _, fraction = text.partition(".")
    result = whole.lstrip("0") or "0"
    fraction = fraction.rstrip("0")
    return f"{result}.{fraction}" if fraction else result


def extract_offers(raw, source):
    """Return literal price/currency facts; no JSON-LD expansion or URL retrieval."""
    if len(raw) > MAX_HTML:
        raise ValueError("HTML size exceeds 2 MiB")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source must be nonempty text")
    parser = Scripts()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    if parser.current is not None:
        raise ValueError("Unclosed JSON-LD script")
    digest = hashlib.sha256(raw).hexdigest()
    facts = {}
    for idx, block in enumerate(parser.blocks, 1):
        try:
            parsed = json.loads(block, object_pairs_hook=unique_object,
                                parse_float=Decimal, parse_constant=invalid_constant)
        except RecursionError as error:
            raise ValueError("JSON-LD nesting too deep") from error
        for obj in objects(parsed):
            if obj.get("@type") not in ("Offer", "https://schema.org/Offer",
                                        "http://schema.org/Offer"):
                continue
            identity = obj.get("@id")
            if not isinstance(identity, str) or not identity.strip():
                continue
            if identity in facts:
                raise ValueError(f"Duplicate Offer @id: {identity}")
            if len(facts) >= MAX_OFFERS:
                raise ValueError("More than 100 identified offers")
            value = price_value(obj.get("price"))
            unit = obj.get("priceCurrency")
            if not isinstance(unit, str) or not re.fullmatch("[A-Z]{3}", unit):
                unit = None
            if any(key in obj for key in (
                "priceSpecification", "eligibleQuantity", "eligibleTransactionVolume",
                "unitCode", "unitText", "referenceQuantity", "billingDuration",
            )):
                value = None  # Do not infer a price basis or reconcile price specifications.
            facts[identity] = dict(source=source, entity=identity, field="offer_price",
                                   value=value, unit=unit, evidence=block,
                                   evidence_ref=f"sha256:{digest}#jsonld-{idx}")
    return list(facts.values())


def read_html(path):
    with path.open("rb") as stream:
        return stream.read(MAX_HTML + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Stable source identifier (not fetched)")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("answers", type=Path, help="JSON array of answer dependencies")
    args = parser.parse_args()
    try:
        answers = json.loads(args.answers.read_text(encoding="utf-8"))
        flags = replay(extract_offers(read_html(args.before), args.source),
                       extract_offers(read_html(args.after), args.source), answers)
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(flags, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
