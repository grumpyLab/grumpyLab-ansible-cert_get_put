# Architecture Specification

**Status:** Proposed baseline  
**Intended path:** `docs/specifications/architecture-specification.md`  
**Last updated:** 2026-12-28  
**Audience:** Operators, contributors  
**Scope:** Goals, principles, components and trust boundaries

> This document is normative. The keywords **MUST**, **MUST NOT**, **SHOULD** and **MAY** are used as in RFC 2119. Implementation is in the [technical specification](./technical-specification.md), and the list format in the [data specification](./data-specification.md).

## Goals

1. One list of certificates drives both getting and installing them.
2. Adding a certificate **MUST** need a list entry only, not code.
3. A bad certificate **MUST NOT** leave a service down.
4. Running again when nothing changed **MUST** change nothing.
5. The same container definition, and the same decision about what is due, **MUST** serve one-off and scheduled runs.
6. Code **MUST NOT** depend on one DNS provider or one certificate authority. Both are settings.
7. One certificate that fails to renew **MUST NOT** keep the others from being renewed and installed.

### Non-goals

- Running a certificate authority.
- Staying resident. Every part is a batch job that a scheduler starts.
- Configuring services to use a certificate. That belongs to whoever manages the service.
- Holding anyone's inventory, certificate list or secrets. Those stay in the repository that uses this collection.

## Components

```text
certificate list ──────────────┬────────────────────────────────────────┐
                               ▼                                        ▼
 CA and DNS provider ◄── Get (certbot, in Podman or local) ─► store ─► Put ─► target hosts
                                                              ▲         │
                              other sources ──────────────────┘         └─► reload, verify, roll back
```

| Component | Responsibility | Runs on |
|---|---|---|
| **Get** | Decides what is due, and asks the CA for it | The get host |
| **Store** | Holds certificates and keys, one store per environment | The get host; Put may pick up a copy elsewhere |
| **Put** | Validates, installs, applies and rolls back | The controller and the targets |
| **Check** | Reports expiry and names that are not covered, as installed and as served | The targets |

Get and Put meet only at the store, and **MUST** work as separate jobs: neither needs the other to run before it, and the exit code of each is enough to alert on. Put **MUST NOT** install a half-written certificate. Put **MUST** work with files that certbot did not produce, and Get **MUST NOT** know about targets.

## Principles

1. **Safe by default.** Let's Encrypt's staging environment is the default, and there is no default DNS provider. Production, accepting the CA's terms, the timer, and installing a staging certificate each need an explicit setting.
2. **Validate first.** A certificate is validated before anything on a target changes.
3. **All or nothing.** The files of one install succeed or are restored together.
4. **One host at a time.** An install stops at the first host where a service does not accept a certificate. A certificate that is rejected before anything changed stops no other.
5. **Alert when it matters.** A failed renewal is a warning while enough days are left, and an error after that.
6. **Few requirements.** Targets need Python and systemd, nothing more. A Synology NAS needs Python only.

## Trust boundaries

- The **get host** holds every private key it obtained and, during a run, the credentials of the DNS provider. It is the most sensitive part.
- The **controller** holds keys in memory while it installs them.
- A **target** receives only the keys that the list assigns to it.
- The **container** sees only its store, the credentials and, in a run of the timer, the timer's program and the certificate list. It can write to the store alone. It **MUST** run without capabilities and with a read-only root file system.

## Decisions

The reasoning behind these choices is in the [decision records](../decisions/README.md).
