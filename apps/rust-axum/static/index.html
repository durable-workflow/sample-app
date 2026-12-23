<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Orders</title>
  <style>
    :root { color-scheme: light dark; }
    body { font: 16px/1.5 system-ui, sans-serif; max-width: 46rem; margin: 2rem auto; padding: 0 1rem; }
    form { display: flex; flex-wrap: wrap; gap: 1rem; align-items: end; margin: 1.5rem 0; }
    label { display: grid; gap: .25rem; }
    input, button { font: inherit; padding: .35rem .6rem; }
    input { width: 8rem; }
    article { border-top: 1px solid #8886; padding: .75rem 0; }
    article p { margin: .25rem 0; }
    code { font-size: .9em; }
    #down { border-left: 4px solid #d97706; padding-left: .75rem; }
  </style>
</head>
<body>
  <h1>Orders</h1>
  <p>Each order is a workflow. It reserves the item and charges the payment. An order of $100 or more waits in
    between until you approve it.</p>
  <p><strong>Try this:</strong> place the order below. While it waits, stop the app with Ctrl+C and start it again.
    The order is still there. Approve it, and it goes on.</p>

  <form>
    <label>Item <input name="item" value="lamp" required></label>
    <label>Quantity <input name="quantity" type="number" min="1" value="1" required></label>
    <label>Amount in $ <input name="amount" type="number" min="0.01" step="0.01" value="250.00" required></label>
    <button>Place order</button>
  </form>

  <p id="down" hidden>The app doesn't answer. Start it again, and the orders go on. The Server keeps them.</p>
  <div id="orders"></div>
  <p>See every step in <a id="waterline" href="http://localhost:8080/waterline/">Waterline</a>, with the token
    <code>dev-token</code>.</p>

  <script>
    const FINAL = ['completed', 'rejected', 'expired', 'payment_failed', 'cancelled'];
    // The orders of this tab, so that they are still here after a reload.
    const orders = JSON.parse(sessionStorage.getItem('orders') || '[]');
    const element = (id) => document.getElementById(id);

    // A Codespace forwards each port to an address of its own, such as name-8004.app.github.dev.
    if (location.hostname.endsWith('.app.github.dev')) {
      element('waterline').href = `https://${location.hostname.replace(/-\d+(?=\.app\.)/, '-8080')}/waterline/`;
    }

    async function send(method, path, body) {
      let response, data;
      try {
        response = await fetch(path, {
          method,
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: body && JSON.stringify(body),
        });
        data = await response.json();
      } catch {
        element('down').hidden = false;
        throw new Error('The app does not answer.');
      }
      element('down').hidden = true;
      if (!response.ok) throw new Error(data.message || data.error || response.statusText);
      return data;
    }

    function button(label, order, action, body) {
      const result = document.createElement('button');
      result.textContent = label;
      result.onclick = () => send('POST', `/orders/${order.order_id}/${action}`, body).catch((e) => alert(e.message));
      return result;
    }

    function line(...parts) {
      const result = document.createElement('p');
      result.append(...parts);
      return result;
    }

    function code(text) {
      const result = document.createElement('code');
      result.textContent = text;
      return result;
    }

    function show() {
      sessionStorage.setItem('orders', JSON.stringify(orders));
      element('orders').replaceChildren(...orders.map((order) => {
        const result = document.createElement('article');
        const stage = document.createElement('strong');
        stage.textContent = order.stage;
        result.append(line(stage, ' · order ', code(order.order_id)));
        if (order.reservation_id) result.append(line('Reservation ', code(order.reservation_id)));
        if (order.payment_id) result.append(line('Payment ', code(order.payment_id)));
        if (order.stage === 'awaiting_approval') {
          result.append(line(
            button('Approve', order, 'approval', { approved: true }), ' ',
            button('Reject', order, 'approval', { approved: false }), ' ',
            button('Cancel the order', order, 'cancellation'),
          ));
        }
        return result;
      }));
    }

    async function refresh() {
      let changed = false;
      for (const order of orders.filter(({ stage }) => !FINAL.includes(stage))) {
        try {
          const now = await send('GET', `/orders/${order.order_id}`);
          changed ||= now.stage !== order.stage;
          Object.assign(order, now);
        } catch {
          // The app is stopped, or its worker hasn't taken the order yet. Ask again in a second.
        }
      }
      if (changed) show();
      setTimeout(refresh, 1000);
    }

    document.querySelector('form').onsubmit = async (event) => {
      event.preventDefault();
      const form = new FormData(event.target);
      try {
        const { order_id } = await send('POST', '/orders', {
          item: form.get('item'),
          quantity: Number(form.get('quantity')),
          amount_cents: Math.round(Number(form.get('amount')) * 100),
        });
        orders.unshift({ order_id, stage: 'reserving' });
        show();
      } catch (error) {
        alert(error.message);
      }
    };

    show();
    refresh();
  </script>
</body>
</html>
