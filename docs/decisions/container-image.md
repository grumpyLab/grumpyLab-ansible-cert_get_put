# Decision Record: Container Image

**Status:** Proposed  
**Intended path:** `docs/decisions/container-image.md`  
**Last updated:** 2026-12-12  
**Audience:** Maintainer, contributors  
**Scope:** Which image runs certbot

## Decision

The user names the image, pinned by its multi-architecture digest. The examples use the official `certbot/dns-*` images. Build no image here.

## Why

- An official image already holds certbot and one DNS plugin, built and tested together by the certbot project.
- An image of our own would need a registry, a build pipeline, and security updates, and would add nothing.
- A digest cannot change underneath a run. The same digest covers amd64 and arm64.

## Consequences

- There is no default image, because each one holds the plugin of a single [DNS provider](./dns-provider.md).
- An update is a change to one line in the user's settings. The images in `examples/providers/` are updated here, and `make check` runs those of the tested providers.
- A plugin without an official image needs one that the user builds.
