# Shared agent instructions

These rules are for every contributor, human or agent. Tool entry points such as `CLAUDE.md` refer to this file and do not copy it.

## Canonical sources

Read these before changing anything: [README.md](README.md), then the [architecture](docs/specifications/architecture-specification.md), [technical](docs/specifications/technical-specification.md), and [data](docs/specifications/data-specification.md) specifications, and the [repository structure guide](docs/specifications/repository-structure-specification.md).

The specifications are normative and use RFC 2119 keywords. If a request would break one, raise the conflict instead of working around it. Each topic has one canonical home: change it there, and link to it from elsewhere.

## This repository is public

- Never commit a secret, or a real name, host, address, domain, or email of anyone who uses this project. That includes commit messages, pull requests, and decision records.
- Use `example.com` names and the documentation address ranges (`192.0.2.0/24`, `2001:db8::/32`).
- Describe needs in general terms. Do not say what any particular installation looks like.
- Test keys and certificates are generated during the test run, never committed.

## Changes

- Validate every change with `make check`. It needs Podman, and fetches the pinned gitleaks itself.
- Never contact a certificate authority (staging included) or a DNS provider from a test, and never use a real credential in one.
- No role, playbook, or plugin may know a DNS provider. A provider is a file in `examples/providers/`.
- A task that handles a private key or a credential uses `no_log: true`. Report its failure from a separate task that prints only safe text.
- A new certificate is a list entry, never code. A new source or install method follows [the extension points](docs/specifications/technical-specification.md#extension-points).
- Pin images by multi-architecture digest, GitHub Actions by commit, and Python tools by version.
- Record a choice that others might question in [docs/decisions](docs/decisions/README.md), and open work in the [backlog](docs/backlog.md).
- Work on a branch and open a pull request. Merging, tagging a release, and publishing to Ansible Galaxy are the maintainer's.
