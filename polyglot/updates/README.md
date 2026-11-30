# Published SDK workflow updates

Run all nine PHP/Python/Rust client/update-handler directions from the prepared
Sample App development container:

```bash
scripts/playground doctor
while IFS= read -r assignment; do export "$assignment"; done \
  < <(scripts/resolve-current-artifacts.sh)
SDK_UPDATES_COMPOSE_PROJECT_NAME=sample-app-sdk-updates scripts/sdk-updates.sh
```

To qualify authored validators on published packages, use the same command as
the hosted update check:

```bash
SDK_UPDATES_COMPOSE_PROJECT_NAME=sample-app-update-validators scripts/sdk-updates.sh --validators
```

This mode resolves and prints the validator-capable published tuple. In every
PHP/Python/Rust client-to-worker direction, the authored echo validator approves
the original input and the handler returns its recorded result. A second input
must return the SDK's typed pre-acceptance rejection for the original run. Its
history must contain one `UpdateRejected` audit event and no acceptance,
application or completion for that request. Worker logs confirm the approval
and detect an invalid input entering the handler. The validated update
requires a live worker before acceptance. The existing unvalidated echo
still exercises acceptance with workers offline, replacement and duplicate
recovery on the same tuple.

The checked-in tuple pins published Server, PHP/Python SDK packages and Rust
crate versions. The command builds the existing workers, starts an isolated
MySQL and native Server stack, and exercises each of the three client languages against
each of the three handler languages. These are client-to-handler directions.
The Server's existing update experiment separately covers its embedded probe,
PHP process boundary, Python SDK surface fixtures, validators and diagnostics.

The Rust worker's registration includes handler argument contracts and declared
signals that Server records when starting a run.

Each call checks the named handler's result through the real SDK client and
persisted `UpdateAccepted`/`UpdateCompleted` history. It then kills all three
workers, accepts an update while those processes are absent, starts replacements,
and requires the same update/run identities and one completion. Repeating the
request returns that original completion. A failed Rust handler must persist a
failed update while leaving its workflow live. All three original workflows
finish once after a signal.

Set `SDK_UPDATES_FINISH_RACE_REPETITIONS` to run up to twenty additional Rust
runs after the matrix. Each receives three signals and one stateful update,
then receives its completion signal immediately after the update acknowledgement.
The command requires the original run, exact final state, one workflow completion
and one application of each signal. Actions runs ten repetitions. This probes
the replay window without waiting for an extra query or signal-wait checkpoint.
It uses the same published packages and isolated stack.

A result error prints the current run, complete history, API diagnostics and registered workers
before cleanup. These bounded observations retain the original error and help
distinguish an undelivered task from failed replay or an absent worker.

The PHP 2.x recipe also enabled Apache poll metadata in its Server container.
Native Server 3.x has no Apache front end, so failure logs contain only the
native Server's own output alongside the Rust replay and callback records.

The Python client must raise `UpdateFailed` with the handler's message and
matching workflow, run, update and failure IDs. Repeating that failed request
must return the same error identities with one durable failed completion.

A Rust query and update inspect the same original workflow input and committed
signals before and after worker replacement, including a map argument, one nested
array argument and no arguments. The update result must also match
its persisted completion. This exercises the immutable state snapshot that a
stateful handler uses to reconstruct its input and prior signal deliveries.
The Rust workflow consumes these three signals before waiting for completion.

All nine client/handler directions also increment workflow state. Each original
run accumulates three changes and records their request identities in order.
Queries must return this accumulated value without adding workflow history.
After all workers are killed, another increment and its duplicate are admitted
for each run. Fresh workers must recover the prior state, apply that increment
once and return the original accepted identity. Repeating the earlier completed
updates through all three clients returns their original results, while queries
retain the latest state. Each final workflow result must contain that same state.
The queued mutation recovery check allows 90 seconds for the normal 60-second
task lease to expire after SIGKILL. It repeats only the same accepted request,
reports the measured wait and fails on changed identities, failed outcomes or
an expired recovery budget. A short HTTP wait returning acceptance does not
complete this recovery check.

Python uses its bound update and query methods. PHP reconstructs state through
the documented committed-history context. Rust reconstructs a typed workflow
instance and queries its detached replayed state. PHP and Rust update handlers
apply the current request after recovering earlier applied updates. Server
records the new application when it commits the handler's completion. These
authoring surfaces share the same durable outcome.

The installed Rust crate must return `UnsupportedUpdateValidators` for a
registration contract with an empty validator name. Rust SDK 4.25.0 and later
support authored pre-accept update validators on compatible Server versions.
The registration check covers malformed declarations. Use `--validators` for
authored validator execution. Loss during an external effect and other update
ordering races require their own checks.

The command prints the exact tuple, Server digest, UTC interval, SDK results,
run/update identities and relevant durable events. Report the scenario outcomes
on the owning issue. Its exit trap removes the task stack, volumes and worker
images on success or failure. If externally interrupted, clean up with the same
project name:

```bash
COMPOSE_PROJECT_NAME=sample-app-sdk-updates \
  docker compose -f polyglot/docker-compose.yml down --volumes --remove-orphans
```
