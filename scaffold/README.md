# A worker without an SDK

Workers and a client in bash, curl and jq. They speak HTTP to the Server, which
is all a worker needs, so the same approach works in any language. `dw scaffold`
wrote every script here, and only the `handle()` functions were edited.

## Run it

You need bash, curl, [jq](https://jqlang.org) 1.7 or later and Docker. From the
repository root:

```bash
scripts/dev scaffold         # the Server, then the three workers
scripts/dev test scaffold    # place two orders and check how they end
```

With the workers running, place an order of your own:

```bash
cd scaffold
./client.sh start order-1 '[{"order_id": "1", "item": "lamp", "quantity": 2, "amount_cents": 2500}]'
./client.sh result order-1
```

## What differs from the apps

The apps run an order-approval workflow. This example runs only the part of it
that needs no approval:

- Its workflow type is `orders.small_order`. It reserves inventory, then charges
  the payment.
- An order of $100 or more fails with a message. A workflow worker from
  `dw scaffold` runs a series of activities and can't wait for a signal or a
  timer, so nobody could approve the order. Use an SDK for that.
- There is no web page, no `status` query and no `orders.release_inventory`
  activity. You place orders with `client.sh`.

## The files

| File | What it does |
| --- | --- |
| [`orders-small-order-workflow-worker.sh`](orders-small-order-workflow-worker.sh) | Its `handle()` gets the results so far and names the next step |
| [`orders-reserve-inventory-activity-worker.sh`](orders-reserve-inventory-activity-worker.sh) | Runs `orders.reserve_inventory` |
| [`orders-charge-payment-activity-worker.sh`](orders-charge-payment-activity-worker.sh) | Runs `orders.charge_payment` |
| [`client.sh`](client.sh) | Starts a workflow and reads its result |
| [`avro_json.sh`](avro_json.sh) | The HTTP and payload code the scripts share |
| [`bin/dev`](bin/dev), [`bin/test`](bin/test) | Written by hand: run the workers, and check two orders |

## Write your own

```bash
dw scaffold worker --kind=activity --type=greet --queue=demo
```

[Workers and clients without an SDK](https://durable-workflow.com/docs/polyglot/cli-reference/#scaffold)
describes every option, including `--lang=python`.
[Avro JSON workers](https://durable-workflow.com/docs/polyglot/avro-json-workers/)
explains the protocol for a worker in another language.

The Server needs its `DW_AVRO_JSON_*` settings for these workers.
[`apps/compose.yaml`](../apps/compose.yaml) and the Codespace turn them on. On
your own Server, a script names any setting it misses.

After a change to the pinned `dw` version, run `scripts/scaffold.py`. It writes
the scripts again and keeps each `handle()`.
