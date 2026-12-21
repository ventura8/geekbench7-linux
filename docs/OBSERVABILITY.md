# Better Stack reporting

Reporting is **off by default**. Errors and analytics require separate opt-ins.
The wrapper stays Python 3.10+ and standard-library-only. Its small transport uses
Better Stack's HTTP Logs endpoint and Sentry-compatible error envelopes.

## Configure a managed installation

Create a Better Stack HTTP source and a linked Python Errors application in your
team. Use their exact ingestion host, source token and DSN. Never use a team API
or management token in the wrapper. Keep source tokens out of distributed packages,
source control, command arguments and shell history. Provision a private file
(mode 0600) through your deployment secret manager:

```sh
export GB_TELEMETRY_ERRORS=1
export GB_TELEMETRY_DSN='https://INGEST_KEY@sAPPLICATION.REGION.betterstackdata.com/APPLICATION'
export GB_TELEMETRY_ANALYTICS=1
export GB_TELEMETRY_ENDPOINT='https://sSOURCE.REGION.betterstackdata.com'
export GB_TELEMETRY_TOKEN_FILE='/secure/path/geekbench-source-token'
# Alternatively inject GB_TELEMETRY_TOKEN through your secret manager.

geekbench7-linux telemetry
geekbench7-linux telemetry --test
```

The first command validates local configuration without network access or printing
credentials. `--test` explicitly sends one synthetic exception and one log to the
enabled destinations. It exits nonzero when no channel is configured or a channel
does not acknowledge delivery within the budget. HTTP acceptance alone does not
prove indexing: inspect the verification event in both Better Stack Logs and
Errors. Errors use the `verification` environment; production issues remain separate.
Unset either opt-in variable or set it to `0` to disable that channel immediately.
`doctor` also includes the two configuration status booleans.

Do not embed the maintainer's source token in public installers. Reporting to a
shared maintainer account from public clients requires a separately operated,
rate-limited relay; this release does not provide such a service. Operators can
use their own Better Stack destinations without changing the app.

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
trail. Sampling is currently 1; counts describe opted-in received events only.
This bounds work per invocation, not account-wide cost or malicious traffic.

## Maintainer resources and verification

- Logs source: `3006561`, `geekbench7-linux`, EU Central.
- Errors application: `3006562`, linked to the source, EU Central.
- [Errors](https://errors.betterstack.com/team/t657889/errors?s=3006562)
- [Logs source](https://telemetry.betterstack.com/team/t657889/sources/3006561)

Before release, run unit/privacy/transport tests and the container lint, coverage,
packaging and smoke checks. Send `telemetry --test` with private credentials, then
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
Here, activity goes exclusively to Logs, exceptions to Errors, stack frames retain
line numbers, and channel failures are independent. There is no older tracker in
this project. Unlike their larger runtimes, this CLI keeps the stdlib-only contract
and uses bounded direct delivery rather than installing a background SDK.

The [command health dashboard](https://telemetry.betterstack.com/team/t657889/dashboards/1259625)
shows command activity and outcomes, average duration by command, release and
architecture distributions, and explicit delivery verification. Source metrics
extract `event`, `command`, `release` and `arch` labels plus `command_duration_ms`
with average, maximum and histogram aggregations. Verification traffic is excluded
from usage charts. These are command counts, not installation or unique-user counts.
