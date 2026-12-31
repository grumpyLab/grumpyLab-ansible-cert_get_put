# Repository Structure

**Status:** Active contributor guide  
**Intended path:** `docs/specifications/repository-structure-specification.md`  
**Last updated:** 2026-12-28  
**Audience:** Contributors  
**Scope:** What each path is for, and where a change belongs

The repository root is the root of the Ansible collection.

| Path | Holds |
|---|---|
| `galaxy.yml`, `meta/runtime.yml` | Collection metadata, and the ansible-core versions it supports |
| `playbooks/` | Entry points; thin, with no logic of their own |
| `roles/common/` | Shared settings, validation of the list, and the report at the end |
| `roles/get/` | Certbot requests, the quadlet, the timer and the script that it runs |
| `roles/put/` | Sources, validation, install, service handling and rollback |
| `roles/check/` | The expiry report |
| `plugins/plugin_utils/certificates.py` | List and X.509 logic, on the controller and in the timer's container |
| `plugins/filter/` | Filters that expose that logic to the roles |
| `plugins/plugin_utils/credentials.py` | The files that hand credentials to certbot |
| `plugins/module_utils/redaction.py` | Removal of credentials from output, on the get host and in the timer's container |
| `plugins/modules/` | What runs on a host: `certbot_run`, `credentials_file`, `certificate_files`, `certificate_probe` and `synology_certificate` |
| `examples/` | A complete inventory and list, settings for DNS providers, and systemd units for two scheduled jobs; used by the tests |
| `tests/unit/` | Logic, without containers |
| `tests/integration/` | Playbooks against local containers |
| `tests/get_gitleaks.py` | The secret scan's program: its pinned version and checksums |
| `docs/` | The specifications in `docs/specifications/`, each named `<name>-specification.md`; the runbook, the usage guide, the decision records and the backlog |

## Where does a change go?

- **A new key in the list:** `plugin_utils/certificates.py`, the [data specification](./data-specification.md), and a unit test.
- **A new setting:** the `defaults/main.yml` of its role, and the [settings table](./technical-specification.md#settings).
- **A DNS provider:** a file in `examples/providers/`, and a line in the [usage guide](../usage.md#choose-a-dns-provider). Never code.
- **A new source or install method:** the [extension points](./technical-specification.md#extension-points).
- **Anything about one installation** (hosts, names, secrets): not here. It belongs to the repository that uses the collection.
