# Film request availability guard

Deploy with the existing catalogue repair draft only when the indexing/recovery
operation can safely tolerate a bot restart. No catalogue mutation, Telegram
media download, or live request write was performed by this change.

- Normal result requests, missing-quality requests and supporter batches share one fresh file-evidence
  check. An indexed title alone does not prove delivery: only a relevant
  video/subtitle with a saved reusable reference or verified source qualifies;
  known missing/mismatched sources, samples and trailers do not.
- A confirmed exact identity is linked directly; requests for unspecified
  remakes are directed to choose a release year. Reviewed title spelling/alias
  pairs are bounded to the actual release year. Fuzzy corrections and
  different release years never silently fulfil a request.
- Specific quality, codec, source, container, audio language, subtitle, cut,
  and other supported evidence must match one record. Unsupported metadata
  requirements, accessibility needs, and broken-file reports stay open. The separate
  version-request and Share buttons are intentionally not displayed; search-based
  requests and existing per-file reports remain available.
- The startup sweep runs as soon as the search index is ready, then every ten minutes.
  It archives fulfilled requests on exact file evidence and redirects confirmed
  series requests (explicit episode/season scope or reviewed unambiguous show
  titles). Empty/punctuation-only requests close; uncertain titles and missing versions stay open.
- Resolution is an atomic request-record update independent of Telegram delivery.
  Notifications for closed requests are stored on the record and processed separately;
  blocked/deactivated recipients are recorded as failed, transient failures retry,
  and flood waits defer notices without blocking the cleanup. A crash between delivery
  and acknowledgement can repeat a notice. No file or title is deleted.
- Admin `/requests audit` is read-only and lists counts and up to 12 supported
  matches. No manual approval is needed for routine automatic reconciliation
  after deployment. Manual admin reply/close/delete actions remain available.
- The current implementation examines up to 500 open requests per pass; at
  most 60 notification attempts per pass. No Cloudflare D1 or catalogue
  writes are involved.
