/* Noor — settings page handlers (delete-my-data, etc.). */
(function () {
  "use strict";
  if (!window.NoorStore) return;
  var store = window.NoorStore;
  var status = document.getElementById("delStatus");

  function flash(msg) {
    if (!status) return;
    status.textContent = msg;
    setTimeout(function () { if (status) status.textContent = ""; }, 3000);
  }

  function bind(id, fn, msg) {
    var btn = document.getElementById(id);
    if (!btn) return;
    btn.addEventListener("click", function () {
      if (!confirm(msg)) return;
      fn();
      flash("মুছে ফেলা হয়েছে · Deleted.");
    });
  }

  bind("delChat", function () {
    store.clearChats();
    if (window.NoorVault) window.NoorVault.deleteAllChats();
    renderLock();
  }, "সব কথা মুছবেন? · Delete all conversations?");

  bind("delMood", function () {
    store.clearMood();
  }, "সব মুড রেকর্ড মুছবেন? · Delete all mood records?");

  bind("delAll", function () {
    store.clearAll();
    if (window.NoorVault) window.NoorVault.reset();
    renderLock();
    // Re-apply defaults so the UI doesn't look stale.
    store.applyTheme();
    store.applyLang();
    // Reset all persisted selects to default.
    document.querySelectorAll("[data-persist]").forEach(function (el) {
      el.value = el.querySelector("option") ? el.querySelector("option").value : "";
    });
  }, "সব মুছবেন — কথা, মুড, পছন্দ? · Delete EVERYTHING — chats, mood, preferences?");

  // ---------- Chat lock ----------
  var V = window.NoorVault, Lock = window.NoorLock;
  function L(bn, en) { return store.currentLang && store.currentLang() === "bn" ? bn : en; }
  function renderLock() {
    var st = document.getElementById("lockStatus");
    if (!st || !V) return;
    var on = V.exists();
    var supported = V.isSupported();
    st.textContent = !supported ? L("এই ব্রাউজারে এনক্রিপশন চলে না।", "This browser can't encrypt chats.")
      : on ? L("✓ চালু — ", "✓ On — ") + (V.kind() === "pin" ? "PIN" : L("প্যাটার্ন", "pattern")) +
             L(" · সেভ করা কথা: ", " · saved chats: ") + V.count()
           : L("বন্ধ — এখন কোনো কথা সেভ হয় না।", "Off — chats are not being saved.");
    st.className = "lock-status " + (on ? "on" : "off");
    var setup = document.getElementById("lockSetup"), change = document.getElementById("lockChange"),
        reset = document.getElementById("lockReset");
    if (setup) setup.hidden = on || !supported;
    if (change) change.hidden = !on;
    if (reset) reset.hidden = !on;
  }
  var b;
  if ((b = document.getElementById("lockSetup"))) b.addEventListener("click", function () { Lock.setup(renderLock); });
  if ((b = document.getElementById("lockChange"))) b.addEventListener("click", function () { Lock.change(renderLock); });
  if ((b = document.getElementById("lockReset"))) b.addEventListener("click", function () {
    if (!confirm(L("লক আর সব সেভ করা কথা চিরতরে মুছে যাবে। এগোবেন?", "This permanently deletes the lock and all saved chats. Continue?"))) return;
    V.reset(); renderLock(); flash(L("মুছে ফেলা হয়েছে", "Deleted"));
  });
  if (Lock) Lock.onReset = renderLock;
  renderLock();
})();
