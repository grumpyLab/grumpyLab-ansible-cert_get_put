# Technical Specification

**Status:** Proposed baseline  
**Intended path:** `docs/specifications/technical-specification.md`  
**Last updated:** 2026-12-28  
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
| `cert_get_put_environment` | `staging` | `staging` and `production` are Let's Encrypt's; `custom` is any other ACME server |
| `cert_get_put_acme_server` | | ACME directory URL for `custom` |
| `cert_get_put_state_dir` | `/var/lib/cert_get_put` | Where `get` leaves certificates and keys, on the get host: one store per environment. [Choose it on purpose](../usage.md#the-path-of-a-key). |
| `cert_get_put_get_become` | `true` | Use root on the source host. `false` runs Podman rootless, with a state directory the user owns. |

The get host is the one host in the inventory group `cert_get`.

### Get

| Setting | Default | Meaning |
|---|---|---|
| `cert_get_put_agree_tos` | `false` | **MUST** be `true` to request: accepts the CA's terms of service |
| `cert_get_put_account_email` | | Contact address for a new ACME account |
| `cert_get_put_dns_plugin` | | **MUST** be set: the name of certbot's plugin for the DNS provider, such as `dns-rfc2136` |
| `cert_get_put_dns_credentials` | `{}` | The keys and values of the plugin's credentials file |
| `cert_get_put_dns_environment` | `{}` | Environment variables for the plugin |
| `cert_get_put_dns_credentials_file`, `cert_get_put_dns_environment_file` | | Paths of such files on the get host, each used instead of the mapping above. The credentials file may have any format that the plugin reads; the other has lines `KEY=value`. |
| `cert_get_put_dns_credentials_needed` | `true` | `false` for a plugin that needs no credentials, for example because the get host has access of its own |
| `cert_get_put_eab_kid`, `cert_get_put_eab_hmac_key` | | External account binding, for a CA that asks for it. Needed until the first request in an environment succeeded. |
| `cert_get_put_dns_propagation_seconds` | | Wait between writing the DNS record and asking the CA to check it. Empty: the plugin's own default. |
| `cert_get_put_force` | `false` | Request even when not due; use with `cert_get_put_only` |
| `cert_get_put_image` | | **MUST** be set for the runner `podman`: an image with certbot and the plugin, pinned by digest |
| `cert_get_put_runner` | `podman` | How certbot runs on the get host: `podman`, in a container of the image, or `local`, from the get host's `PATH`. See [local runner](#local-runner). |
| `cert_get_put_certbot_command` | `certbot` | The command that the local runner starts: a name on the `PATH`, or a path |
| `cert_get_put_timer_enabled` | `false` | Install the quadlet and its timer. Only with the runner `podman`. |
| `cert_get_put_timer_schedule` | `*-*-* 03,15:00:00` | systemd calendar expression |
| `cert_get_put_timer_dir` | `<cert_get_put_state_dir>/timer` | What the timer runs, on the get host: its program and the certificate list. It holds no secret, and the container sees it read-only. **MUST** be an absolute path of its own: not the state directory or above it, and not in a store of any environment, also not through a link. `get` stops before it requests anything otherwise. A changed path leaves the old directory behind. |
| `cert_get_put_podman_extra_args`, `cert_get_put_certbot_extra_args` | `[]` | More arguments; they are visible in the process list, so never put a secret in them |

### Put and check

| Setting | Default | Meaning |
|---|---|---|
| `cert_get_put_pickup_host` | the get host | The inventory host where `put` picks up what certbot got |
| `cert_get_put_pickup_dir` | `cert_get_put_state_dir` | The directory there, with the same layout: `<dir>/<environment>/live/<name>/` |
| `cert_get_put_pickup_become` | `cert_get_put_get_become` | Use root to read the files on the source host |
| `cert_get_put_files_only` | `false` | Write the files, but leave the services alone. The install stays pending, and the next run without this setting applies it. |
| `cert_get_put_min_days` | `1` | Refuse to install a certificate with fewer days left. Keep it at or below the alert threshold. |
| `cert_get_put_allow_staging` | `false` | Allow staging certificates on targets |
| `cert_get_put_backup_dir` | `/var/lib/cert_get_put/installed` | Previous files, on each target |
| `cert_get_put_settle_seconds` | `2` | Wait after a reload or restart before checking the service |
| `cert_get_put_synology_wait_seconds` | `60` | How long a Synology NAS may take after an import until its port shows the certificate |

`cert_get_put_hosts` and `cert_get_put_serial` change the hosts (`all`) and the batch size (`1`) of the plays. Ansible reads them before it knows any host, so pass them with `-e`. `--limit` also works.

## Renewal window and alert threshold

Both are compared with the exact time left, not with whole days.

- A certificate is *in its window* when no more than `renew_before_days` are left. The [runbook](../runbook.md#choose-the-numbers) explains how to choose the numbers.
- The threshold **MUST** be lower than the window of every certificate from certbot. Otherwise every playbook stops before it does anything.
- The window **MUST** be more than a day shorter than the certificate's lifetime; a daily run would otherwise renew it every time. Only an issued certificate shows its lifetime, so `get` and the timer check this on the certificate in the store, before and after a request. They never renew such a certificate, and fail after they finished the others. `cert_get_put_force` skips the check before the request, for a CA that now issues longer certificates.

## Failures

| What happened | Result |
|---|---|
| A setting or the list is wrong, no DNS provider is chosen, the terms are not accepted, or credentials are missing | Stops at once; nothing is requested |
| A request failed, and the stored certificate has more days left than the threshold | Warning; the run succeeds, and the next one tries again |
| A request failed at or below the threshold, or without a certificate that fits the list | The run fails, after the other certificates |
| A request with `cert_get_put_force` failed | The run fails, after the other certificates |
| The window is too long for the lifetime, or a new certificate is still due | The run fails, after the other certificates |
| `put` rejects a certificate before it changes anything | The run fails, after the other certificates and hosts |
| A service does not accept a certificate | It is rolled back, and the run stops there: no further host is touched |
| `check` finds a certificate, installed or served, at or below the threshold, or one that does not cover every name of its list entry | The run fails, after the other certificates and hosts |

A failed request never touches the certificate in the store or on a target. `get`, `put` and `check` each report at their end. `put_and_check` and `site` report at the very end, so that one problem keeps nothing else from being installed and checked.

When `get` and `put` are separate jobs, the exit code of each is enough to alert on: see [which job tells you what](../usage.md#which-job-tells-you-what).

Certbot's reason for a failure cannot be judged reliably, so credentials that the DNS provider rejects count as a failed request, not as a wrong setting.

## Get

`get` first checks that a DNS provider is chosen, also when nothing is due. Then:

1. Read each certificate in the store and decide whether it is due: it is missing, its names or key type differ from the list, or it is in its window.
2. If nothing is due, stop. Certbot does not start and nothing is contacted.
3. Otherwise run certbot once per certificate. Read the certificate that is in the store afterwards, and judge the [result](#failures).

Each environment has its own directory in the store, with its own ACME account. It is certbot's normal layout: `<state>/<environment>/live/<name>/`.

### Container

The image that you choose runs read-only, without capabilities, and with `no-new-privileges`. It mounts the store and the credentials, and nothing else. `get` derives the names of the plugin's options from its name, as certbot does: `dns-example` takes `--dns-example-credentials`. `roles/get/vars/main.yml` defines the mounts once, for the one-off run and for the quadlet.

### Local runner

With `cert_get_put_runner: local`, `get` starts the certbot on the get host's `PATH`, with the same arguments, for a get host without Podman such as a toolbox container. The decision, the store's layout and checks, and `put`'s pickup are the same.

- The get host **MUST** have certbot and the DNS provider's plugin installed. The collection installs neither, and pins neither: the get host's own build does.
- Certbot gets `--config-dir` at the store, and `--work-dir` and `--logs-dir` in the run's private directory, where the credentials are. That directory is removed at the end of the run, after a failure too, as the container's tmpfs would be.
- The credentials file and the account file are read where they are on the get host. The module `certbot_run` reads the environment file and passes its variables to certbot, as Podman's `--env-file` does; they are never in the arguments.
- There is no timer: `get` refuses `cert_get_put_timer_enabled` with this runner.
- Certbot writes absolute paths into the store's renewal files: `/etc/letsencrypt` in the container, the store's own path with this runner. `get` **MUST** refuse a store that the other runner made, or that was made at another path, before it requests anything.
- Certbot runs with the get host's user (root with `cert_get_put_get_become`), without the container's read-only file system, capabilities and `no-new-privileges`.

### Timer

The optional quadlet `cert-get-put.container` renews what is in the store, and **only fetches**: it installs nothing on targets and checks nothing there. Its timer starts it twice a day with a random delay.

It runs `renew_due.py` in the certbot image. That script decides with the same code and the same windows as `get`, has `certbot renew` renew exactly the certificates that are in their window, and applies the same rules to [failures](#failures): the service fails only when the alert threshold is reached.

- `get` writes the code and the windows to `<state>/timer/`, for the whole list. After a change to the list, the numbers or the DNS provider, run `get` once.
- **A run ends with systemd knowing the files that are there,** also when an earlier one was cut off after it had written them.
- **A mask is somebody's decision.** When the service or the timer is masked, `get` leaves the timer as it is and says so.
- **A unit that systemd can't load fails every run** until it is repaired, also a run that has nothing to write, because nothing is renewed meanwhile. A timer that can't be loaded may still show as active, but it has no next time.
- **A run without an error leaves a timer that will fire:** enabled, active, and with a next time or with its service running at that moment. `get` restarts a timer that has none, as after a repair by hand, and fails if that doesn't help. A masked one is the exception above.
- It renews a certificate as it is. New entries, and changed names or key types, take a run of `get`.
- Neither path asks the CA for its renewal hints (ARI).

## Put

`put` first checks the place where it picks up certificates from certbot. A store that is missing, unreadable or open to every user stops it at once, with the host and the path. A single certificate that is missing, or whose key is open to every user, is rejected, and the others go on. `get` makes the same check of its store.

Then, for each certificate that covers the host:

1. Read the files from the source.
2. Validate, and reject the certificate if a file is missing or a check fails: the key matches the certificate, the names are covered, the dates are right, the key type is as listed, and each chain certificate signs the one before it. Whether clients trust the root is not checked. A certificate from certbot is also rejected when it is at or below the alert threshold and the installed one lasts longer: the store is then out of date.
3. Save the current files, then write the new ones. Each file is replaced in one step, and has its owner and mode before it has its name. If nothing differs, nothing is written.
4. Reload or restart the services. Check that each is active, and with `tls_check` that it presents the new certificate.
5. If step 4 fails, restore the previous files, apply them to the services, and fail with the reason.

`put` may run during a renewal. Certbot writes each new certificate as a complete, numbered set in `archive/<name>/`, and only then moves its links in `live/<name>/`, one at a time. `put` follows the link of the certificate once and reads the rest of that set, so it gets the old certificate or the new one, never a mixture. Only a very first request can be read half-written; validation then rejects it, and the next run installs it. A store copied without links is read as it is. Whoever supplies the source `files` should replace its files quickly; validation rejects a mixture.

An install is *pending* from step 3 until step 4 succeeds. A run that was interrupted in between is finished by the next one, even though the files no longer differ. The saved files are always the last ones that the services accepted.

Directories are created but not rolled back. Only the last accepted set is kept.

### Put on a Synology NAS

The method `synology` takes the same steps, with an import in place of step 4's reload:

- **The files** go into `/var/lib/cert_get_put/synology/<id>/`, which only root can open. The previous set, the pending state and `rollback` work on them as for any other target.
- **The import** calls DSM's own program, `synowebapi`, as root on the NAS: `SYNO.Core.Certificate.CRT` `list` and `SYNO.Core.Certificate` `import`, and after a failed first import `SYNO.Core.Certificate.CRT` `set`. It finds the certificate by its description, and stops when two have it. DSM gets copies, which are removed afterwards; those of a run that was killed are removed by the next one. No key is on a command line, and what DSM prints is never shown, only the number of an error.
- **Whether there is something to do** is asked of DSM as well. A certificate that somebody changed there comes back at the next run.
- **Services:** DSM decides which certificate a service uses. A renewal keeps that, and a certificate that is the default stays it. A first import is assigned to nothing: `put` accepts it, asks no port, and fails at its end with what to do in Control Panel. The other certificates and hosts go on.
- **`default: true`** makes a first import the default certificate, if the NAS has a single other one, its own. Otherwise it is a first import like any other. The number of the certificate that was the default before is noted in our folder until the new one is accepted, so it also survives a run that is killed. If the owner of the NAS makes another certificate the default meanwhile, or puts one in the place of the NAS's own, that choice stays.
- **`tls_check`** is asked at every run, also when nothing is new, because the certificate may be assigned to another service only. It waits up to `cert_get_put_synology_wait_seconds`, because DSM may restart its web server by itself after it has answered.
- **One that was imported by hand** with our description is copied from DSM's own folder before the first import, and is the previous certificate from then on. If its files can't be read, nothing is replaced.
- **After a failure** the previous certificate is imported again, and the port asked for it. After a failed first import there is none: the files are removed, the certificate that was the default before is made it again, and one that DSM took in spite of the failure stays in its list. Where DSM doesn't give the default back, the message names the certificate that a person has to choose.
- **`rollback`** always looks at what DSM has, so it can be repeated after one that failed on its way.

**Limits.** Synology documents neither the program nor the import, so an update of DSM may change them. The import then fails, and DSM keeps the certificate that it has. The method was tested with a stand-in for the program, and **not yet on a real NAS**. Ansible needs Python 3.9 or later on the target. DSM's own may be older; then install Synology's Python package, and set `ansible_python_interpreter` for this host.

## Secrets

### Credentials

This covers the DNS provider's credentials and the key for external account binding.

| Step | Where they are |
|---|---|
| Input | Settings that read the environment of the controller, or files on the get host that only their owner can read |
| One-off run | `0600` files in a new `0700` directory under the state directory; removed when the run ends, also after a failure |
| Timer | The caller's files, which this project never writes |
| Container | The same files, mounted read-only in `/run/cert_get_put/`. Those for the environment are also in the environment of the container, which root can read on the get host while it runs. |

- They **MUST NOT** appear in a process argument, a log, an image or this repository.
- Every value in these files is removed from certbot's output, on both paths, also in its URL, JSON and Base64 forms, and inside a longer Base64 text such as a `user:password` header. Values with fewer than four characters stay, because they would garble the text. This happens on the get host, so the content of a file there never reaches the controller.
- Settings with an empty value, or with one that certbot could not read back, stop `get` at once. The message names the key, never the value.
- Give them access to DNS records of the needed zones only.
- If the controller is killed during a run, remove `<state>/credentials.*` by hand.

### Where private keys exist

| Place | Mode | How long |
|---|---|---|
| Get host: `<state>/<environment>/archive/<name>/privkey*.pem` | `0600`, in a `0700` directory | Until removed; certbot keeps older versions |
| Get host: `<state>/<environment>/accounts/` (the ACME account key) | `0600` files in the same `0700` directory | Until removed |
| Pickup host, if it is not the get host: `<pickup dir>/<environment>/` | Closed to other users | As long as the copy or mount exists |
| Controller: memory | | During `put` |
| Controller and target: Ansible's temporary files | `0600`, in `0700` directories | With `pipelining = True` there are none. Without it one task, and longer after a run that was killed |
| Target: the path in the list | As listed; never open to every user | Until replaced |
| Synology NAS: `/var/lib/cert_get_put/synology/<id>/`, and DSM's own folder of certificates | `0600`, in a `0700` directory; as DSM sets it | Until replaced |
| Target: `<backup dir>/<id>/previous/` | `0600`, in a `0700` directory | Until the next install |

The [usage guide](../usage.md#the-path-of-a-key) shows which setting controls each place.

`put` does not need the ACME account key, but it is in the same directory on the get host. A copy made for `put` **SHOULD** leave out `accounts/`.

Turn on `pipelining` in `ansible.cfg`. With it a key or the DNS credentials are in no temporary file, neither on the controller nor on the host. Without it Ansible writes each module with its arguments, these secrets among them, to a temporary file on both for a moment. A task that writes a secret **MUST NOT** use Ansible's `copy` or `template`, which make temporary files with `pipelining` too.

## Extension points

- **A DNS provider** is settings only: a certbot plugin and an image that holds it. Add a file to `examples/providers/`.
- **A source** is a task file `roles/put/tasks/source_<type>.yml` that sets `cert_get_put_certificate_pem`, `cert_get_put_chain_pem` and `cert_get_put_key_pem`, or the reason in `cert_get_put_rejection` when it has no certificate.
- **An install method** is a task file `roles/put/tasks/method_<name>.yml` that receives the validated `cert_get_put_bundle`. It **MUST** change nothing when nothing differs, **MUST** support check mode, and **MUST** return to the previous certificate on failure. `method_synology.yml` is an example for a device that keeps certificates itself.

Both are registered in `plugins/plugin_utils/certificates.py`, which also checks their keys.

## Validation

`make check` **MUST** pass before a change is merged. GitHub Actions runs the same gates, with a runner for each file of integration tests. Its job `check` passes only if all of them succeeded.

| Gate | Covers |
|---|---|
| `yaml-lint`, `ansible-lint`, `ansible-syntax` | Style, and that every playbook parses |
| `test-unit` | The list, the renewal window, the alert threshold, validation, install and rollback logic |
| `test-integration` | The playbooks, against local containers |
| `secret-scan` | Git history and staged files |

The integration tests contact no CA and no DNS provider. Get runs the pinned certbot images on a Podman network without a route out, against [Pebble](https://github.com/letsencrypt/pebble) (an ACME server for tests) and two DNS providers: a fake Cloudflare API, and a BIND server that takes signed updates. With BIND, Pebble really looks up the DNS record, and requires external account binding. Put runs against a Debian 13 container with systemd, and for the method `synology` against one with a stand-in for DSM's program, which follows what published scripts say about the real one. To test renewal, a certificate of a chosen age takes the place of the one in the store, and the timer's generated command runs on that store. `get` runs without root on the machine that runs the tests, which is Linux in GitHub Actions and may be macOS elsewhere. The local runner's get host is a container of the pinned Cloudflare image on the same network, without Podman, so that certbot runs from its `PATH`. The first run downloads images, Python packages and one Ansible collection.

Every integration run also checks that no key and no credential appears in the output at `-vvv`.

Not covered: a real CA, a start by the timer itself, the API of a real DNS provider, a real Synology NAS, SELinux in enforcing mode on a target, and Linux distributions other than Debian 13.
