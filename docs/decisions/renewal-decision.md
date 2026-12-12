# Decision Record: What Is Due

**Status:** Proposed  
**Intended path:** `docs/decisions/renewal-decision.md`  
**Last updated:** 2026-12-11  
**Audience:** Maintainer, contributors  
**Scope:** Who decides that a certificate must be requested

## Decision

The `get` role reads the stored certificate and decides. Only when it is due does it start certbot, with `--force-renewal`.

## Options

| | Certbot decides (`--keep-until-expiring`) | The role decides |
|---|---|---|
| Nothing is due | A container starts on every run, and "changed" must be read from its output | No container, no network, `changed=0` |
| Key type changed in the list | Not acted on until the next renewal | Requested at once |
| Check mode | Cannot say | Lists what would be requested |

## Consequences

- `--force-renewal` would waste the CA's rate limit if the decision were wrong. The role therefore fails when the new certificate is still due, and refuses a `renew_before_days` that no certificate can satisfy.
- The default is a third of the lifetime, not a number of days, so it stays right when the CA shortens lifetimes.
- The role does not read the CA's renewal hints (ARI). The timer does, because it runs `certbot renew`.
