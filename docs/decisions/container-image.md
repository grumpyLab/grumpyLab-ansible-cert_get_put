# Decision Record: Container Image

**Status:** Proposed  
**Intended path:** `docs/decisions/container-image.md`  
**Last updated:** 2026-12-11  
**Audience:** Maintainer, contributors  
**Scope:** Which image runs certbot

## Decision

Use the official `certbot/dns-cloudflare` image, pinned by its multi-architecture digest. Build no image here.

## Why

- It already holds certbot and the Cloudflare plugin, built and tested together by the certbot project.
- An image of our own would need a registry, a build pipeline and security updates, and would add nothing.
- A digest cannot change underneath a run. The same digest covers amd64 and arm64.

## Consequences

- An update is a reviewed change to one line, and `make check` then runs the new image.
- Another DNS provider means another official image, or a reason to revisit this.
