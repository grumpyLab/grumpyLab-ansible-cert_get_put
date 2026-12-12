# Technical Specification

**Status:** Proposed baseline  
**Intended path:** `docs/technical-specification.md`  
**Last updated:** 2026-12-12  
**Audience:** Operators, contributors  
**Scope:** Settings, behavior, secret handling, extension points and tests

> This document is normative. The keywords **MUST**, **MUST NOT**, **SHOULD** and **MAY** are used as in RFC 2119. Goals are in the [architecture specification](./architecture-specification.md), and the list format in the [data specification](./data-specification.md).

## Settings

The certificate list is `cert_get_put_certificates`. Set these next to it, for example in `group_vars/all/`, so that every play sees the same values.

### Shared

| Setting | Default | Meaning |
|---|---|---|
| `cert_get_put_only` | `[]` | Names of entries to handle in this run; empty means all |
| `cert_get_put_renew_before_days` | `21` | The renewal window: renew when no more than this many days are left. An entry's `renew_before_days` overrides it. |
| `cert_get_put_check_days` | `14` | The alert threshold: at this many days or fewer, a failed renewal and the check are errors |
| `cert_get_put_defer_failures` | `false` | For a playbook of your own: roles keep the failures of single certificates, and the tasks `finish` of the role `common` report them later |
| `cert_get_put_environment` | `staging` | `staging`, `production`, or `custom` |
| `cert_get_put_acme_server` | | ACME directory URL for `custom` |
| `cert_get_put_state_dir` | `/var/lib/cert_get_put` | The store, on the get host |
| `cert_get_put_get_become` | `true` | Use root on the source host. `false` runs Podman rootless, with a state directory the user owns. |

The get host is the one host in the inventory group `cert_get`.

### Get

| Setting | Default | Meaning |
|---|---|---|
| `cert_get_put_agree_tos` | `false` | **MUST** be `true` to request: accepts the CA's terms of service |
| `cert_get_put_account_email` | | Contact address for a new ACME account |
| `cert_get_put_cloudflare_token` | `CERT_GET_PUT_CLOUDFLARE_TOKEN` in the environment | The token, for one-off runs |
| `cert_get_put_cloudflare_credentials_file` | | Path on the get host of a certbot credentials file; used instead of the token |
| `cert_get_put_dns_propagation_seconds` | `30` | Wait between writing the DNS record and asking the CA to check it |
| `cert_get_put_force` | `false` | Request even when not due; use with `cert_get_put_only` |
| `cert_get_put_image` | pinned | The certbot image; **MUST** be pinned by digest |
| `cert_get_put_timer_enabled` | `false` | Install the quadlet and its timer |
| `cert_get_put_timer_schedule` | `*-*-* 03,15:00:00` | systemd calendar expression |
| `cert_get_put_podman_extra_args`, `cert_get_put_certbot_extra_args` | `[]` | More arguments; they are visible in the process list, so never put a secret in them |

### Put and check

| Setting | Default | Meaning |
|---|---|---|
| `cert_get_put_min_days` | `1` | Refuse to install a certificate with fewer days left. Keep it at or below the alert threshold. |
| `cert_get_put_allow_staging` | `false` | Allow staging certificates on targets |
| `cert_get_put_backup_dir` | `/var/lib/cert_get_put/installed` | Previous files, on each target |
| `cert_get_put_settle_seconds` | `2` | Wait after a reload or restart before checking the service |

`cert_get_put_hosts` and `cert_get_put_serial` change the hosts (`all`) and the batch size (`1`) of the plays. Ansible reads them before it knows any host, so pass them with `-e`. `--limit` also works.

## Renewal window and alert threshold

Both are compared with the exact time left, not with whole days.

- A certificate is *in its window* when no more than `renew_before_days` are left. The [runbook](./runbook.md#choose-the-numbers) explains how to choose the numbers.
- The threshold **MUST** be lower than the window of every certificate from certbot. Otherwise every playbook stops before it does anything.
- The window **MUST** be more than a day shorter than the certificate's lifetime; a daily run would otherwise renew it every time. Only an issued certificate shows its lifetime, so `get` and the timer check this on the certificate in the store, before and after a request. They never renew such a certificate, and fail after they finished the others. `cert_get_put_force` skips the check before the request, for a CA that now issues longer certificates.

## Failures

| What happened | Result |
|---|---|
| A setting or the list is wrong, the terms are not accepted, or there is no token | Stops at once; nothing is requested |
| A request failed, and the stored certificate has more days left than the threshold | Warning; the run succeeds, and the next one tries again |
| A request failed at or below the threshold, or without a certificate that fits the list | The run fails, after the other certificates |
| A request with `cert_get_put_force` failed | The run fails, after the other certificates |
| The window is too long for the lifetime, or a new certificate is still due | The run fails, after the other certificates |
| `put` rejects a certificate before it changes anything | The run fails, after the other certificates and hosts |
| A service does not accept a certificate | It is rolled back, and the run stops there: no further host is touched |

A failed request never touches the certificate in the store or on a target. `get`, `put` and `check` each report at their end. `site` reports at the very end, so that a failed request keeps nothing else from being installed and checked.

Certbot's reason for a failure cannot be judged reliably, so a token that the DNS provider rejects counts as a failed request, not as a wrong setting.

## Get

1. Read each certificate in the store and decide whether it is due: it is missing, its names or key type differ from the list, or it is in its window.
2. If nothing is due, stop. No container starts and nothing is contacted.
3. Otherwise run certbot once per certificate. Read the certificate that is in the store afterwards, and judge the [result](#failures).

Each environment has its own directory in the store, with its own ACME account. It is certbot's normal layout: `<state>/<environment>/live/<name>/`.

### Container

The official `certbot/dns-cloudflare` image runs read-only, without capabilities, and with `no-new-privileges`. It mounts the store and the credentials file, and nothing else. `roles/get/vars/main.yml` defines the mounts once, for the one-off run and for the quadlet.

### Timer

The optional quadlet `cert-get-put.container` renews what is in the store, and **only fetches**: it installs nothing on targets and checks nothing there. Its timer starts it twice a day with a random delay.

It runs `renew_due.py` in the certbot image. That script decides with the same code and the same windows as `get`, has `certbot renew` renew exactly the certificates that are in their window, and applies the same rules to [failures](#failures): the service fails only when the alert threshold is reached.

- `get` writes the code and the windows to `<state>/timer/`, for the whole list. After a change to the list or the numbers, run `get` once.
- It renews a certificate as it is. New entries, and changed names or key types, take a run of `get`.
- Neither path asks the CA for its renewal hints (ARI).

## Put

For each certificate that covers the host:

1. Read the files from the source.
2. Validate, and reject the certificate if a file is missing or a check fails: the key matches the certificate, the names are covered, the dates are right, the key type is as listed, and each chain certificate signs the one before it. Whether clients trust the root is not checked.
3. Save the current files, then write the new ones. Each file is replaced in one step, and has its owner and mode before it has its name. If nothing differs, nothing is written.
4. Reload or restart the services. Check that each is active, and with `tls_check` that it presents the new certificate.
5. If step 4 fails, restore the previous files, apply them to the services, and fail with the reason.

An install is *pending* from step 3 until step 4 succeeds. A run that was interrupted in between is finished by the next one, even though the files no longer differ. The saved files are always the last ones that the services accepted.

Directories are created but not rolled back. Only the last accepted set is kept.

## Secrets

### Cloudflare token

| Step | Where it is |
|---|---|
| Input | An environment variable on the controller, or a file on the get host that only its owner can read |
| One-off run | A `0600` file in a new `0700` directory under the state directory; removed when the run ends, also after a failure |
| Timer | The caller's credentials file, which this project never writes |
| Container | The same file, mounted read-only |

The token **MUST NOT** appear in a process argument, a log, the image or this repository. Use an API token with `Zone:DNS:Edit` for the needed zones only, never the global API key. If the controller is killed during a run, remove `<state>/credentials.*` by hand.

### Where private keys exist

| Place | Mode | How long |
|---|---|---|
| Get host: `<state>/<environment>/archive/<name>/privkey*.pem` | `0600`, in a `0700` directory | Until removed; certbot keeps older versions |
| Get host: `<state>/<environment>/accounts/` (the ACME account key) | `0600` files in the same `0700` directory | Until removed |
| Controller: memory | | During `put` |
| Controller and target: Ansible's temporary files | `0600`, in `0700` directories | One task; with `pipelining = True` there are none |
| Target: the path in the list | As listed; never open to every user | Until replaced |
| Target: `<backup dir>/<id>/previous/` | `0600`, in a `0700` directory | Until the next install |

Keys are never written to a file of their own on the controller. Turn on `pipelining` in `ansible.cfg`.

## Extension points

- **A source** is a task file `roles/put/tasks/source_<type>.yml` that sets `cert_get_put_certificate_pem`, `cert_get_put_chain_pem` and `cert_get_put_key_pem`, or the reason in `cert_get_put_rejection` when it has no certificate.
- **An install method** is a task file `roles/put/tasks/method_<name>.yml` that receives the validated `cert_get_put_bundle`. It **MUST** change nothing when nothing differs, **MUST** support check mode, and **MUST** return to the previous certificate on failure. A device with an API would be one.

Both are registered in `plugins/plugin_utils/certificates.py`, which also checks their keys.

## Validation

`make check` **MUST** pass before a change is merged, and runs the same in GitHub Actions.

| Gate | Covers |
|---|---|
| `yaml-lint`, `ansible-lint`, `ansible-syntax` | Style, and that every playbook parses |
| `test-unit` | The list, the renewal window, the alert threshold, validation, install and rollback logic |
| `test-integration` | The playbooks, against local containers |
| `secret-scan` | Git history and staged files |

The integration tests contact no CA and no DNS provider. Get runs the pinned certbot image on a Podman network without a route out, against [Pebble](https://github.com/letsencrypt/pebble) (an ACME server for tests) and a fake Cloudflare API. Put runs against a Debian 13 container with systemd. To test renewal, a certificate of a chosen age takes the place of the one in the store, and the timer's generated command runs on that store. The first run downloads images, Python packages and one Ansible collection.

Every integration run also checks that no key and no token appears in the output at `-vvv`.

Not covered: a real CA, a start by the timer itself, the real Cloudflare API, SELinux in enforcing mode on a target, and Linux distributions other than Debian 13.
