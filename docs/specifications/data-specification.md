# Data Specification

**Status:** Proposed baseline  
**Intended path:** `docs/specifications/data-specification.md`  
**Last updated:** 2026-12-28  
**Audience:** Operators, contributors  
**Scope:** The format of the certificate list, `cert_get_put_certificates`

> This document is normative. The keywords **MUST**, **MUST NOT**, **SHOULD** and **MAY** are used as in RFC 2119. A complete list is in [`examples/`](../../examples/group_vars/all/certificates.yml), and every other setting is in the [technical specification](./technical-specification.md#settings).

The list is checked before anything else happens. Unknown keys are errors, every problem is reported at once, and every host must exist in the inventory, so a typing error cannot skip a host silently. The list holds no secrets.

## Certificate

| Key | Required | Default | Meaning |
|---|---|---|---|
| `name` | yes | | Identifies the entry, and names its files in the store. Lower-case letters, digits, `.`, `_` and `-`. **MUST** be unique and **SHOULD NOT** change later. |
| `names` | yes | | DNS names the certificate must cover. Wildcards are allowed. IP addresses are allowed for the `files` source only. |
| `key_type` | no | `ecdsa` | `ecdsa` or `rsa`. With the `files` source it is checked only when set. |
| `renew_before_days` | no | `cert_get_put_renew_before_days` | This certificate's [renewal window](./technical-specification.md#renewal-window-and-alert-threshold) in days. `certbot` source only. |
| `source` | no | `{type: certbot}` | Where the certificate comes from. |
| `targets` | no | `[]` | Where it goes. Without targets it is only obtained. |

## Source

`type: certbot` takes no other key.

`type: files` takes a certificate that something else supplies:

| Key | Required | Meaning |
|---|---|---|
| `certificate` | yes | PEM file with the certificate; may hold the chain after it |
| `private_key` | yes | Unencrypted PEM key |
| `chain` | no | PEM file with the issuing certificates, nearest first |
| `host` | no | Inventory host that has the files; default: `cert_get_put_pickup_host` |

## Target

| Key | Required | Default | Meaning |
|---|---|---|---|
| `hosts` | yes | | Inventory host or group names |
| `id` | no | | Tells two targets of one certificate apart when both cover the same host |
| `method` | no | `file` | How to install: `file`, or `synology` for a [Synology NAS](#a-synology-nas) |
| `directories` | no | `[]` | Directories to create first: `path`, `owner` (`root`), `group` (`root`), `mode` (`"0755"`) |
| `files` | yes | | Files to write, below |
| `services` | no | `[]` | systemd units to apply the certificate with: `name`, and `action`: `reload` or `restart` |
| `tls_check` | no | | Port where the service answers with TLS from the first byte: `port`, `address` (`127.0.0.1`), `server_name` (the first name that is not a wildcard) |

Set `tls_check` whenever the service has such a port. It is the only proof that the service really uses the new certificate. STARTTLS is not supported.

Choose `restart` for a service that reads its certificate only at start, and `reload` otherwise.

### Files

| Key | Required | Default | Meaning |
|---|---|---|---|
| `content` | yes | | `certificate`, `chain`, `fullchain` (certificate, then chain), `key`, or `combined` (`fullchain`, then key) |
| `path` | yes | | Absolute path. **MUST** be used once per host, and **MUST NOT** be a symbolic link. |
| `owner`, `group` | no | `root` | **MUST** exist on the host |
| `mode` | no | `"0600"` with a key, otherwise `"0644"` | Quoted octal. A file with a key **MUST NOT** be open to every user. |

Each target needs a `certificate`, `fullchain` or `combined` file. To let a service read its key without root, give the key the service's group and the mode `"0640"`.

Files that an entry no longer lists stay on the host; remove them by hand.

### A Synology NAS

With `method: synology`, DSM imports the certificate into its own list, as Control Panel does. `directories`, `files` and `services` are not allowed then. `hosts`, `id` and `tls_check` stay, and there are two more keys:

| Key | Required | Default | Meaning |
|---|---|---|---|
| `description` | no | The entry's name, with the target's `id` if it has one | Marks the certificate in DSM's list: letters, digits, spaces and `._()-`, 63 characters at most. A certificate that has this description already **is replaced**, also one that was imported by hand, which is kept as the previous one; no other is touched. **MUST** be used once per host. |
| `default` | no | `false` | For a new NAS: make it the default certificate. This acts only when the certificate is added for the first time and the NAS has a single other one, its own. A later choice of the owner is never taken back. [Unproven](../usage.md#a-synology-nas) in one point. |

The source **MUST** supply a chain. Set `tls_check` to a port that uses this certificate, such as `5001` for DSM's web interface.
