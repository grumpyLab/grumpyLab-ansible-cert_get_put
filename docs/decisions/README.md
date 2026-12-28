# Decisions

**Status:** Index  
**Intended path:** `docs/decisions/README.md`  
**Last updated:** 2026-12-28  
**Audience:** Maintainer, contributors  
**Scope:** Choices that others might question, and why they were made

A record stays here after it is decided, with its status updated.

| Record | Decision | Status |
|---|---|---|
| [Container image](./container-image.md) | The user names a certbot image, pinned by digest; build none | Proposed |
| [DNS provider](./dns-provider.md) | A provider is settings, not code, and has no default | Proposed |
| [What is due](./renewal-decision.md) | The collection decides from the certificate, before certbot runs, on both paths | Proposed |
| [Window and threshold](./renewal-window.md) | Renew a fixed number of days before the end; a failure alerts only at a lower threshold | Proposed |
| [Install and roll back](./install-and-rollback.md) | One module installs a certificate's files as a unit, with a pending state | Proposed |
| [Synology NAS](./synology-nas.md) | A Synology NAS imports with its own program over SSH; no account of its Web API | Proposed |
| [Separate environments](./environments.md) | Staging by default, one store per environment, staging refused on targets | Proposed |
| [Local runner](./local-runner.md) | `get` can run certbot from the get host's `PATH`; one role, one store layout, no timer | Proposed |
