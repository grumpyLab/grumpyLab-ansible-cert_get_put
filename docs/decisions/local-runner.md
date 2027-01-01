# Decision Record: Local Runner

**Status:** Proposed  
**Intended path:** `docs/decisions/local-runner.md`  
**Last updated:** 2026-12-21  
**Audience:** Maintainer, contributors  
**Scope:** How `get` runs certbot on a get host without Podman

## Decision

`cert_get_put_runner` chooses how `get` runs certbot: `podman` (the default, unchanged) or `local`, the certbot on the get host's `PATH`. Everything around certbot stays the same: the decision, the store and its checks, the credentials in a private directory removed in `always:`, the redaction of the output, and `put`'s pickup. The local runner has no timer.

## Why

- Some get hosts have no Podman: a container that builds a platform before any Podman host exists, or one that stands in when the usual get host is lost. They can install certbot and a plugin, but not run a container.
- A second runner inside the same role keeps one decision, one store layout, and one set of failure rules. A separate role or playbook would copy them and drift.
- The arguments stay the same, so the integration tests of the two runners compare like with like.

## Consequences

- **The get host's build pins certbot and the plugin**, not this collection. The [container image](./container-image.md) decision still holds for the runner `podman`.
- **Less isolation.** Certbot runs as the get host's user, without the container's read-only file system, dropped capabilities, and `no-new-privileges`. The get host is expected to be a container or a host with that one job.
- **A store serves one runner.** Certbot writes absolute paths into its renewal files: `/etc/letsencrypt` in the container, the store's own path with the local runner. `get` refuses a store that the other runner made, or that was moved, before it requests anything. Moving from one runner to the other means a new store and new requests, within the CA's [limits](../usage.md#keep-the-certificates-for-later).
- **No timer.** The quadlet runs the image. A get host on the local runner renews only when `get` runs.
- **The environment file is read by the module**, since there is no `--env-file`. Its variables reach certbot's environment and never its arguments; its values are removed from the output as before.
- **The work and log directories are in the run's private directory**, and go with it, as the container's tmpfs would. Certbot's log of a failed run is therefore gone after the run; its output is in the play's report.
- **No early check that certbot is installed.** A missing certbot or plugin fails the request, with certbot's own message, in the same run. A get host on the local runner runs only when someone starts `get`, so the mistake cannot wait for a later renewal.
