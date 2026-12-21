# Better Stack reporting

Sanitized errors and command analytics are **on by default** starting with 1.1.1.
No account, token file or setup is required. The distributed app uses a public,
ingestion-only Better Stack DSN for error envelopes and structured log envelopes.
Successful activity is stored as Logs, never as error issues. No private source
or management token is bundled. The runtime remains Python 3.10+ and stdlib-only.

## Opt out

Disable all reporting before running any wrapper command:

```sh
export GB_TELEMETRY=0
# Alternatively: export DO_NOT_TRACK=1
```

Or disable just one channel:

```sh
export GB_TELEMETRY_ERRORS=0
export GB_TELEMETRY_ANALYTICS=0
```

Put the chosen exports in your shell profile or service environment for persistence.
`0`, `false`, `off` and `no` are accepted case-insensitively as disabled values.
The global opt-out and DO_NOT_TRACK take precedence over channel settings.
Opting out starts no reporting worker, opens no token file, and sends no telemetry.
Unset the opt-out variables to restore the default. Neither opt-out nor configuration
status requires a network connection.

```sh
geekbench7-linux telemetry        # show configuration status offline
geekbench7-linux telemetry --test # explicitly verify both enabled channels
```

`--test` sends a synthetic exception and log in the verification environment and
exits nonzero if any enabled channel fails or all channels are disabled. HTTP
acceptance alone does not prove indexing: inspect both Errors and Logs. `doctor`
also includes the two configuration status booleans.

## Optional managed destinations

Set `GB_TELEMETRY_DSN` to your own Better Stack DSN to redirect both channels.
For a separate private HTTP Logs source, configure `GB_TELEMETRY_ENDPOINT` and
`GB_TELEMETRY_TOKEN_FILE` (or inject `GB_TELEMETRY_TOKEN` with a secret manager).
Token files should have mode 0600. A partial HTTP override fails closed; it never
falls back to the maintainer destination. Keep private HTTP source and management
tokens out of distributed packages, source control, arguments and shell history.
The explicit opt-out switches still override all destination configuration.

## Data and privacy contract

Logs contain a fixed event name, random event ID, wrapper release, command name,
architecture bucket, exit code, elapsed milliseconds, severity, and sample rate.
Failures also include exception class. Errors include the same correlation event
ID, release, command, architecture, exception class, and up to 32 wrapper stack
frames with repository-relative file, function and line. Exception messages are
replaced with fixed text. No local variables or source snippets are collected.

Never collected: license keys, raw arguments, exception messages, user/host names,
absolute paths, environment variables, benchmark output, results or hardware
inventory. There is no persistent user or machine identifier, replay, or unique-user
count. Better Stack receives the network connection's source IP as any HTTP service
does; the wrapper does not put IP addresses in events.

Successful commands produce `command_completed`; failures produce `command_failed`.
Nonzero return codes are error-level logs. Expected usage/environment refusals
are warnings and do not create Errors issues. Exceptions from dispatch preserve
their original traceback and CLI exit behavior. Help/parser exits and Ctrl-C do
not create issues. `telemetry` status is deliberately not instrumented.

`benchmark_handoff` means the wrapper located Geekbench and is about to call
`execv`; it is **not** a completed benchmark or score. Delivery happens before
`execv`. The benchmark replaces the wrapper process, so reporting cannot run
alongside benchmark computation. An exec failure is reported separately.

## Delivery limits

Each outcome sends at most one request per enabled channel, no retries, no disk
queue, no periodic worker. A daemon worker waits at most 750ms in the caller, with
400ms socket timeouts. DNS can outlive that wait but cannot hold process exit or
survive exec. Network/configuration failures never change the command result.
Only exact HTTPS Better Stack ingestion host shapes are accepted; redirects and
environment proxy forwarding are disabled. Delivery is best effort, not an audit
trail. Sampling is currently 1; counts describe received events from clients that have not opted out.
This bounds work per invocation, not account-wide cost or malicious traffic.

## Maintainer resources and verification

- Default Logs and Errors application: `3006562`, EU Central.
- Optional managed HTTP Logs source: `3006561`, `geekbench7-linux`, EU Central.
- Errors application: `3006562`, linked to the source, EU Central.
- [Errors](https://errors.betterstack.com/team/t657889/errors?s=3006562)
- [Logs source](https://telemetry.betterstack.com/team/t657889/sources/3006561)

Before release, run unit/privacy/transport tests and the container lint, coverage,
packaging and smoke checks. Send `telemetry --test` with the default configuration, then
query both destinations and confirm the same event ID, version, sanitized stack
and verification environment. Resolve only the synthetic group after inspection.
Check production Errors and GitHub issues separately; a successful POST is not a
clean release gate.

## Lessons reused from RoRadio and Whisper Pro ASR

Both project chats were consulted for this integration. RoRadio separates public
error ingestion from private Logs and management credentials, scrubs data before
sending, and requires readable stacks plus actual receipt verification. Whisper
Pro ASR found successful startup/task events creating false error issues and
emphasized preserving original tracebacks and checking every active tracker.
Here, default activity uses structured log envelopes and goes exclusively to Logs, exceptions to Errors, stack frames retain
line numbers, and channel failures are independent. There is no older tracker in
this project. Unlike their larger runtimes, this CLI keeps the stdlib-only contract
and uses bounded direct delivery rather than installing a background SDK.

The managed HTTP source’s [command health dashboard](https://telemetry.betterstack.com/team/t657889/dashboards/1259625)
shows command activity and outcomes, average duration by command, release and
architecture distributions, and explicit delivery verification. Source metrics
extract `event`, `command`, `release` and `arch` labels plus `command_duration_ms`
with average, maximum and histogram aggregations. Verification traffic is excluded
from usage charts. These are command counts, not installation or unique-user counts.

Default structured Logs are stored with application `3006562`; their fixed analytics
fields are under `attributes`. Query that application’s Logs for command outcomes,
duration, architecture and release. The existing managed HTTP source and its
extracted metrics remain available for installations using HTTP overrides.

The dashboard’s **Default reporting — 1.1.1+** section shows received analytics
Logs (including explicit verification), error-delivery verification by release,
and production exception counts. Detailed command, duration and architecture
analysis uses the application’s raw Logs; these fields are not pre-aggregated
labels in Better Stack’s Errors-application metrics schema.
