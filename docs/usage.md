# Usage Guide

**Status:** Active; tested in containers, not yet against a real certificate authority  
**Intended path:** `docs/usage.md`  
**Last updated:** 2026-12-28  
**Audience:** New and current operators  
**Scope:** The ways to use this collection, and how to choose between them

This guide helps you decide. The commands are in the [runbook](./runbook.md), every setting is in the [technical specification](./specifications/technical-specification.md#settings), and the list format is in the [data specification](./specifications/data-specification.md).

## What you can use it for

| You want | Use | Remarks |
|---|---|---|
| To renew and install without anybody present | [Two scheduled jobs](#two-scheduled-jobs-recommended) | Recommended |
| The same in one go | [One scheduled job](#one-scheduled-job) | Simpler, but services may restart whenever it runs |
| To build machines automatically | [Automated first use](#automated-first-use) | From a workstation, with nothing else running yet |
| To try it, or to replace one certificate now | [By hand](#by-hand) | Also safe next to a schedule |
| Renewed certificates while the controller is off | [The timer on the get host](#the-timer-on-the-get-host) | Only fetches |
| Certificates, but not their installation | [Only get](#only-get) | |
| To install certificates from another CA | [Only put](#only-put) | No DNS credentials, no get host |
| A certificate on a Synology NAS | [A Synology NAS](#a-synology-nas) | Not yet tried on a real one |

## Where things run

| Machine | Does | Needs | Holds |
|---|---|---|---|
| **Controller** | Runs Ansible | ansible-core 2.22 or later, and access to the other machines without a password prompt | Keys in memory during `put`; the DNS credentials, if they come from its environment |
| **Get host** | Runs certbot in a container, or from its `PATH` with the local runner | Podman, Python 3, and internet access to the CA, the DNS provider, and the image registry; with the local runner, certbot and its DNS plugin in place of Podman | **Every key** and the CA account key; the DNS credentials during a run, or permanently in a file |
| **Targets** | Run the services | Python 3 and systemd | Only their own certificates and keys |

One machine can have several roles. The CA never connects to any of them: it checks a DNS record, so servers without internet access can have public certificates.

The get host is the most sensitive machine. Give it to as few people and services as you can.

### The path of a key

| Step | Where | Setting |
|---|---|---|
| 1. `get` leaves it | Get host: `<dir>/<environment>/live/<name>/privkey.pem` | `<dir>` is `cert_get_put_state_dir`; the host is the one in the inventory group `cert_get` |
| 2. `put` picks it up | Pickup host: the same layout | `cert_get_put_pickup_host` and `cert_get_put_pickup_dir`; by default exactly where `get` leaves it |
| 3. It passes through | Controller: memory | None |
| 4. `put` installs it | Target: any path | `files[].path`, `owner`, `group`, and `mode` in the list |
| 5. `put` keeps the previous one | Target: `<backup>/<id>/previous/` | `cert_get_put_backup_dir` |

Choose `cert_get_put_state_dir` on purpose. It must survive a rebuild of the container, belong in a backup that is as well protected as the keys, and be closed to other users. A store or a key that is open to every user is an error for `get` and for `put`.

Leave the pickup settings alone unless the store was copied or is mounted elsewhere. They follow `cert_get_put_state_dir`, so the two cannot disagree by accident. If you do set them, whoever makes the copy must also keep it fresh: `put` installs what it finds there, and `check` reports an installed certificate that is not renewed in time.

`put` reads only `live/` and `archive/`. A copy made for it should leave out `accounts/`, which holds the key of the CA account.

## Choose a DNS provider

The CA asks for a record in your DNS zone as proof. Certbot creates it through a plugin for your provider. Nothing in this collection depends on a certain one, and there is no default: without a choice, `get` stops.

Only `get` needs a provider. `put`, `check`, and `rollback` know nothing about it.

| Provider | Settings | Status |
|---|---|---|
| Cloudflare | [`cloudflare.yml`](../examples/providers/cloudflare.yml) | Tested against a stand-in for its API |
| Your own DNS server with dynamic updates (RFC 2136) | [`rfc2136.yml`](../examples/providers/rfc2136.yml) | Tested against BIND |
| Amazon Route 53 | [`route53.yml`](../examples/providers/route53.yml) | Expected to work; not tested |
| Any other with a [certbot plugin](https://eff-certbot.readthedocs.io/en/stable/using.html#dns-plugins) | Write your own, below | Expected to work; not tested |

None of them was tested against the real service.

To use another provider:

1. Find its plugin and an image that holds certbot and the plugin. The certbot project publishes `docker.io/certbot/<plugin>` for its own plugins. For any other, build an image on top of `docker.io/certbot/certbot`.
2. Pin the image by the digest of its multi-architecture list. The registry's page for the tag shows it.
3. Read in the plugin's documentation what it needs, and fill in what applies:

   ```yaml
   cert_get_put_dns_plugin: dns-example
   cert_get_put_image: registry.example.com/certbot/dns-example@sha256:<digest>
   # The lines of its credentials file, as many as it needs.
   cert_get_put_dns_credentials:
     dns_example_user: dns-robot
     dns_example_password: "{{ lookup('ansible.builtin.env', 'EXAMPLE_DNS_PASSWORD') }}"
   # Environment variables, for a plugin that reads those.
   cert_get_put_dns_environment:
     EXAMPLE_REGION: "{{ lookup('ansible.builtin.env', 'EXAMPLE_REGION') }}"
   ```

   For a plugin with a file in another format, such as a JSON key, put the file on the get host and set `cert_get_put_dns_credentials_file`.
4. Request a certificate from staging.

### Choose a certificate authority

Let's Encrypt's staging environment is the default, and `production` is its real one. For any other ACME server, give its address:

```yaml
cert_get_put_environment: custom
cert_get_put_acme_server: https://acme.example.com/directory
# Only for a CA that binds accounts to a customer account (EAB):
cert_get_put_eab_kid: "{{ lookup('ansible.builtin.env', 'CERT_GET_PUT_EAB_KID') }}"
cert_get_put_eab_hmac_key: "{{ lookup('ansible.builtin.env', 'CERT_GET_PUT_EAB_HMAC_KEY') }}"
```

`custom` has one store. For a second such CA, use another `cert_get_put_state_dir`. The CA's lifetimes and rate limits decide the numbers in [Choose the window and the threshold](#choose-the-window-and-the-threshold); the ones in this documentation are Let's Encrypt's.

If the server's own TLS certificate comes from a private CA, add that root to the container: a `--volume=` for the file, and `--env=REQUESTS_CA_BUNDLE=` with its path in the container, in `cert_get_put_podman_extra_args`. This is not tested.

## Two scheduled jobs (recommended)

| Job | Playbook | When | Effect on services | Needs the DNS credentials |
|---|---|---|---|---|
| 1 | `get` | By day, while people are there to repair it | None | Yes |
| 2 | `put_and_check` | By night, or in a maintenance window | Reloads or restarts those with a new certificate | No |

Use any job scheduler that reports a non-zero exit code, such as Rundeck, cron, or systemd. [`examples/systemd/`](../examples/systemd/) has a service and a timer for each job.

```bash
ansible-playbook -i inventory.yml grumpylab.cert_get_put.get
ansible-playbook -i inventory.yml grumpylab.cert_get_put.put_and_check
```

The jobs do not depend on each other:

- **`get` failed or did not run.** `put_and_check` installs whatever else is new, and never replaces a certificate by one that is about to end.
- **`put` failed or did not run.** The new certificate waits in the store, and the next run installs it.
- **Both run at once.** `put` reads one complete certificate, the old or the new one, never half of each.

### Which job tells you what

| Problem | `get` fails | `put_and_check` fails |
|---|---|---|
| A renewal failed, with more days left than the alert threshold | No: a warning | No |
| A renewal failed, at or below the threshold | **Yes** | **Yes**, when the installed certificate reaches the threshold |
| There was never a certificate | **Yes** | **Yes** |
| `get` does not run any more | It cannot tell | **Yes**, at the threshold |
| `put` could not install or a service did not accept it | No | **Yes**, at once |
| `put_and_check` does not run any more | No | It cannot tell |
| A service still uses an old certificate (with `tls_check`) | No | **Yes** |
| A certificate for another name, such as a service's temporary one, or without a name that was added to the list | No | **Yes**, at once |
| A certificate without targets, only kept in the store | **Yes**, at the threshold | No |

Alert on both jobs. A job that does not run cannot report anything, and nothing else notices a missing `put_and_check`. Let the scheduler report a missed run, or watch the expiry date from outside with your monitoring.

### Example with a separate pickup location

Both jobs usually share one configuration. This one keeps the store on its own file system on the get host `podman01.example.com`, which `backup01.example.com` mounts elsewhere. Job 2 reads it there.

```yaml
cert_get_put_environment: production
cert_get_put_agree_tos: true
cert_get_put_dns_credentials_file: /etc/cert_get_put/credentials
# Also cert_get_put_dns_plugin and cert_get_put_image, as in examples/providers/.

# Job 1 leaves keys in /srv/certificates/production/live/<name>/ on podman01.example.com.
cert_get_put_state_dir: /srv/certificates

# Job 2 picks them up in /mnt/certificates/production/live/<name>/ on backup01.example.com.
cert_get_put_pickup_host: backup01.example.com
cert_get_put_pickup_dir: /mnt/certificates

cert_get_put_certificates:
  - name: www
    names: [www.example.com]
    targets:
      - hosts: [web01.example.com]
        directories:
          - {path: /etc/nginx/tls}
        files:
          # Job 2 leaves the key here.
          - {content: fullchain, path: /etc/nginx/tls/www.crt}
          - {content: key, path: /etc/nginx/tls/www.key}
        services:
          - {name: nginx, action: reload}
        tls_check: {port: 443}
```

Without the two `pickup` lines, job 2 reads `/srv/certificates` on `podman01.example.com`.

## One scheduled job

`site` does all of it: `get`, `put`, `check`. Run it once a day. Pick it when a short restart does not matter at the time of the run, or when every service reloads without interruption. One job is easier to schedule and to watch. Its exit code covers every problem in the table above.

## By hand

Every playbook can be run by hand at any time, also next to a schedule: when nothing is due, nothing changes. Use it for a first try against staging, for an urgent replacement and for a rollback. The [runbook](./runbook.md) has the steps.

## Automated first use

For a program that builds or repairs machines, for example on bare metal, before a scheduler or anything else exists. It calls the same playbooks on a workstation.

The workstation needs ansible-core, Podman, internet access, and the DNS credentials. Run Podman without root:

```yaml
cert_get_put_environment: production
cert_get_put_agree_tos: true
cert_get_put_get_become: false
cert_get_put_state_dir: /home/operator/certificates
```

The group `cert_get` then holds the workstation itself, with `ansible_connection: local`.

### What the calling program can rely on

- **No questions.** The playbooks never ask anything. Supply the credentials in the environment or as a protected file, and use SSH keys and `sudo` without a password. The same goes for SSH host keys of new machines.
- **Exit codes.** 0 means that everything asked for was done, or is a warning above the alert threshold; a first request is never only a warning. Treat every other code as a failure.
- **Repeating is safe.** After a failure, run the same command again. What was obtained is not requested again, and what was installed is not installed again. Wait a few minutes between tries, because the CA limits them.
- **One machine at a time.** Choose certificates with `cert_get_put_only`, and target hosts with `--limit`:

  ```bash
  ansible-playbook -i inventory.yml grumpylab.cert_get_put.get -e '{"cert_get_put_only": ["www"]}'
  ansible-playbook -i inventory.yml grumpylab.cert_get_put.put_and_check -e '{"cert_get_put_only": ["www"]}' --limit web01.example.com
  ```

  **Do not use `--limit` with `get`.** A limit that leaves out the get host skips the play: nothing is requested, and the exit code is still 0. For `site`, add the get host to the limit.

If the program is killed during `get`, remove `<state>/credentials.*`: it may hold the credentials.

### A service that is not set up yet

`put` checks that the service accepts the certificate, and takes the files away again if not. But a service often cannot be set up before its files exist. No step by hand is needed:

1. Install the service's package. The owner and group of the files must exist.
2. Run `put` with `-e cert_get_put_files_only=true`. It writes the files and leaves every service alone.
3. Configure the service to use the files.
4. Run `put_and_check` without that setting. It applies the certificate, checks the service, and finishes the install.

If step 4 fails, the files of the first install are removed, as with any failed install. Repair the service, and repeat from step 2. Until step 4 succeeded, `check` fails for a service with `tls_check`.

### Keep the certificates for later

Before the permanent get host takes over, [move the store](./runbook.md#move-the-store-to-another-get-host) there. Otherwise every certificate is requested again, and the CA [limits that](https://letsencrypt.org/docs/rate-limits/). For Let's Encrypt (checked on 2026-12-12):

| Limit | Number |
|---|---|
| Certificates for exactly the same set of names | 5 in 7 days, then one more every 34 hours |
| New certificates per registered domain | 50 in 7 days; a renewal of the same names does not count |
| Failed validations per name and account | 5 an hour |

A rebuild that is repeated a few times in a week reaches the first limit quickly. Keep the store between rebuilds, and develop the automation against staging, which has its own store and higher limits.

### Where the calling program may run

| Set-up | Status |
|---|---|
| On Linux, rootless Podman on the same machine | Tested |
| On macOS, with a Podman machine; the store under the home directory, which the machine can see | Tested on Apple silicon. The timer needs Linux. |
| In a container, with the workstation as the get host over SSH | Expected to work, because the get host is an ordinary Ansible host. Not tested. |
| In a container, with the Podman client connected to the workstation's Podman (`CONTAINER_HOST`) | Not tested. Podman looks up mounted paths on its own side, so the store must be mounted in the calling container **at the same path** as on the workstation. |
| In a container with certbot and its DNS plugin installed, and no Podman: `cert_get_put_runner: local`, with the container as the get host (`ansible_connection: local`) | Tested, with the pinned Cloudflare image as the container. No timer. A store made this way serves only this runner: [local runner](./specifications/technical-specification.md#local-runner). |

For a container, prefer SSH: the calling container then needs neither Podman nor the store.

## The timer on the get host

An optional systemd timer on the get host renews what is in the store. It **only fetches**: nothing reaches a service until `put` runs, and `check` does not run either. Schedule `put_and_check` on the controller as above.

Pick it instead of job 1 when the controller is often off, or must not start anything on the get host. It uses a copy of the list, so run `get` after each change. Set-up is in the [runbook](./runbook.md#let-the-get-host-renew-on-its-own).

## Only get

Leave out `targets`. The certificate stays in the store, for another tool to pick up:

```yaml
cert_get_put_certificates:
  - name: mail
    names: [mail.example.com]
```

Run `get` on a schedule. `check` looks only at targets, so `get` is the only job that reports this certificate. The other tool should follow the link `live/<name>/cert.pem` once, and read the rest of that numbered set.

## Only put

Use the source `files` for a certificate that something else supplies: an internal CA, or one that you bought. No get host, no DNS provider, and no Podman are needed.

```yaml
cert_get_put_certificates:
  - name: intranet
    names: [intranet.example.com]
    source:
      type: files
      host: ca01.example.com
      certificate: /srv/internal-ca/intranet/cert.pem
      chain: /srv/internal-ca/intranet/chain.pem
      private_key: /srv/internal-ca/intranet/key.pem
    targets:
      - hosts: [web01.example.com]
        files:
          - {content: combined, path: /etc/haproxy/intranet.pem}
        services:
          - {name: haproxy, action: reload}
```

Validation, rollback, and `check` are the same. Renewal is up to the supplier, so `check` is what warns you: schedule `put_and_check`. Both sources can be mixed in one list.

## A Synology NAS

`put` installs on a Synology NAS over SSH, with the login that Ansible uses there. It needs no account of DSM's Web API.

```yaml
cert_get_put_certificates:
  - name: nas
    names: [nas01.example.com]
    targets:
      - hosts: [nas01.example.com]
        method: synology
        tls_check: {port: 5001}
```

**Once, before the first run**
- The login **has to** be able to become root with `sudo`, without a prompt. DSM lets only members of the group `administrators` in over SSH. Whoever has that login's key can do everything on the NAS, so protect it accordingly.
- Ansible needs Python 3.9 or later on the NAS. If DSM's own is older, install Synology's Python package and set `ansible_python_interpreter` for this host to its path.

**The first run** adds the certificate to DSM's list, and fails at its end because no service uses it yet. Assign it in Control Panel, Security, Certificate, Settings, and run `put` again. Later renewals keep the assignment.

**A new NAS:** with `default: true` on the target, the first import becomes the default certificate, so that nobody has to assign it. **Unproven:** no source says whether DSM's web interface follows a new default. If it doesn't, the port shows the old certificate, `put` makes that one the default again and fails, and the step by hand remains. A NAS that has more than its own certificate is left as it is, and `put` says what to assign.

**Do the first run in a quiet hour.** DSM may restart its web server after an import. Synology documents neither the import nor what else restarts, and nobody has tried this method on a real NAS yet.

**The way back:** `rollback` returns to the previous certificate, also to one that was imported by hand under the same description before. The certificate that the NAS came with stays in the list and is never touched, so it can be chosen again in the same place.

## Keep your configuration in your own repository

Nothing about your installation belongs in this one. A repository of yours could look like this:

```text
requirements.yml                  the collection, pinned to a commit
inventory.yml                     your hosts, with one in the group cert_get
group_vars/all/certificates.yml   the list and the settings
group_vars/all/provider.yml       the DNS provider, from examples/providers/
ansible.cfg                       pipelining = True
```

- **Pin a full commit hash** that you have reviewed, as in [`examples/requirements.yml`](../examples/requirements.yml). To update, read the [changelog](../CHANGELOG.md), change the hash, and run the playbooks with `--check` first.
- **The list and the inventory** are not secret, but they describe your network. Put them under `group_vars/all/`, so that every play sees the same values.
- **Credentials never belong in a repository.** Use a file on the get host, or an environment variable that the scheduler's own secret store fills. Limit them to the DNS records of the needed zones.
- **Keys and certificates** stay in the store. Do not commit them, encrypted or not.

Start from [`examples/`](../examples/).

## Choose the window and the threshold

The renewal window says from when to try, 21 days before the end by default. The alert threshold says when a person must know, 14 by default. In between, a failure is only a warning. [Choose the numbers](./runbook.md#choose-the-numbers) explains how they work together and which lifetimes to expect.

With two jobs, a certificate renewed by day is installed the next night. That takes at most one more day, which the threshold easily covers.

### Turn a failed run into an alert

A run that needs a person has a non-zero exit code. What to do with it depends on the scheduler:

- **Rundeck and similar:** a notification on failure, and one for a job that did not run.
- **systemd:** `OnFailure=` in the two services. Write a small unit of your own for it:

  ```ini
  # /etc/systemd/system/notify@.service
  [Unit]
  Description=Report that %i failed

  [Service]
  Type=oneshot
  ExecStart=/usr/local/bin/notify "%i failed; see journalctl -u %i"
  ```

- **cron:** it mails output, not exit codes. Start a script that sends the output only after a failure.

Cause a failure once to see that the message arrives. This one changes nothing:

```bash
ansible-playbook -i inventory.yml grumpylab.cert_get_put.check -e cert_get_put_renew_before_days=366 -e cert_get_put_check_days=365
```

It fails as long as no certificate lasts more than a year, and none has a `renew_before_days` of its own.

## One certificate per service, or a wildcard?

| | One per service | Wildcard (`*.example.com`) |
|---|---|---|
| A stolen key affects | One service | Every name directly under the domain, on every host |
| The key is on | The hosts of that service | Every host that uses it |
| A failed renewal affects | One service | All of them at once |
| A new service needs | A list entry, and a request | Only a target in the list |
| Names in public logs | Each one | Only `*.example.com` |

**Prefer one per service.** A list entry is cheap here, and the damage of a mistake stays small.

**Certificates are public.** Let's Encrypt publishes every certificate in [Certificate Transparency logs](https://letsencrypt.org/docs/ct-logs/), which anyone can search, and the names stay there for good. That includes names of machines that only answer on a private network. If a name must not be known, use a wildcard for it, an internal CA with the source `files`, or a name that says nothing.

A wildcard covers one level: `*.example.com` covers `www.example.com`, but neither `example.com` nor `a.b.example.com`. List what you need together:

```yaml
cert_get_put_certificates:
  - name: wildcard
    names: ["*.example.com", example.com]
```
