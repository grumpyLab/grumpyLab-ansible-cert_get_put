# Decision Record: DNS Provider

**Status:** Proposed  
**Intended path:** `docs/decisions/dns-provider.md`  
**Last updated:** 2026-12-12  
**Audience:** Maintainer, contributors  
**Scope:** How `get` works with any DNS provider

## Decision

A DNS provider is three settings: the name of a certbot plugin, an image that holds it, and its credentials. The code derives everything else from the plugin's name. There is no default provider; `examples/providers/` has files to copy.

Credentials are a mapping for the plugin's credentials file, a mapping for environment variables, or a file on the get host for either.

## Options

| | One file per provider in the role | Settings only |
|---|---|---|
| A new provider | A change here, and a release | A change in the user's settings |
| Check of the credentials | Can know each field | Only that none is empty or unreadable |
| Third-party plugins | Only those that we add | Any, with an image of the user's |

## Why

- Certbot's plugins already share one convention: `dns-example` takes `--dns-example-credentials` and `--dns-example-propagation-seconds`. A list of our own would repeat it, and be incomplete.
- A default provider would send a wrong request, or a confusing error, for everybody who uses another one.

## Consequences

- A misspelled field is found only by certbot, when something is due. Request from staging first.
- The code cannot tell which values are secret. It therefore removes all of them from the output, also harmless ones such as the address of a server.
- A plugin that breaks the convention does not work, unless it takes its settings from the environment.
- External account binding has settings of its own, because its key must not be an argument. Certbot reads it from a file.
- Each provider in the examples says whether it is tested.
