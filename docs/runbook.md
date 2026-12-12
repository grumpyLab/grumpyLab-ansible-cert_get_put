# Runbook

**Status:** Active; tested in containers, not yet against a real certificate authority  
**Intended path:** `docs/runbook.md`  
**Last updated:** 2026-12-11  
**Audience:** Operators  
**Scope:** Get, put, renew, schedule, check, roll back and remove certificates

Commands assume an inventory with the certificate list, as in [`examples/`](../examples/). Settings are explained in the [technical specification](./technical-specification.md#settings). `-e '{"cert_get_put_only": ["www"]}'` limits any command to one certificate.

## Add a certificate

1. Add an entry to the list ([format](./data-specification.md)).
2. Supply the token, if certbot is the source:

   ```bash
   read -rs CERT_GET_PUT_CLOUDFLARE_TOKEN && export CERT_GET_PUT_CLOUDFLARE_TOKEN
   ```

3. Preview, then request from staging:

   ```bash
   ansible-playbook -i inventory.yml jdkelleher.cert_get_put.get --check
   ansible-playbook -i inventory.yml jdkelleher.cert_get_put.get
   ```

4. Request from production, preview the install, and install:

   ```bash
   ansible-playbook -i inventory.yml jdkelleher.cert_get_put.get -e cert_get_put_environment=production
   ansible-playbook -i inventory.yml jdkelleher.cert_get_put.put -e cert_get_put_environment=production --check
   ansible-playbook -i inventory.yml jdkelleher.cert_get_put.put -e cert_get_put_environment=production
   ```

5. Configure the service to use the installed paths. On the very first install, a service that does not use TLS yet fails its `tls_check`, and the files are removed again. Leave `tls_check` out, install, configure the service, then add it.
6. Run `unset CERT_GET_PUT_CLOUDFLARE_TOKEN`.

A second run of either playbook must report `changed=0`.

## Renew

Run `site` at least weekly, by hand or from a scheduler:

```bash
ansible-playbook -i inventory.yml jdkelleher.cert_get_put.site
ansible-playbook -i inventory.yml jdkelleher.cert_get_put.check
```

Only due certificates are requested, and only changed ones are installed.

## Renew on a timer

1. On the get host, create the credentials file as root. Type the token at the prompt, so that it stays out of the shell history:

   ```bash
   install -d -m 0700 /etc/cert_get_put
   (umask 077; read -rs token; printf 'dns_cloudflare_api_token = %s\n' "$token" > /etc/cert_get_put/cloudflare.ini)
   ```

2. Set `cert_get_put_cloudflare_credentials_file` to that path and `cert_get_put_timer_enabled: true`, then run `get`.
3. Verify with `systemctl list-timers cert-get-put.timer`. Read the log with `journalctl -u cert-get-put.service`.
4. Schedule `put` and `check` separately. The timer only fills the store.

To turn it off, set `cert_get_put_timer_enabled: false`, run `systemctl disable --now cert-get-put.timer`, and remove `/etc/containers/systemd/cert-get-put.container` and `/etc/systemd/system/cert-get-put.timer`.

## Roll back

A failed install rolls itself back; the message says whether the services recovered. If it says `a SERVICE STILL FAILS`, the previous files are in place and the fault is in the service: read its log.

To return to the previous certificate by hand:

```bash
ansible-playbook -i inventory.yml jdkelleher.cert_get_put.rollback -e '{"cert_get_put_only": ["www"]}'
```

The next `put` installs the newest certificate again, so fix the cause first, or leave the certificate out with `cert_get_put_only`.

## Replace a compromised key

1. Request a new certificate, which always has a new key, and install it:

   ```bash
   ansible-playbook -i inventory.yml jdkelleher.cert_get_put.site -e cert_get_put_force=true -e '{"cert_get_put_only": ["www"]}'
   ```

2. Revoke the old one with certbot, from the older `cert<N>.pem` in `<state>/<environment>/archive/www/`.
3. If the token may be exposed too, replace it in Cloudflare.

Each forced run counts against the CA's rate limits.

## Remove a certificate

Remove the entry from the list. Then remove by hand what stays behind:

- on the get host, `<state>/<environment>/{live,archive}/<name>` and `<state>/<environment>/renewal/<name>.conf`, or the timer keeps renewing it
- on the targets, the installed files and `<backup dir>/<id>`

## When something fails

| Message | Meaning |
|---|---|
| `certbot failed` | Certbot's own output follows. Nothing on any target changed. |
| `still due after certbot ran` | The CA issued something other than the list asks for. Do not repeat the run: each one uses up the rate limit. |
| `cannot read … Has get run for this environment?` | The store has no such certificate in the chosen environment. |
| `nothing was changed` | Validation failed; the reasons follow. |
| `does not serve the installed certificate` | The service was not reloaded, or it uses another file. |
