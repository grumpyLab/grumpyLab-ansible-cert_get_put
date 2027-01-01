# grumpyLab-ansible-cert_get_put

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)

**Status:** First version; not yet run against a real certificate authority  
**Intended path:** `README.md`  
**Last updated:** 2026-12-23  
**Audience:** Operators, contributors  
**Scope:** Overview, quick start, example, and documentation index

Get certificates with certbot in a Podman container, and put them on hosts with Ansible. One list describes every certificate: its names, its key type, the hosts it goes to, the files there, and the service to reload.

- **Get** requests or renews from Let's Encrypt, or from any other ACME server, with the DNS-01 challenge. You [choose the DNS provider](docs/usage.md#choose-a-dns-provider): any that certbot has a plugin for. It uses Let's Encrypt's staging environment unless told otherwise, and does nothing when nothing is due: by default, until 21 days are left.
- **Put** validates each certificate, installs it, reloads the service only when something changed, and restores the previous files if the service fails.
- **Check** reports the days left on every installed and served certificate, and one that does not cover the names in the list.

Run them as scheduled jobs, by hand, or from a program that builds machines: the [usage guide](docs/usage.md) explains the options. A renewal that fails is only a warning while enough days are left, and never stops the other certificates. [Choose the numbers](docs/runbook.md#choose-the-numbers) to fit your certificates.

The project is the Ansible collection `grumpylab.cert_get_put`. (Collection names cannot contain capitals or hyphens, so the collection is named differently from the repository.)

## Requirements

| Where | Needs |
|---|---|
| Controller | ansible-core 2.22 or later |
| Get host | Podman and Python 3; a Linux host with systemd for the optional timer. Or, with the local runner, certbot and its DNS plugin instead of Podman, and no timer |
| Target hosts | Python 3 and systemd |

## Quick start

1. Install the collection at a commit you have reviewed. Put this in `requirements.yml`:

   ```yaml
   collections:
     - name: https://github.com/grumpyLab/grumpyLab-ansible-cert_get_put.git
       type: git
       version: <full commit hash>
   ```

   ```bash
   ansible-galaxy collection install -r requirements.yml
   ```

2. Put one host in the inventory group `cert_get`. Certbot runs there, and the certificates are kept there.

3. Describe a certificate, for example in `group_vars/all/certificates.yml`:

   ```yaml
   cert_get_put_agree_tos: true          # accepts the CA's terms of service
   cert_get_put_certificates:
     - name: www
       names: [www.example.com, example.com]
       targets:
         - hosts: [web01.example.com]
           directories:
             - {path: /etc/nginx/tls}
           files:
             - {content: fullchain, path: /etc/nginx/tls/www.crt}
             - {content: key, path: /etc/nginx/tls/www.key}
           services:
             - {name: nginx, action: reload}
           tls_check: {port: 443}
   ```

4. Choose your DNS provider: copy its file from [`examples/providers/`](examples/providers/) next to the list, or [write one](docs/usage.md#choose-a-dns-provider). There is no default.

5. Give the DNS provider's secret to the shell. The examples for Cloudflare and for a DNS server of your own take it from this variable. **Paste this line alone,** press Enter, then paste the secret and press Enter again. Nothing is shown:

   ```bash
   read -rs CERT_GET_PUT_DNS_TOKEN && export CERT_GET_PUT_DNS_TOKEN
   ```

   With other lines pasted behind it, the shell would take the next line as the secret, and show the real one when you type it.

   Then try it against the staging environment:

   ```bash
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.get --check
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.get
   ```

6. Switch to production, and install:

   ```bash
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.site -e cert_get_put_environment=production
   ```

   Once production works, set `cert_get_put_environment: production` next to the list, and [schedule it](docs/usage.md#two-scheduled-jobs-recommended).

[`examples/`](examples/) holds a complete inventory and list with three kinds of entry: a web site on two hosts, a service that reads its key through its group, and a certificate from another CA. It also has settings for some DNS providers, and systemd units for two scheduled jobs: `get` by day, and `put` with `check` by night.

## Playbooks

| Playbook | Does |
|---|---|
| `grumpylab.cert_get_put.get` | Requests or renews what is due |
| `grumpylab.cert_get_put.put` | Installs on the target hosts, one host at a time |
| `grumpylab.cert_get_put.put_and_check` | Installs, then checks: the second of two scheduled jobs |
| `grumpylab.cert_get_put.site` | All three in one run |
| `grumpylab.cert_get_put.check` | Reports expiry and missing names; fails at the alert threshold, or when a name is missing |
| `grumpylab.cert_get_put.rollback` | Restores the previous files |

## Security notes

- **The DNS provider's credentials** come from the environment or from protected files. They are never in a process argument or an image, and every value is removed from certbot's output. See [credentials](docs/specifications/technical-specification.md#credentials).
- **Private keys** exist in a few known places, with known modes: see [where private keys exist](docs/specifications/technical-specification.md#where-private-keys-exist). The get host holds every key, so protect it like the services it serves.
- **Do not set** `ANSIBLE_KEEP_REMOTE_FILES` or `ANSIBLE_NO_LOG=false`: both leave keys behind.
- **Pin a commit**, not a branch. The certbot image is pinned by digest.

## Documentation

1. [Usage guide](docs/usage.md): the ways to run it, and how to choose
2. [Architecture specification](docs/specifications/architecture-specification.md): goals, principles, and boundaries
3. [Technical specification](docs/specifications/technical-specification.md): settings, behavior, secrets, and tests
4. [Data specification](docs/specifications/data-specification.md): the certificate list
5. [Repository structure](docs/specifications/repository-structure-specification.md): where things go
6. [Runbook](docs/runbook.md): get, put, renew, schedule, roll back
7. [Decisions](docs/decisions/README.md) and [backlog](docs/backlog.md)

Working rules for contributors and agents are in [`AGENTS.md`](AGENTS.md). Validate every change with `make check`.

## License

[Apache License 2.0](LICENSE). See [`NOTICE`](NOTICE).
