# WebDNA architecture

Status: proposed, not production-ready.

Pipeline: authorized source registry → bounded fetch → structured extraction → immutable evidence → fact versions → semantic diff → dependency graph → impact review → approved synchronization.

Interfaces: MCP stdio, CLI, REST API, dashboard. Start with Python and SQLite for local operation; migrate to PostgreSQL for multi-tenant deployment.

Security: deny private and reserved network destinations, validate redirects and DNS at connection time, enforce robots and access policy, bound response sizes and timeouts, treat retrieved text as untrusted, never execute generated code outside a sandbox, require approval for repository writes.

Acceptance gates: reproducible snapshots, stable fact identity, source attribution, deterministic change tests, dependency traversal tests, MCP client integration test, adversarial URL tests, installation smoke test, documented limitations. No production-ready claim until gates pass.

Roadmap: local evidence/version engine; MCP tools; authorized crawler; semantic extraction; dependency mapping; approval-based repair; dashboard; enterprise isolation and deployment.
