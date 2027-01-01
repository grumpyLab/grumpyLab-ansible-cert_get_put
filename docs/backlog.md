# First Version: Backlog

**Status:** Working backlog for the first version  
**Intended path:** `docs/backlog.md`  
**Last updated:** 2026-12-28  
**Audience:** Maintainer, contributors  
**Scope:** What is open after the first version

The first version gets, installs, checks, and rolls back certificates, and has run only against local containers. Items are in dependency order.

## 1. Review

- [ ] Review the [decision records](./decisions/README.md); they are proposed until the first version is merged.

## 2. Decisions

- [ ] **Releases:** pin commits, or tag versions? Recommendation: pin commits until the first real run, then tag.

## 3. First real use

- [ ] **Staging:** request one certificate from Let's Encrypt staging with real credentials. A second run must report `changed=0`.
- [ ] **Production:** request the same certificate, install it on one host, and run `check`.
- [ ] **Timer:** enable it on a Podman host, and confirm that a scheduled renewal works.
- [ ] **Two jobs:** schedule `get` and `put_and_check`, and confirm that a failed run of each reaches a person.

## Follow-ups (not blocking)

- [ ] Keep the CA account key out of the place where `put` picks up certificates. Today only a copy can leave it out.
- [ ] A store that is not a directory on a host: a secrets manager, or object storage.
- [ ] Test `get` from inside a container, with the get host over SSH and with a remote Podman connection.
- [ ] Let `put` go on with the next host when one does not answer, and report it at the end.
- [ ] Fail when `--limit` leaves out the get host, where `get` now does nothing and succeeds.
- [ ] An alert threshold per certificate, for six-day certificates next to longer ones.
- [ ] Follow the CA's renewal hints (ARI), on both paths.
- [ ] Install methods for more devices with an API, such as a firewall.
- [ ] Try the method `synology` on a real NAS: the import, what restarts, `default: true`, and whether everything survives an update of DSM.
- [ ] STARTTLS in `tls_check`, for services without a dedicated TLS port.
- [ ] Test more DNS providers, and one that takes environment variables only.
- [ ] More than one `custom` ACME server in one state directory.
- [ ] A setting for the root certificate of a private ACME server.
- [ ] Update pinned images, actions, and tools automatically.
- [ ] Test on a distribution that enforces SELinux.

## Proxmox VE nodes

**Result (2026-12-12):** the install method `file` already works for a node's web interface and API. No code has to change. `put`, a second run without changes, a renewal, and a rollback passed in a container with the cluster file system of Proxmox VE 9 (`pmxcfs` of pve-cluster 9.1.18, in local mode). No node and no `pveproxy` took part.

**Recommended target:**

```yaml
targets:
  - hosts: [pve_nodes]
    files:
      - {content: fullchain, path: /etc/pve/local/pveproxy-ssl.pem, owner: root, group: www-data, mode: "0640"}
      - {content: key, path: /etc/pve/local/pveproxy-ssl.key, owner: root, group: www-data, mode: "0640"}
    services: [{name: pveproxy, action: reload}]
    tls_check: {port: 8006}
```

- **Owner, group, and mode must be exactly these.** The file system [sets them by path](https://pve.proxmox.com/pve-docs/chapter-pmxcfs.html). It accepts a `chown` or `chmod` to the values that a file has anyway, and refuses any other. With the defaults of this collection `put` stops, and changes nothing.
- Replacing a file in one step works. Backups are outside `/etc/pve`, so they are not affected.
- **The key reaches every node of the cluster,** because `/etc/pve` is replicated. Root and the group `www-data` can read it there. To keep it on one node, Proxmox VE can read it from another path: [`TLS_KEY_FILE`](https://pve.proxmox.com/pve-docs/pveproxy.8.html) in `/etc/default/pveproxy`. Not tested.
- Never write `pve-ssl.pem`, `pve-ssl.key`, or the files of the cluster's own CA. The nodes use them among themselves, and [the documentation forbids it](https://pve.proxmox.com/pve-docs/chapter-sysadmin.html#sysadmin_certificate_management).
- Remove the node's own ACME domains, if it has any. Otherwise its daily job replaces the same files once their certificate is close to its end.
- Without quorum `/etc/pve` is read-only, and `put` fails. The next run repeats it.

**Not recommended:** `pvenode cert set`. It writes the same files and checks that key and certificate match, which `put` does before. It has no check mode and cannot return to the previous certificate after a failed service check. A method of its own would only be worth it if a later version refused direct writes.

**Open:**

- [ ] Run `put`, `check`, and `rollback` once on a real node, and confirm that a reload of `pveproxy` presents the new certificate and keeps open sessions.
- [ ] Add the target above to `examples/`, and the rules to the usage guide.
- [ ] A lasting test: the cluster file system in a container. Its package exists for amd64 only, and the container needs FUSE.

## Validation at hand-off

- `make check`: passes locally and in GitHub Actions.
- Not exercised: Let's Encrypt, the API of a real DNS provider, and a renewal started by systemd. The command that the timer starts is tested.
