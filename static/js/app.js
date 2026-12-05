// Small helpers: JSON POSTs with the CSRF token, toast messages, quantity updates.
(function () {
  var csrf = document.querySelector('meta[name="csrf-token"]').content;
  var toastEl = document.getElementById('toast');
  var timer;

  function toast(message, isError) {
    toastEl.textContent = message;
    toastEl.className = 'show' + (isError ? ' error' : '');
    clearTimeout(timer);
    timer = setTimeout(function () { toastEl.className = ''; }, 3200);
  }

  async function post(url, body) {
    var res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify(body || {})
    });
    if (res.status === 401) { window.location.href = '/login'; return null; }
    try { return await res.json(); } catch (e) { return { success: false, message: 'Something went wrong. Try again.' }; }
  }

  // <button data-post="/api/cart/add" data-item="kasu-round-coin" data-reload data-done="Saved">
  document.addEventListener('click', async function (e) {
    var btn = e.target.closest('[data-post]');
    if (!btn) return;
    btn.disabled = true;
    var data = await post(btn.dataset.post, { item_id: btn.dataset.item });
    if (!data) return;
    toast(data.message, !data.success);
    if (data.success && btn.hasAttribute('data-reload')) { setTimeout(function () { location.reload(); }, 450); return; }
    if (data.success && btn.dataset.done) { btn.textContent = btn.dataset.done; return; }
    btn.disabled = false;
  });

  document.addEventListener('change', async function (e) {
    var input = e.target.closest('[data-qty-item]');
    if (!input) return;
    var data = await post('/api/cart/update', { item_id: input.dataset.qtyItem, quantity: input.value });
    if (data && data.success) { location.reload(); } else if (data) { toast(data.message, true); }
  });
})();
