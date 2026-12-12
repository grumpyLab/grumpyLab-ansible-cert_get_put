# Repository Structure

**Status:** Active contributor guide  
**Intended path:** `docs/repo-structure.md`  
**Last updated:** 2026-12-11  
**Audience:** Contributors  
**Scope:** What each path is for, and where a change belongs

The repository root is the root of the Ansible collection.

| Path | Holds |
|---|---|
| `galaxy.yml`, `meta/runtime.yml` | Collection metadata, and the ansible-core versions it supports |
| `playbooks/` | Entry points; thin, with no logic of their own |
| `roles/common/` | Shared settings, and validation of the list |
| `roles/get/` | Certbot requests, the quadlet and the timer |
| `roles/put/` | Sources, validation, install, service handling and rollback |
| `roles/check/` | The expiry report |
| `plugins/plugin_utils/certificates.py` | List and X.509 logic, on the controller |
| `plugins/filter/` | Filters that expose that logic to the roles |
| `plugins/modules/` | What runs on a host: `certificate_files` and `certificate_probe` |
| `examples/` | A complete inventory and list; used by the tests |
| `tests/unit/` | Logic, without containers |
| `tests/integration/` | Playbooks against local containers |
| `docs/` | Specifications, runbook, decisions, backlog |

## Where does a change go?

- **A new key in the list:** `plugin_utils/certificates.py`, the [data specification](./data-specification.md), and a unit test.
- **A new setting:** the `defaults/main.yml` of its role, and the [settings table](./technical-specification.md#settings).
- **A new source or install method:** the [extension points](./technical-specification.md#extension-points).
- **Anything about one installation** (hosts, names, secrets): not here. It belongs to the repository that uses the collection.
