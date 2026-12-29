# WebDNA offline replay

A small first slice: find which saved answer needs review when a structured fact changes. This is an offline Python CLI, not yet a crawler, extractor, MCP server, or production plugin.

```sh
python webdna.py examples/quote.json
python -m unittest discover -s tests
```

Use Python 3.10 or later. There are no third-party dependencies or network calls. The example changes a quote from ₹500 per item to ₹500 per case. Only the answer that used that price is flagged, with the exact old and new evidence.

Supply JSON with `before`, `after`, and `answers` arrays. A fact has `source`, `entity`, `field`, `value`, `unit`, and `evidence`. Use stable source/entity IDs across snapshots and canonical value/unit strings, or null for an incomplete value or unit. The caller performs extraction and normalization. An answer dependency has `answer_id`, `source`, `entity`, and `field`. A missing fact or incomplete field is reported as `needs_verification`; reordered rows and evidence wording alone do not count as changes. The CLI returns flags without modifying its inputs.

See [the proposed architecture](docs/ARCHITECTURE.md) for work beyond this slice.
