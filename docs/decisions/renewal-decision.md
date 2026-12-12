# Decision Record: What Is Due

**Status:** Proposed  
**Intended path:** `docs/decisions/renewal-decision.md`  
**Last updated:** 2026-12-12  
**Audience:** Maintainer, contributors  
**Scope:** Who decides that a certificate must be requested

## Decision

The `get` role reads the stored certificate and decides. Only when it is due does it start certbot, with `--force-renewal`.

The timer on the get host decides with the same code, which runs inside the certbot image.

## Options

| | Certbot decides (`--keep-until-expiring`) | The role decides |
|---|---|---|
| Nothing is due | A container starts on every run, and "changed" must be read from its output | No container, no network, `changed=0` |
| Key type changed in the list | Not acted on until the next renewal | Requested at once |
| Check mode | Cannot say | Lists what would be requested |

For the timer, certbot's setting `renew_before_expiry` would be simpler. But certbot also renews when the CA's renewal hints (ARI) say so, whatever that setting is. The two paths would then disagree.

## Consequences

- `--force-renewal` would waste the CA's rate limit if the decision were wrong. The role therefore fails when the new certificate is still due, and does not renew a certificate whose lifetime is too short for its window.
- Neither path reads the CA's renewal hints (ARI) or notices a revoked certificate. When a CA asks for early replacement, run `site` with `cert_get_put_force`.
- The timer needs a copy of the code and the windows on the get host, which `get` keeps up to date.
