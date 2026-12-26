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
- Likely series are routed to the configured series bot for new requests,
  without claiming they are available or automatically closing old requests.
- The 10-minute reconciliation job checks existing open requests, sends
  direct film links only for unique supported matches, records successful
  notices per subscriber, and closes only after the current subscriber set
  has been notified. Failed DMs remain open with an in-process retry delay.
  A process/network crash between Telegram delivery and recording its success
  can still produce a repeated notification on retry.
- Admin `/requests audit` is read-only and lists counts and up to 12 supported
  matches. No manual approval is needed for routine automatic reconciliation
  after deployment. Manual admin reply/close/delete actions remain available.
- The current implementation examines up to 500 open requests per pass; at
  most 60 notification attempts per pass. No Cloudflare D1 or catalogue
  writes are involved.
