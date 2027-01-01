# Changelog

## Unreleased

### Changed defaults and behavior

- **There is no default DNS provider.** Set `cert_get_put_dns_plugin`, `cert_get_put_image`, and the credentials; `examples/providers/cloudflare.yml` has the settings for the former default. `cert_get_put_cloudflare_token`, `cert_get_put_cloudflare_credentials_file`, and the variable `CERT_GET_PUT_CLOUDFLARE_TOKEN` are gone.
- `cert_get_put_dns_propagation_seconds` is empty by default, which means the plugin's own default.
- **A certificate is renewed when 21 days are left**, not at a third of its lifetime. For a 90-day certificate that is nine days later than before. Set `cert_get_put_renew_before_days: 30` to keep the old moment.
- **The timer on the get host follows the same window**, with the per-certificate `renew_before_days`. It no longer follows certbot's own rule and the CA's renewal hints, and renews only what is in the list. Run `get` once to update an installed timer, and after each change to the list.
- **A failed renewal does not stop the other certificates.** It is a warning, with exit code 0, while more days are left than `cert_get_put_check_days`, and an error after the other certificates at or below it. A failed first or forced request is always an error.
- **`put` goes on** after a certificate that it rejects before changing anything, and fails at the end. It still stops at a service that does not accept a certificate.
- **`site` also runs `check`**, and reports every failure at its end.
- `cert_get_put_check_days` must be lower than the renewal window of every certificate from certbot. A list with `renew_before_days: 14` or less, or a `check` with a high threshold, is now refused.
- **A store or a key that is open to every user is an error**, for `get` and for `put`.
- `put` stops at once when its pickup location is missing or unreadable. It rejects a certificate at or below the alert threshold when the installed one lasts longer.
- `put` reads one complete set from the store, so it can run during a renewal.
- A window must be more than a day shorter than the certificate's lifetime. A certificate that breaks this is not renewed, and the run fails after the others.

- **`check` also fails for a certificate that does not cover every name of its list entry**, as installed or as served. A service's temporary certificate no longer passes while it has enough days left.

### Fixed

- **`get` writes the DNS credentials without a temporary file.** Until now Ansible put them into one on the controller and one on the get host, also with `pipelining`, and a run that was killed could leave them there. It holds with `pipelining`; without it Ansible still writes every module with its arguments to a temporary file on both.
- **`get` has systemd read the timer's units again when an earlier run was cut off** after writing them. Until now the timer went on with the old ones, although the new files were in place.
- **`get` leaves a masked timer or service as it is** and says so. Until now a run with new files stopped the timer then, or took the timer's mask away.
- **`get` fails in every run while systemd can't load the service or the timer,** for example with a wrong `cert_get_put_timer_schedule`, and names the unit.
- **`get` wakes a timer that is active and has no next time,** as systemd leaves it after an error in its files, and fails if it still has none.

### Added

- **A Synology NAS as a target:** `method: synology` imports a certificate into DSM's own list, and `cert_get_put_synology_wait_seconds` says how long its port may take. Tested with a stand-in, not yet on a real NAS. The method `file` is unchanged.
- **A local runner.** `cert_get_put_runner: local` runs the certbot on the get host's `PATH`, for a get host without Podman such as a toolbox container; `cert_get_put_certbot_command` names it. No timer. `get` refuses a store that the other runner made, or that was moved.
- Any DNS provider with a certbot plugin: `cert_get_put_dns_plugin`, `cert_get_put_dns_credentials`, `cert_get_put_dns_environment`, the same two as files on the get host, and `cert_get_put_dns_credentials_needed`.
- External account binding: `cert_get_put_eab_kid` and `cert_get_put_eab_hmac_key`.
- Every credential is removed from certbot's output, also in the log of the timer, and inside a longer Base64 text such as a `user:password` header.
- `cert_get_put_renew_before_days` (default `21`) and `cert_get_put_defer_failures` (default `false`).
- The playbook `put_and_check`, for a setup with two scheduled jobs: `get` by day, `put_and_check` by night. Example systemd units for both.
- `cert_get_put_pickup_host`, `cert_get_put_pickup_dir`, and `cert_get_put_pickup_become`: where `put` picks up certificates. The defaults are where `get` leaves them, as before.
- `cert_get_put_timer_dir`: where the timer's program and list are. The default is the place they had, `timer` in the state directory.
- `cert_get_put_files_only` (default `false`): install the files before a service is set up, without a step by hand.
- A [usage guide](docs/usage.md).
- First version: the `get`, `put`, `check`, and `rollback` playbooks, one certificate list, and an optional renewal timer.
