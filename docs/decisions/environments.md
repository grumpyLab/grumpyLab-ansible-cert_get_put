# Decision Record: Separate Environments

**Status:** Proposed  
**Intended path:** `docs/decisions/environments.md`  
**Last updated:** 2026-12-11  
**Audience:** Maintainer, contributors  
**Scope:** How staging and production are kept apart

## Decision

Staging is the default, and production is an explicit setting. Each environment has its own store and its own ACME account. `put` refuses staging certificates unless a setting allows them.

## Why

- A first run with a mistake in it should cost a staging request, not a production rate limit.
- With one shared store, switching to production would find a fresh staging certificate and decide that nothing is due.
- Clients do not trust staging certificates. Installing one on a live host would be an outage.

## Consequences

- Going to production needs its own `get` run.
- Another ACME server, such as an internal CA, uses the environment `custom`.
