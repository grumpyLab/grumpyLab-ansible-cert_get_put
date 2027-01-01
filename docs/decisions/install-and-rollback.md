# Decision Record: Install and Roll Back

**Status:** Proposed  
**Intended path:** `docs/decisions/install-and-rollback.md`  
**Last updated:** 2026-12-11  
**Audience:** Maintainer, contributors  
**Scope:** How files are installed, and how a failure is undone

## Decision

A small module, `certificate_files`, installs all files of a certificate as a unit and keeps the set it replaced. The install stays *pending* until the services have accepted it.

Validation runs on the controller, with the Python library that Ansible already needs. Targets need neither OpenSSL nor a Python package.

## Why not `copy` with handlers?

- **Interruption.** If a run stops between the copy and the handler, the next run sees unchanged files and never reloads the service. The pending state closes that gap.
- **Several files.** A certificate and its key must change together. With separate tasks, a failure in between leaves a pair that does not match.
- **Rollback.** Owner, group, mode, and "did not exist" must be restored too, not only content.

## Consequences

- The module is code to maintain, and is covered by unit and integration tests.
- A service can be active and still use the old certificate. `tls_check` catches that, and the check is part of the install.
