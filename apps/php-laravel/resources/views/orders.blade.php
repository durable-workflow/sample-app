<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Orders · Laravel</title>
    <style>
        body { font: 16px/1.5 system-ui, sans-serif; max-width: 36rem; margin: 3rem auto; padding: 0 1rem; color: #1f2937; }
        form, #order { display: grid; gap: .75rem; }
        label { display: grid; gap: .25rem; font-weight: 600; }
        input, button { font: inherit; padding: .5rem .75rem; }
        button { cursor: pointer; }
        #order { margin-top: 2rem; padding: 1rem; border: 1px solid #d1d5db; border-radius: .5rem; }
        .stage { font-size: 1.25rem; font-weight: 700; }
        .muted { color: #6b7280; font-size: .875rem; }
        [hidden] { display: none; }
    </style>
</head>
<body>
    <h1>Place an order</h1>
    <p class="muted">Orders of $100 or more wait for approval. Each order is a Durable Workflow run.</p>

    <form id="place">
        <label>Item <input name="item" value="lamp" required></label>
        <label>Quantity <input name="quantity" type="number" min="1" value="1" required></label>
        <label>Amount in dollars <input name="amount" type="number" min="0.01" step="0.01" value="250" required></label>
        <button>Place order</button>
    </form>

    <section id="order" hidden>
        <div>Order <code id="order-id"></code></div>
        <div class="stage" id="stage"></div>
        <div class="muted" id="ids"></div>
        <div id="decision" hidden>
            <button data-approved="true">Approve</button>
            <button data-approved="false">Reject</button>
            <button data-cancel>Cancel order</button>
        </div>
    </section>

    <script>
        const json = (method, path, body) => fetch(path, {
            method,
            headers: { 'Accept': 'application/json', 'Content-Type': 'application/json' },
            body: body && JSON.stringify(body),
        }).then((response) => response.json());

        let orderId, timer;

        async function refresh() {
            const order = await json('GET', `/orders/${orderId}`);
            document.getElementById('stage').textContent = order.stage.replace('_', ' ');
            document.getElementById('ids').textContent =
                `reservation ${order.reservation_id ?? '–'} · payment ${order.payment_id ?? '–'}`;
            document.getElementById('decision').hidden = order.stage !== 'awaiting_approval';
            if (['completed', 'rejected', 'expired', 'payment_failed', 'cancelled'].includes(order.stage)) clearInterval(timer);
        }

        document.getElementById('place').addEventListener('submit', async (event) => {
            event.preventDefault();
            const form = new FormData(event.target);
            const order = await json('POST', '/orders', {
                item: form.get('item'),
                quantity: Number(form.get('quantity')),
                amount_cents: Math.round(Number(form.get('amount')) * 100),
            });
            orderId = order.order_id;
            document.getElementById('order-id').textContent = orderId;
            document.getElementById('order').hidden = false;
            clearInterval(timer);
            timer = setInterval(refresh, 1000);
            refresh();
        });

        document.getElementById('decision').addEventListener('click', async (event) => {
            const { approved, cancel } = event.target.dataset;
            if (approved === undefined && cancel === undefined) return;
            const answer = cancel === undefined
                ? await json('POST', `/orders/${orderId}/approval`, { approved: approved === 'true' })
                : await json('POST', `/orders/${orderId}/cancellation`);
            if (!answer.order_id) alert(answer.message);
            refresh();
        });
    </script>
</body>
</html>
