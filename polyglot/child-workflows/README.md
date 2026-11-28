# Cross-language child workflows

## Published failure and recovery qualification

Run this command from the prepared Sample App development container:

```bash
scripts/playground doctor
while IFS= read -r assignment; do export "$assignment"; done \
  < <(scripts/resolve-current-artifacts.sh)
SDK_CHILDREN_COMPOSE_PROJECT_NAME=sample-app-sdk-children scripts/sdk-children.sh
```

It builds the existing PHP, Python and Rust workers from the frozen published
tuple, starts an isolated native Server/MySQL stack and runs all nine
parent/child directions through completion, typed child failure, and cold
recovery. For recovery, every child waits for a declared signal. The runner
records all three workers exiting after SIGKILL, then records the signal
acknowledged for each child while the workers are absent. Three replacement
containers must resolve those exact signals against the original child waits.
Each pair keeps its original parent, child, and relationship identities with
one schedule, start, and completion. Results and failures must match the
persisted parent and child histories.

All nine directions also use cooperative cancellation with
`WAIT_CANCELLATION_COMPLETED` and `RequestCancellation`. Each request gets one
30-second cleanup budget. The child records its cancellation context and starts
a shielded cleanup timer. All workers are killed during that timer. Duplicate
requests while workers are absent must return the original identity and
deadline. Replacement workers must replay the original delivery and timer,
finish child and parent cleanup, and close both original runs as Cancelled
before that deadline. The published CLI and Server API must explain the same
complete cascade with its original lineage and completed cleanup.

The verifier allows up to 30 seconds to observe each original parent and child
pair, including its history requests. It may observe a pair after its cleanup
deadline because inspecting earlier directions takes time. Both durable
`WorkflowCancelled` timestamps and cleanup completion timestamps must still
precede the original deadline. Missing or late completion fails the experiment.

Original and duplicate requests from the published Python SDK pass through an
isolated attribution gateway. It preserves the real token and protocol headers
while injecting five forged identity body fields and eleven headers. Each
direction requires successful HTTP 202/200 receipts with the original request
identity and deadline. Root history must record the authenticated legacy token
actor, and the same requester and control-plane source must remain in both
cancellation contexts, cleanup markers and CLI/API cascade requests after replay.
Propagation, delivery and cleanup are internal events with explicit null audit
principals. They preserve the requester in the context. Worker inspection proves
SIGKILL exit 137 without OOM and distinct replacement containers.

The command repeats all nine cancellation directions with a named runtime-token
operator. (The PHP 2.x Server also ran an auth-disabled anonymous batch; native
Server 3.x refuses `DW_AUTH_DRIVER=none` in release images, so that batch is no
longer run.) All three published SDKs
make original requests, selected by the parent language. Duplicate requests use
the child language. In token mode the duplicate uses the legacy administrator,
so it must preserve the original operator requester despite that change of
caller. Each batch repeats the physical
worker loss, cold cleanup replay and CLI/API cascade checks.

Before the operator requests, all three SDKs must reject a worker credential
with HTTP 403 `forbidden`, and a missing credential with HTTP 401 `unauthorized`.
The missing credential is refused during capability discovery, before a
cancellation POST. Actual gateway receipts and unchanged durable histories
are required for both refusals.

The same command inspects the published Waterline image through a connected
Chromium browser after each cancellation batch has converged. Each of the nine
directions has a parent desktop, parent mobile and child desktop view in all
two access modes, for 54 views. Actual selected-run HTTP responses and rendered
pages must agree with the original Server/SDK evidence on the root request,
requester, deadline, delivery, recovery and completed cleanup. Both original
runs must show Cancelled under the original root budget. The browser checks
also reject unhandled errors and horizontal overflow. Browser time is outside
the 30-second cleanup measurement.

Each parent and child pairing also covers direct `TRY_CANCEL` and `ABANDON`.
With `TRY_CANCEL`, the original parent finishes cleanup while the child still
has its original shielded cleanup timer open. With `ABANDON`, the child keeps
its original wait and returns its own result after the completion signal.
Both cases check that the late child outcome leaves the closed parent history
intact.

For normal parent completion, each pairing starts a child and holds it at its
original wait. A signal then lets the parent complete with that child still
open. The child either keeps running (`abandon`), closes immediately as
Cancelled (`request_cancel`), completes cooperative cleanup under the recorded
parent-close origin (`request_cancellation`), or closes as Terminated
(`terminate`). These 36 normal parent-close cases and 18 direct cancellation
cases add 54 original pairs to the same published-artifact experiment.

The command prints the tuple, digest, UTC interval, results and original
identities. Its exit trap removes the task stack, volumes and fixture images on
success or failure. After an external interruption, remove the same project:

```bash
export CHILD_UID="$(id -u)" CHILD_GID="$(id -g)"
# Use the disposable proof directory printed at startup.
export CHILD_PROOF_DIR=/path/to/disposable/proof
COMPOSE_PROJECT_NAME=sample-app-sdk-children docker compose \
  -f polyglot/docker-compose.yml -f polyglot/docker-compose.children.yml \
  down --volumes --remove-orphans
```

Set `SDK_CHILDREN_RESULT_DIR` to retain scenario histories, cascade output,
actual injected request receipts, physical worker-loss records and browser
summaries, HTTP responses, screenshots and rendered text. Hosted
checks retain these for 30 days. The disposable proof directory is removed by
the exit trap independently of that evidence retention.

Process loss during an external side effect requires a separate scenario.
Report the executed directions and exact tuple on the owning issue.

## Run the authoring examples manually

This example runs a parent and child in every PHP, Python, and Rust direction
against one isolated, published Server. It uses the Sample App's existing
Composer install, Python SDK in the prepared development image, and the Rust
lockfile in `polyglot/rust_worker`. It is a focused service-mode experiment, not
an embedded Laravel example or a replacement for the Server's broader child
workflow conformance runner.

Run these commands inside the prepared Sample App development environment from
the repository root. First start the local stack with a distinct Compose
project. The playground's own Rust workflow completes before returning; leave
the stack running for this experiment.

```sh
scripts/playground doctor
PLAYGROUND_COMPOSE_PROJECT=sample-app-child-matrix scripts/playground rust
```

Set the runtime URL printed by the playground. In Codespaces it normally uses
`host.docker.internal`; on a local host it normally uses `127.0.0.1`. The token
below belongs only to this disposable local stack. Do not aim this experiment
at a customer namespace.

```sh
export DURABLE_WORKFLOW_RUNTIME_URL=http://host.docker.internal:18082
export DURABLE_WORKFLOW_NAMESPACE=default
export DURABLE_WORKFLOW_TASK_QUEUE=sample-app-child-matrix
export DURABLE_WORKFLOW_WORKER_TOKEN=playground-token
export DURABLE_WORKFLOW_CLIENT_TOKEN=playground-token
```

With those variables available in each terminal, start the three workers:

```sh
php polyglot/child-workflows/php_worker.php
```

```sh
python polyglot/child-workflows/python_worker.py
```

```sh
cargo run --quiet --locked --manifest-path polyglot/rust_worker/Cargo.toml --bin child_matrix_worker
```

From a fourth terminal, run the matrix client:

```sh
python polyglot/child-workflows/client.py
```

It prints one result per parent/child direction and ends with `9/9
child-workflow directions completed`. Each result is checked for the requested
child language, unchanged input, and durable parent history containing one
child schedule, start, completion, and parent completion in order. A missing
worker or type-name mismatch fails the run instead of being counted as a pass.

Record the actual Server, Waterline, CLI, PHP, Python, and Rust versions from
the playground output and installed package/lockfiles with the run's UTC time
and nine results on the owning GitHub issue. The manual client checks
successful child completion. The automated command above adds typed failure
and cold recovery, and cooperative cancellation for all nine pairs. Saga compensation has a separate experiment.

Stop the workers, then remove only this local stack and its volumes:

```sh
PLAYGROUND_COMPOSE_PROJECT=sample-app-child-matrix scripts/playground down rust
```
