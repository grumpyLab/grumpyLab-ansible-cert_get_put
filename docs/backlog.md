# First Version: Backlog

**Status:** Working backlog for the first version  
**Intended path:** `docs/backlog.md`  
**Last updated:** 2026-12-12  
**Audience:** Maintainer, contributors  
**Scope:** What is open after the first version

The first version gets, installs, checks and rolls back certificates, and has run only against local containers. Items are in dependency order.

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
- [ ] Install methods for devices with an API, such as a firewall or a storage appliance.
- [ ] STARTTLS in `tls_check`, for services without a dedicated TLS port.
- [ ] Test more DNS providers, and one that takes environment variables only.
- [ ] More than one `custom` ACME server in one state directory.
- [ ] A setting for the root certificate of a private ACME server.
- [ ] Update pinned images, actions and tools automatically.
- [ ] Test on a distribution that enforces SELinux.

## Validation at hand-off

- `make check`: passes locally and in GitHub Actions.
- Not exercised: Let's Encrypt, the API of a real DNS provider, and a renewal started by systemd. The command that the timer starts is tested.
