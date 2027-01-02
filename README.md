# WebDNA offline replay

A small first slice: find which saved answer needs review when a structured fact changes. This is an offline Python CLI, with a narrow saved-HTML offer extractor and an optional local MCP replay server. It is not yet a crawler, general extractor, or production plugin.

```sh
python webdna.py examples/quote.json
python -m unittest discover -s tests
```

Use Python 3.10 or later. The CLI needs no third-party dependencies and makes no network calls. The optional MCP interface requires the SDK below. The example changes a quote from ₹500 per item to ₹500 per case. Only the answer that used that price is flagged, with the exact old and new evidence.

Supply JSON with `before`, `after`, and `answers` arrays. A fact has `source`, `entity`, `field`, `value`, `unit`, and `evidence`. Use stable source/entity IDs across snapshots and canonical value/unit strings, or null for an incomplete value or unit. The caller performs extraction and normalization. An answer dependency has `answer_id`, `source`, `entity`, and `field`. A missing fact or incomplete field is reported as `needs_verification`; reordered rows and evidence wording alone do not count as changes. The CLI returns flags without modifying its inputs.

Optional `evidence_ref` is a caller-supplied nonempty text reference to the exact snapshot, such as a commit-pinned URL. It is returned as `before_ref` and `after_ref` on flagged facts (null when unavailable), without changing stable fact identity. Reference changes on their own do not flag an answer. These references are not fetched or verified by the CLI.

A real historical example, `python webdna.py examples/api_status.json`, uses two public Firecrawl documentation revisions from December 23, 2026. The documented v1 status changed from deprecated to shut down; its historical `onlyMainContent` default stayed the same. The fact values and answer dependencies are manually prepared from the linked revisions, not automatically extracted. This demonstrates documentation change attribution, not observed API behavior.

## Local MCP developer preview

The optional stdio server exposes two read-only tools, `replay_saved_facts` and `replay_saved_html`. Install the tested MCP Python SDK in an isolated environment and point your MCP client at the checkout script:

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements-mcp.txt
```

Example generic stdio client configuration (replace the absolute path with your checkout; on Windows use the venv's `Scripts/python.exe`):

```json
{
  "mcpServers": {
    "webdna": {
      "command": "/absolute/path/WebDNA/.venv/bin/python",
      "args": ["/absolute/path/WebDNA/webdna_mcp.py"]
    }
  }
}
```

Client-specific configuration syntax can vary. The client supplies the three arrays from `examples/api_status.json` as the tool's arguments; the server does not read the JSON file, access arbitrary paths, fetch URLs, execute evidence, or edit records. The structured response is `{"flags": [...]}`, matching CLI replay results. Exact supplied evidence references are returned unchanged, not fetched or independently verified. Keep evidence as untrusted data, and do not send sensitive material to the host/model.

To replay saved HTML directly, call `replay_saved_html` with `source` (a stable source identifier), `before_html` and `after_html` (the actual saved UTF-8 HTML text, not filenames), and `answers` (the dependencies for that source, with `offer_price` or `offer_url_price` fields). The server uses the same narrow extractor described below. The SHA-256 references identify the supplied strings encoded as UTF-8; preserve the original text including line endings if comparing with the file CLI. Use the catalog fixture in `examples/html/` to try it; only A-price is flagged. It does not fetch the source URL.

Tool-level bounds: 200 facts per structured snapshot, 100 answer dependencies, 256 KiB serialized input, and 512 KiB serialized result estimate. The HTML extractor retains its own script and offer limits. An oversized result is rejected rather than truncated; split the dependency set. These are application checks, not transport-level message-size limits.

Run the actual stdio integration tests with `.venv/bin/python -m unittest discover -s tests -p test_mcp.py`. They verify the documented API-revision fixture, saved HTML price replay, exact evidence, missing/ambiguous inputs and size limits. No live model or branded agent-host activation testing yet.

## Saved HTML offers

Run the synthetic local catalog example:

```sh
python webdna_html.py https://example.test/catalog examples/html/before.html examples/html/after.html examples/html/answers.json
```

This reads two UTF-8 HTML files and extracts directly stated `Offer` price and currency from JSON-LD blocks with the literal HTTP or HTTPS Schema.org context (with or without a trailing slash) and explicit stable `@id` (including nested objects). It uses `offer_price` as the field, the literal `@id` as the entity, and the caller-supplied source identifier. For example, [Shopify’s structured_data output](https://shopify.dev/docs/api/liquid/filters/structured_data) uses a trailing slash and a relative Offer ID; the ID is preserved literally. The answer dependencies are still explicit; no model or network access is used. Numeric formatting and unrelated layout changes do not flag answers. Missing/unsupported price, currency, IDs, or contextual price specifications require verification rather than guessing (see the opt-in URL lookup below for offers without IDs). Duplicate identified offers and malformed JSON-LD fail closed.

Only direct nonnegative decimal prices and three uppercase currency letters are recognized; this does not validate currency membership, infer pack size, parse arbitrary price text, support other JSON-LD contexts/aliases, or prove a price is current on the live web. The exact raw script block is included as evidence with the saved-HTML SHA-256 digest and script index; review it before sharing because it can contain unrelated content. HTML is capped at 2 MiB and JSON-LD blocks at 64 KiB. See [Schema.org Offer](https://schema.org/Offer) for the underlying vocabulary.

For pages that publish a direct `Offer.url` but omit `@id` (as in [Google's merchant listing example](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing#product-page-with-an-offer)), explicitly choose URL identity in the answer dependency. For example:

```json
{"answer_id":"blue-quote","source":"https://example.test/catalog","entity":"https://example.test/coat?variant=blue","field":"offer_url_price"}
```

Only this distinct field opts into lookup by a literal absolute HTTP(S) URL. The URL must match exactly in both snapshots and be unique among recognized literal Schema.org Offer objects in each; missing or duplicate matches require verification. Even Offers with IDs count toward URL ambiguity. No URL normalization, query removal, fetching, or inference from a product name is performed. Existing `offer_price` dependencies still require an explicit Offer ID. The same direct-price and currency limits apply to URL lookups.

See [the proposed architecture](docs/ARCHITECTURE.md) for work beyond this slice.
