# Runbook

**Status:** Active; tested in containers, not yet against a real certificate authority  
**Intended path:** `docs/runbook.md`  
**Last updated:** 2026-12-28  
**Audience:** Operators  
**Scope:** Get, put, renew, schedule, check, roll back, and remove certificates

Commands assume an inventory with the certificate list, as in [`examples/`](../examples/). Settings are explained in the [technical specification](./specifications/technical-specification.md#settings). `-e '{"cert_get_put_only": ["www"]}'` limits any command to one certificate.

## Add a certificate

1. Add an entry to the list ([format](./specifications/data-specification.md)).
2. [Choose a DNS provider](./usage.md#choose-a-dns-provider), if certbot is the source and you have not yet. Supply its credentials; with the examples for Cloudflare and RFC 2136:

   ```bash
   read -rs CERT_GET_PUT_DNS_TOKEN && export CERT_GET_PUT_DNS_TOKEN
   ```

3. Preview, then request from staging:

   ```bash
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.get --check
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.get
   ```

4. Request from production, preview the install, and install:

   ```bash
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.get -e cert_get_put_environment=production
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.put -e cert_get_put_environment=production --check
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.put -e cert_get_put_environment=production
   ```

5. If the service does not use these files yet, it cannot pass its check, and `put` would remove the files again. Add `-e cert_get_put_files_only=true` to the first `put`, configure the service to use the files, and run `put` once more without it.
6. Run `unset CERT_GET_PUT_DNS_TOKEN`.

A second run of either playbook must report `changed=0`. Then [schedule both](#schedule-the-two-jobs).

## Schedule the two jobs

The [usage guide](./usage.md) compares the ways to run unattended. The recommended one is two jobs on the Ansible controller, each once a day:

```bash
ansible-playbook -i inventory.yml grumpylab.cert_get_put.get
ansible-playbook -i inventory.yml grumpylab.cert_get_put.put_and_check
```

The first renews what is due and touches no service. The second installs what changed, which may restart services, and checks every certificate. On most days nothing is due, and both report `changed=0`.

Any scheduler will do, if it can [alert on a non-zero exit code](./usage.md#turn-a-failed-run-into-an-alert). For systemd, [`examples/systemd/`](../examples/systemd/) has a service and a timer for each job:

1. Copy the four files to `/etc/systemd/system/`, and adjust the user, the paths, the times, and `OnFailure=`.
2. Supply the credentials to the first job without a prompt: either a [credentials file on the get host](#let-the-get-host-renew-on-its-own) (step 1 there, and `cert_get_put_dns_credentials_file`), or an `EnvironmentFile=` that only root can read.
3. Try both, then turn them on:

   ```bash
   systemctl daemon-reload
   systemctl start cert-get-put-get.service cert-get-put-put.service
   journalctl -u cert-get-put-get.service -u cert-get-put-put.service
   systemctl enable --now cert-get-put-get.timer cert-get-put-put.timer
   ```

For a single job, schedule `grumpylab.cert_get_put.site` in place of both.

Warnings (`WARNING: www: the request failed …`) do not fail a run. Look for them in the log now and then.

A target host that does not answer stops `put` before the hosts after it. Leave out a host that is switched off for longer, for example with `--limit 'all:!web02.example.com'`.

## Choose the numbers

| Setting | Default | Question it answers |
|---|---|---|
| `cert_get_put_renew_before_days` | `21` | From how many days before the end do we try to renew? |
| `cert_get_put_check_days` | `14` | At how many days before the end must a person know? |

**Window minus threshold is the number of days that a daily run may fail unnoticed.** With 21 and 14, seven daily tries may fail with only a warning; the eighth failure is an error, with almost 14 days left to repair it. To get through one failed try without an alert, the difference must be at least 1.

Start with the threshold: the days you need to notice and repair a problem, holidays included. Then add the failures you want to ride out.

The window counts days before the end, so it does not move when lifetimes shrink, but it takes up a larger part of them:

| Lifetime | Renewed after, with 21 days | A third of the lifetime |
|---|---|---|
| 90 days | 69 days | 30 days |
| 64 days | 43 days | 21 days |
| 45 days | 24 days | 15 days |

- Let's Encrypt suggests renewing when [a third of the lifetime is left](https://letsencrypt.org/docs/integration-guide/). The default is later than that for 90 days, and earlier for 45. Both work. For 45 days, 15 and 7 follow the suggestion more closely and still leave eight days of retries.
- The window must be more than a day shorter than the lifetime, and should be no more than about half of it. Let's Encrypt issues the same set of names at most [five times in seven days](https://letsencrypt.org/docs/rate-limits/).
- Six-day certificates need a window and a threshold of a few days, and the threshold applies to every certificate. They do not fit in one list with longer ones.

Which lifetimes to expect (checked on 2026-12-12):

| From | Limit for every public CA ([CA/Browser Forum](https://cabforum.org/working-groups/server/baseline-requirements/requirements/)) | Let's Encrypt, default profile ([schedule](https://letsencrypt.org/2025/12/02/from-90-to-45)) |
|---|---|---|
| now | 200 days, since 2026-03-15 | 90 days |
| 2027-02-10 | | 64 days |
| 2027-03-15 | 100 days | |
| 2028-02-16 | | 45 days |
| 2029-03-15 | 47 days | |

The defaults work at every step of both schedules.

To give one certificate more time, set `renew_before_days` in its entry. After a change, run `get` once if the timer on the get host is in use.

## Let the get host renew on its own

This optional timer on the get host **only fetches**. It puts renewed certificates in the store; nothing reaches a service until `put` runs. It can take the place of the first scheduled job; the second is still needed.

1. On the get host, create the plugin's credentials file as root. Type the secret at the prompt, so that it stays out of the shell history. Here for Cloudflare; a plugin with several fields needs one line for each:

   ```bash
   install -d -m 0700 /etc/cert_get_put
   (umask 077; read -rs token; printf 'dns_cloudflare_api_token = %s\n' "$token" > /etc/cert_get_put/credentials)
   ```

2. Set `cert_get_put_dns_credentials_file` to that path (or `cert_get_put_dns_environment_file`, for a plugin that takes environment variables) and `cert_get_put_timer_enabled: true`, then run `get`.
3. Verify with `systemctl list-timers cert-get-put.timer`. Read the log with `journalctl -u cert-get-put.service`.
4. Run `get` again after each change to the list or the numbers: the timer uses a copy.

It follows the same window and threshold as `get`. The service fails only at the threshold, so watch for a failed `cert-get-put.service`.

To turn it off, set `cert_get_put_timer_enabled: false`, run `systemctl disable --now cert-get-put.timer`, and remove `/etc/containers/systemd/cert-get-put.container`, `/etc/systemd/system/cert-get-put.timer`, and `<state>/timer/`.

## Move the store to another get host

Do this when a get host is replaced, or when certificates that were requested on a workstation get a permanent home. The store moves as a whole, with the CA account, so nothing is requested again.

For another path on the same host, with the runner `podman`, the steps are the same, without step 3's group: stop the timer, copy the store, set `cert_get_put_state_dir`, and `cert_get_put_timer_dir` if the timer's directory shall not follow, and run `get`. Never run it with the new path before the copy is complete: it would find no certificates there, and request all of them again. With the [local runner](./specifications/technical-specification.md#local-runner) a store can't change its path: certbot's own files hold it, and `get` refuses the moved store.

1. Stop everything that runs `get` on the old host, the timer included.
2. Copy the store. The links and modes must survive, and the files must belong to the user that runs Podman on the new host, here root:

   ```bash
   COPYFILE_DISABLE=1 tar -C /home/operator/certificates -cf - production \
     | ssh podman01.example.com "sudo sh -c 'install -d -m 0700 /var/lib/cert_get_put && tar -C /var/lib/cert_get_put --no-same-owner -xpf -'"
   ```

   `COPYFILE_DISABLE=1` matters only on macOS.
3. Put the new host in the group `cert_get`. Set `cert_get_put_state_dir` and `cert_get_put_get_become` for it, or remove them to use the defaults.
4. Run `get`. It must say `Nothing is due.`, or name only certificates that are in their renewal window.
5. Remove the old store, with its keys.

## Roll back

A failed install rolls itself back; the message says whether the services recovered. If it says `a SERVICE STILL FAILS`, the previous files are in place and the fault is in the service: read its log.

To return to the previous certificate by hand:

```bash
ansible-playbook -i inventory.yml grumpylab.cert_get_put.rollback -e '{"cert_get_put_only": ["www"]}'
```

The next `put` installs the newest certificate again, so fix the cause first, or leave the certificate out with `cert_get_put_only`.

## Replace a compromised key

1. Request a new certificate, which always has a new key, and install it:

   ```bash
   ansible-playbook -i inventory.yml grumpylab.cert_get_put.site -e cert_get_put_force=true -e '{"cert_get_put_only": ["www"]}'
   ```

2. Revoke the old one with certbot, from the older `cert<N>.pem` in `<state>/<environment>/archive/www/`, with the `privkey<N>.pem` beside it:

   ```bash
   certbot revoke --no-delete-after-revoke --reason keycompromise --cert-path .../cert<N>.pem --key-path .../privkey<N>.pem
   ```

   **Always with `--no-delete-after-revoke`.** Without it certbot can delete everything that the store has under this name, the new certificate and its key too. With `--non-interactive` it does so without a question.

   **For a certificate that isn't from Let's Encrypt's production,** add `--server` with the address that it came from: `https://acme-staging-v02.api.letsencrypt.org/directory` for `staging`, and your `cert_get_put_acme_server` for `custom`. Without it certbot asks production, which doesn't know that certificate.
3. If the DNS credentials may be exposed too, replace them at the provider.

Each forced run counts against the CA's rate limits.

## Remove a certificate

Remove the entry from the list. Then remove by hand what stays behind:

- on the get host, `<state>/<environment>/{live,archive}/<name>` and `<state>/<environment>/renewal/<name>.conf`; if the timer is in use, run `get` first, so that it no longer expects the certificate
- on the targets, the installed files and `<backup dir>/<id>`

## When something fails

| Message | Meaning |
|---|---|
| `No usable DNS provider`, `No usable credentials` | [Choose a DNS provider](./usage.md#choose-a-dns-provider), and supply what the message names. |
| `certbot failed` | Certbot's own output follows. The old certificate stays in use. |
| `the request failed; the old certificate stays` | A warning. The next run tries again; look into it if it returns every day. |
| `the request failed, and only … days are left` | The alert threshold is reached. Find the cause in certbot's output and run `site` again. |
| `must be lower than` | The alert threshold is not lower than a renewal window. [Choose the numbers](#choose-the-numbers). |
| `must be more than a day shorter` | The CA issues certificates too short for this window, so it is not renewed. Lower the window. |
| `still due after certbot ran` | The CA issued something other than the list asks for. Do not repeat the run: each one uses up the rate limit. |
| `cannot read … Has get run for this environment?` | The store has no such certificate in the chosen environment. |
| `There is no readable store at …` | `put` looks in the wrong place, or without the needed rights. Check the host and path in the message, and the `cert_get_put_pickup_…` settings. |
| `is open to every user` | Other users can read keys. Correct the mode, and replace the keys if somebody may have read them. |
| `the store has an older certificate` | `put` reads an old copy of the store. Nothing was replaced; refresh the copy. |
| `no service of the NAS uses it` | A [Synology NAS](./usage.md#a-synology-nas) has the certificate, but nothing is assigned to it. Assign it once in Control Panel, and run `put` again. |
| `DSM refused …`, `DSM's answer … cannot be read` | The import failed, and the NAS keeps the certificate it had. If this began with an update of DSM, the import may have changed: import by hand in Control Panel meanwhile. |
| `DSM has 2 certificates with the description …` | Give all but one of them another description in Control Panel. |
| `THE NAS DOES NOT USE THEM` | The new certificate failed, and the previous one could not be imported again. Look in Control Panel, Security, Certificate, and run `rollback` once the reason is gone; it goes on from there. |
| `CHOOSE THE DEFAULT CERTIFICATE BY HAND` | A first import with `default: true` failed, and DSM did not take the named certificate back as the default. Choose it in Control Panel, Security, Certificate. |
| `port … shows another certificate, for …` | On a Synology NAS: ours is in the list, but this port's service uses another one. Assign ours to it in Control Panel. |
| `nothing was changed` | `put` rejected the certificate; the reasons follow. Other certificates went on. |
| `the certificate does not cover: …` | From `check`: the file or the service has a certificate without these names, often a temporary one, because `put` never installed the real one there. Run `put`. If the names were just added to the list, run `get` first. If `does not serve the installed certificate` is there too and nothing is wrong with the installed file, `put` changes nothing: see the next row. From `put`: the store's certificate lacks them; run `get`. |
| `does not serve the installed certificate` | The service was not reloaded, or it uses another file. `put` reloads it only when a file changes, so reload it by hand, or correct the path. |
