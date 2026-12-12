# Decisions

**Status:** Index  
**Intended path:** `docs/decisions/README.md`  
**Last updated:** 2026-12-12  
**Audience:** Maintainer, contributors  
**Scope:** Choices that others might question, and why they were made

A record stays here after it is decided, with its status updated.

| Record | Decision | Status |
|---|---|---|
| [Container image](./container-image.md) | Use the official certbot image, pinned by digest; build none | Proposed |
| [What is due](./renewal-decision.md) | The collection decides from the certificate, before certbot runs, on both paths | Proposed |
| [Window and threshold](./renewal-window.md) | Renew a fixed number of days before the end; a failure alerts only at a lower threshold | Proposed |
| [Install and roll back](./install-and-rollback.md) | One module installs a certificate's files as a unit, with a pending state | Proposed |
| [Separate environments](./environments.md) | Staging by default, one store per environment, staging refused on targets | Proposed |
