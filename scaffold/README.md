# A worker without an SDK

Workers and a client in bash, curl and jq. They speak HTTP to the Server, which
is all a worker needs, so the same approach works in any language. `dw scaffold`
wrote every script here, and only the `handle()` functions were edited.

## Run it

You need bash, curl, [jq](https://jqlang.org) 1.7 or later and Docker. From the
repository root:

```bash
scripts/dev scaffold         # the Server, then the four workers
scripts/dev test scaffold    # place four orders and check how they end
```

With the workers running, place an order of your own:

```bash
cd scaffold
./client.sh start order-1 '[{"order_id": "1", "item": "lamp", "quantity": 2, "amount_cents": 25000, "approval_timeout_seconds": 300}]'
./client.sh signal order-1 approval '[{"approved": true}]'
./client.sh result order-1
```

## What differs from the apps

The workflow is the order approval that the [apps](../apps/README.md) run: it
reserves inventory, waits for the approval of an order of $100 or more for a
limited time, then charges the payment or releases the inventory. Two things
are missing:

- **No cleanup.** If a charge fails for good or an order is cancelled, the run ends
  and the inventory stays reserved. A workflow worker from `dw scaffold` can't act
  on a failure or a cancellation. Use an SDK for that.
- **No web page and no `status` query.** You place and approve orders with
  `client.sh`.

## The files

| File | What it does |
| --- | --- |
| [`orders-approval-workflow-worker.sh`](orders-approval-workflow-worker.sh) | Its `handle()` gets the results so far and names the next step |
| [`orders-reserve-inventory-activity-worker.sh`](orders-reserve-inventory-activity-worker.sh) | Runs `orders.reserve_inventory` |
| [`orders-charge-payment-activity-worker.sh`](orders-charge-payment-activity-worker.sh) | Runs `orders.charge_payment` |
| [`orders-release-inventory-activity-worker.sh`](orders-release-inventory-activity-worker.sh) | Runs `orders.release_inventory` |
| [`client.sh`](client.sh) | Starts a workflow, sends its approval and reads its result |
| [`avro_json.sh`](avro_json.sh) | The HTTP and payload code the scripts share |
| [`bin/dev`](bin/dev), [`bin/test`](bin/test) | Written by hand: run the workers, and check four orders |

## Write your own

```bash
dw scaffold worker --kind=activity --type=greet --queue=demo
```

[Workers and clients without an SDK](https://durable-workflow.com/docs/polyglot/cli-reference/#scaffold)
describes every option, including `--lang=python`.
[Avro JSON workers](https://durable-workflow.com/docs/polyglot/avro-json-workers/)
explains the protocol for a worker in another language.

The Server needs its `DW_AVRO_JSON_*` settings for these workers and for
`client.sh signal`. [`apps/compose.yaml`](../apps/compose.yaml) and the
Codespace turn them on. On your own Server, a script names any setting it
misses.

After a change to the pinned `dw` version, run `scripts/scaffold.py`. It writes
the scripts again and keeps each `handle()`.
