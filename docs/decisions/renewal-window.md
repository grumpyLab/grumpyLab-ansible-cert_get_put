# Decision Record: Window and Threshold

**Status:** Proposed  
**Intended path:** `docs/decisions/renewal-window.md`  
**Last updated:** 2026-12-12  
**Audience:** Maintainer, contributors  
**Scope:** When to renew, and when a failed renewal is an error

## Decision

- The renewal window is a number of days before the end: 21 by default, for the whole list or per certificate. It replaces "a third of the lifetime".
- A failed renewal is an error only when no more days are left than the alert threshold, 14 by default. Until then it is a warning.
- A daily batch job does all the work. Nothing stays resident.

## Why

- With a fixed number of days, the time left to retry and to repair stays the same when CAs shorten lifetimes. A fraction would shrink it without anyone noticing.
- Window minus threshold is the number of days that a daily run may fail before someone is called. One failed try then needs nobody.
- `check` already had a threshold. One number for both means that a failed renewal and the check never disagree about what is urgent.

## Consequences

- The numbers must fit the lifetime, which only an issued certificate shows. The check is therefore made on the certificate in the store, and not on the settings. A certificate that fails it is never renewed, so it cannot use up the CA's rate limit.
- That is a problem of one certificate, not of the whole list, so the others go on.
- Very short certificates (six days) need a lower threshold for the whole list.
- A failed *forced* request is always an error: someone asked for it now, perhaps because a key leaked.
- `put` no longer stops at a certificate that it rejects before changing anything. It still stops at a service that does not accept one.
