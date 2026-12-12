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

- [ ] **Staging:** request one certificate from Let's Encrypt staging with a real token. A second run must report `changed=0`.
- [ ] **Production:** request the same certificate, install it on one host, and run `check`.
- [ ] **Timer:** enable it on a Podman host, and confirm that a scheduled renewal works.
- [ ] **Daily run:** schedule `site` on a controller, and confirm that a failed run reaches a person.

## Follow-ups (not blocking)

- [ ] An alert threshold per certificate, for six-day certificates next to longer ones.
- [ ] Follow the CA's renewal hints (ARI), on both paths.
- [ ] Install methods for devices with an API, such as a firewall or a storage appliance.
- [ ] STARTTLS in `tls_check`, for services without a dedicated TLS port.
- [ ] DNS providers other than Cloudflare.
- [ ] Update pinned images, actions and tools automatically.
- [ ] Test on a distribution that enforces SELinux.

## Validation at hand-off

- `make check`: passes locally and in GitHub Actions.
- Not exercised: Let's Encrypt, the real Cloudflare API, and a renewal started by systemd. The command that the timer starts is tested.
