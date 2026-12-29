# Decision Record: Installing on a Synology NAS

**Status:** Proposed  
**Intended path:** `docs/decisions/synology-nas.md`  
**Last updated:** 2026-12-28  
**Audience:** Maintainer, contributors  
**Scope:** How the install method `synology` hands a certificate to DSM

## Decision

`put` logs in over SSH, as on every other target, and lets DSM's own program `synowebapi` import the certificate as root. Our copy of the files goes through `certificate_files`, like any other install.

## Why not the Web API over the network?

It does the same import, but it needs an account that is an administrator of the NAS. Its password would have to be stored for unattended runs, and its second factor turned off or stored too. The SSH login that Ansible has anyway is enough, and nothing new is stored.

## Why not write into DSM's folder of certificates?

Published scripts that do this also have to copy the files to each service and package that uses them, and to restart those. The list of them differs between NASes and versions of DSM. The import leaves that to DSM.

## Consequences

- **The import is not documented by Synology.** Published scripts use it, with DSM 7 too. An update of DSM may change it. The module therefore reads as little as possible of the answers, stops at a form that it does not know, and looks afterwards whether DSM really has the new certificate.
- **A certificate is found by its description,** because its number is DSM's own and differs from NAS to NAS.
- **The first import is assigned to nothing.** Which service uses which certificate is a choice of the NAS's owner, and no published source was found for setting it. `default: true` is for a new NAS, where nobody has chosen yet; it acts once, and only beside the certificate that the NAS came with. That the web interface follows a new default is an assumption, so the port is asked, and the former default comes back if it doesn't.
- **The calls for services are left out.** A published library has one that assigns a certificate to a service. It is a second undocumented call with more of DSM's inner form in it, and comes only if a real NAS shows that it is needed.
- **The tests use a stand-in.** They show that `put` handles each answer, not that DSM gives it. The first run on a real NAS belongs in a quiet hour.
