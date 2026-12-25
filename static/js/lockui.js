/* Noor — lock screen UI: PIN pad, pattern lock, set-up / unlock / change.
   Depends on vault.js (window.NoorVault) and app.js (window.NoorStore).
   All text is inserted with textContent — nothing is parsed as HTML.

   API:
     NoorLock.setup(onDone)            choose a PIN or pattern (twice)
     NoorLock.unlock(onUnlocked)       ask for the PIN/pattern -> session
     NoorLock.change()                 unlock, then choose a new secret
     NoorLock.modal(title)             a bare modal (used by the chats panel)
*/
(function () {
  "use strict";
  var V = window.NoorVault;

  function lang() { return (window.NoorStore && window.NoorStore.currentLang) ? window.NoorStore.currentLang() : "en"; }
  function t(bn, en) { return lang() === "bn" ? bn : en; }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  // ---------------- Modal shell ----------------
  function modal(title, subtitle) {
    var lastFocus = document.activeElement;
    var back = el("div", "lock-backdrop");
    var box = el("div", "lock-modal");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    var head = el("div", "lock-head");
    var icon = el("div", "lock-icon", "🔒");
    var h = el("h2", "lock-title", title);
    var x = el("button", "icon-btn lock-close", "✕");
    x.type = "button"; x.setAttribute("aria-label", t("বন্ধ", "Close"));
    head.appendChild(icon); head.appendChild(h); head.appendChild(x);
    box.appendChild(head);
    var sub = el("p", "lock-sub muted", subtitle || "");
    box.appendChild(sub);
    var body = el("div", "lock-body");
    box.appendChild(body);
    var msg = el("p", "lock-msg"); msg.setAttribute("aria-live", "polite");
    box.appendChild(msg);
    back.appendChild(box);
    document.body.appendChild(back);
    document.body.style.overflow = "hidden";

    var api = {
      box: box, body: body,
      setTitle: function (s) { h.textContent = s; },
      setSub: function (s) { sub.textContent = s; },
      error: function (s) { msg.className = "lock-msg err"; msg.textContent = s; box.classList.remove("shake"); void box.offsetWidth; box.classList.add("shake"); },
      info: function (s) { msg.className = "lock-msg"; msg.textContent = s || ""; },
      busy: function (on, s) { box.classList.toggle("busy", !!on); if (on) api.info(s || t("একটু অপেক্ষা করুন…", "One moment…")); },
      clear: function () { body.textContent = ""; },
      close: function () {
        document.removeEventListener("keydown", onKey);
        back.classList.add("closing");
        setTimeout(function () { back.remove(); }, 200);
        document.body.style.overflow = "";
        if (api.onClose) api.onClose();
        if (lastFocus && lastFocus.focus) lastFocus.focus();
      },
      onClose: null,
    };
    function onKey(e) { if (e.key === "Escape") api.close(); }
    document.addEventListener("keydown", onKey);
    x.addEventListener("click", api.close);
    back.addEventListener("click", function (e) { if (e.target === back) api.close(); });
    return api;
  }

  // ---------------- PIN pad ----------------
  function pinPad(onComplete) {
    var wrap = el("div", "pin-wrap");
    var dots = el("div", "pin-dots");
    var value = "";
    for (var i = 0; i < 6; i++) dots.appendChild(el("span", "pin-dot"));
    var pad = el("div", "pin-pad");
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "✓"].forEach(function (k) {
      var b = el("button", "pin-key" + (k === "⌫" || k === "✓" ? " pin-fn" : ""), k);
      b.type = "button";
      if (k === "⌫") b.setAttribute("aria-label", t("মুছুন", "Delete"));
      if (k === "✓") b.setAttribute("aria-label", t("ঠিক আছে", "Done"));
      b.addEventListener("click", function () { press(k); });
      pad.appendChild(b);
    });
    function render() {
      Array.prototype.forEach.call(dots.children, function (d, i) { d.classList.toggle("on", i < value.length); });
    }
    function press(k) {
      if (wrap.classList.contains("disabled")) return;
      if (k === "⌫") value = value.slice(0, -1);
      else if (k === "✓") { if (value.length === 6) done(); return; }
      else if (/\d/.test(k) && value.length < 6) value += k;
      render();
      if (value.length === 6) setTimeout(done, 120);
    }
    function done() { var v = value; value = ""; render(); onComplete(v); }
    function onKey(e) {
      if (!document.body.contains(wrap)) { document.removeEventListener("keydown", onKey); return; }
      if (/^\d$/.test(e.key)) press(e.key);
      else if (e.key === "Backspace") press("⌫");
      else if (e.key === "Enter") press("✓");
    }
    document.addEventListener("keydown", onKey);
    wrap.appendChild(dots); wrap.appendChild(pad);
    wrap.setDisabled = function (on) { wrap.classList.toggle("disabled", !!on); };
    return wrap;
  }

  // ---------------- Pattern lock (3x3) ----------------
  function patternPad(onComplete) {
    var NS = "http://www.w3.org/2000/svg";
    var wrap = el("div", "pattern-wrap");
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 300 300");
    svg.setAttribute("class", "pattern-svg");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", t("প্যাটার্ন আঁকুন", "Draw your pattern"));
    var lines = document.createElementNS(NS, "polyline");
    lines.setAttribute("class", "pattern-line");
    var live = document.createElementNS(NS, "line");
    live.setAttribute("class", "pattern-line live");
    svg.appendChild(lines); svg.appendChild(live);
    var pts = [], nodes = [];
    for (var r = 0; r < 3; r++) for (var c = 0; c < 3; c++) {
      var p = { x: 50 + c * 100, y: 50 + r * 100, n: r * 3 + c + 1 };
      pts.push(p);
      var g = document.createElementNS(NS, "circle");
      g.setAttribute("cx", p.x); g.setAttribute("cy", p.y); g.setAttribute("r", 30);
      g.setAttribute("class", "pattern-halo");
      var d = document.createElementNS(NS, "circle");
      d.setAttribute("cx", p.x); d.setAttribute("cy", p.y); d.setAttribute("r", 10);
      d.setAttribute("class", "pattern-dot");
      svg.appendChild(g); svg.appendChild(d);
      nodes.push({ halo: g, dot: d });
    }
    var seq = [], drawing = false, disabled = false;

    function toSvg(e) {
      var rect = svg.getBoundingClientRect();
      return { x: (e.clientX - rect.left) * 300 / rect.width, y: (e.clientY - rect.top) * 300 / rect.height };
    }
    function hit(pt) {
      for (var i = 0; i < pts.length; i++) {
        var dx = pts[i].x - pt.x, dy = pts[i].y - pt.y;
        if (dx * dx + dy * dy < 34 * 34) return pts[i];
      }
      return null;
    }
    function add(p) {
      if (seq.indexOf(p.n) !== -1) return;
      // Auto-include a skipped middle dot (e.g. 1 -> 3 passes 2), like phones do.
      if (seq.length) {
        var last = pts[seq[seq.length - 1] - 1];
        var mx = (last.x + p.x) / 2, my = (last.y + p.y) / 2;
        var mid = hit({ x: mx, y: my });
        if (mid && mid !== p && mid !== last && seq.indexOf(mid.n) === -1 &&
            (last.x === p.x || last.y === p.y || Math.abs(last.x - p.x) === Math.abs(last.y - p.y))) {
          seq.push(mid.n); nodes[mid.n - 1].dot.classList.add("on"); nodes[mid.n - 1].halo.classList.add("on");
        }
      }
      seq.push(p.n);
      nodes[p.n - 1].dot.classList.add("on"); nodes[p.n - 1].halo.classList.add("on");
      lines.setAttribute("points", seq.map(function (n) { return pts[n - 1].x + "," + pts[n - 1].y; }).join(" "));
      if (navigator.vibrate) { try { navigator.vibrate(8); } catch (e) {} }
    }
    function reset() {
      seq = []; lines.setAttribute("points", ""); live.setAttribute("x1", 0); live.setAttribute("x2", 0);
      live.setAttribute("y1", 0); live.setAttribute("y2", 0);
      nodes.forEach(function (n) { n.dot.classList.remove("on", "bad"); n.halo.classList.remove("on", "bad"); });
      svg.classList.remove("bad");
    }
    svg.addEventListener("pointerdown", function (e) {
      if (disabled) return;
      reset(); drawing = true; svg.setPointerCapture(e.pointerId);
      var p = hit(toSvg(e)); if (p) add(p);
      e.preventDefault();
    });
    svg.addEventListener("pointermove", function (e) {
      if (!drawing) return;
      var pt = toSvg(e), p = hit(pt);
      if (p) add(p);
      if (seq.length) {
        var last = pts[seq[seq.length - 1] - 1];
        live.setAttribute("x1", last.x); live.setAttribute("y1", last.y);
        live.setAttribute("x2", pt.x); live.setAttribute("y2", pt.y);
      }
    });
    function end() {
      if (!drawing) return;
      drawing = false;
      live.setAttribute("x2", live.getAttribute("x1")); live.setAttribute("y2", live.getAttribute("y1"));
      var result = seq.slice();
      if (result.length) onComplete(result.join("-"));
    }
    svg.addEventListener("pointerup", end);
    svg.addEventListener("pointercancel", end);
    wrap.appendChild(svg);
    wrap.reset = reset;
    wrap.markBad = function () {
      svg.classList.add("bad");
      nodes.forEach(function (n) { if (n.dot.classList.contains("on")) { n.dot.classList.add("bad"); n.halo.classList.add("bad"); } });
      setTimeout(reset, 700);
    };
    wrap.setDisabled = function (on) { disabled = !!on; wrap.classList.toggle("disabled", disabled); };
    return wrap;
  }

  // ---------------- Flows ----------------
  function chooseSecret(m, heading, onChosen) {
    // Step 1: choose type, Step 2: enter, Step 3: confirm.
    var kind = "pin", first = null;
    function render() {
      m.clear(); m.info("");
      var tabs = el("div", "lock-tabs");
      [["pin", t("৬ সংখ্যার PIN", "6-digit PIN")], ["pattern", t("প্যাটার্ন", "Pattern")]].forEach(function (o) {
        var b = el("button", "lock-tab" + (kind === o[0] ? " on" : ""), o[1]);
        b.type = "button";
        b.addEventListener("click", function () { kind = o[0]; first = null; render(); });
        tabs.appendChild(b);
      });
      if (first === null) m.body.appendChild(tabs);
      m.setSub(first === null
        ? (kind === "pin" ? t("একটা ৬ সংখ্যার PIN দিন।", "Choose a 6-digit PIN.")
                          : t("কমপক্ষে ৪টা বিন্দু জুড়ে প্যাটার্ন আঁকুন (৬+ হলে ভালো)।", "Draw a pattern through at least 4 dots (6+ is safer)."))
        : t("নিশ্চিত করতে আবার দিন।", "Enter it again to confirm."));
      var pad = (kind === "pin" ? pinPad : patternPad)(function (v) {
        if (kind === "pattern" && v.split("-").length < 4) {
          m.error(t("কমপক্ষে ৪টা বিন্দু জুড়ুন।", "Connect at least 4 dots."));
          pad.markBad && pad.markBad(); return;
        }
        if (first === null) { first = v; render(); return; }
        if (v !== first) {
          first = null; render();
          m.error(t("মেলেনি — আবার শুরু করুন।", "They didn't match — let's start again."));
          return;
        }
        onChosen(kind, v);
      });
      m.body.appendChild(pad);
    }
    m.setTitle(heading);
    render();
  }

  var Lock = {
    modal: modal,

    setup: function (onDone) {
      if (!V || !V.isSupported()) { alert(t("এই ব্রাউজারে এনক্রিপশন চলে না।", "This browser can't encrypt chats.")); return; }
      var m = modal(t("আপনার কথা লক করুন", "Lock your chats"));
      var note = el("p", "lock-note small",
        t("আপনার কথা শুধু এই ডিভাইসে, এনক্রিপ্ট করে রাখা হবে। আমরা পড়তে পারি না। PIN ভুলে গেলে কথাগুলো আর ফেরত পাওয়া যাবে না।",
          "Your chats are encrypted and kept only on this device. We can't read them. If you forget the PIN, they can't be recovered."));
      m.box.insertBefore(note, m.body);
      chooseSecret(m, t("আপনার কথা লক করুন", "Lock your chats"), async function (kind, secret) {
        m.busy(true, t("এনক্রিপশন চালু হচ্ছে…", "Setting up encryption…"));
        try {
          await V.setup(kind, secret);
          m.busy(false);
          m.clear(); note.remove();
          m.setSub("");
          m.body.appendChild(el("div", "lock-success", "✓"));
          m.info(t("লক চালু হয়েছে। আগের কথা খুলতে এই PIN/প্যাটার্ন লাগবে।", "Lock is on. You'll need this to open previous chats."));
          setTimeout(function () { m.close(); if (onDone) onDone(); }, 1300);
        } catch (e) {
          m.busy(false); m.error(t("কিছু একটা ঠিক হয়নি, আবার চেষ্টা করুন।", "Something went wrong, please try again."));
        }
      });
    },

    unlock: function (onUnlocked, title) {
      var m = modal(title || t("আগের কথা খুলুন", "Open previous chats"));
      var kind = V.kind();
      m.setSub(kind === "pin" ? t("আপনার ৬ সংখ্যার PIN দিন।", "Enter your 6-digit PIN.")
                              : t("আপনার প্যাটার্ন আঁকুন।", "Draw your pattern."));
      var pad;
      var timer = null;
      function showLockout() {
        var ms = V.lockoutRemainingMs();
        if (ms <= 0) { pad.setDisabled(false); m.info(""); clearInterval(timer); timer = null; return; }
        pad.setDisabled(true);
        m.info(t("অনেকবার ভুল হয়েছে। অপেক্ষা করুন: ", "Too many tries. Please wait: ") + Math.ceil(ms / 1000) + "s");
      }
      pad = (kind === "pin" ? pinPad : patternPad)(async function (secret) {
        m.busy(true, t("খোলা হচ্ছে…", "Unlocking…")); pad.setDisabled(true);
        try {
          var session = await V.unlock(secret);
          m.busy(false);
          onUnlocked(session, m);
        } catch (e) {
          m.busy(false); pad.setDisabled(false);
          if (pad.markBad) pad.markBad();
          if (e.message === "locked-out" || V.lockoutRemainingMs() > 0) {
            showLockout(); if (!timer) timer = setInterval(showLockout, 1000);
          } else {
            m.error(kind === "pin" ? t("PIN মেলেনি।", "That PIN didn't match.") : t("প্যাটার্ন মেলেনি।", "That pattern didn't match."));
          }
        }
      });
      m.body.appendChild(pad);
      var forgot = el("button", "lock-forgot", t("PIN/প্যাটার্ন ভুলে গেছেন?", "Forgot your PIN/pattern?"));
      forgot.type = "button";
      forgot.addEventListener("click", function () {
        if (!confirm(t("লক মুছে দিলে সব সেভ করা কথা চিরতরে মুছে যাবে — কেউই আর পড়তে পারবে না। এগোবেন?",
                       "Resetting the lock permanently deletes all saved chats — nobody can read them again. Continue?"))) return;
        V.reset(); m.close();
        if (Lock.onReset) Lock.onReset();
      });
      m.box.appendChild(forgot);
      var prevClose = m.onClose;
      m.onClose = function () { if (timer) clearInterval(timer); if (prevClose) prevClose(); };
      if (V.lockoutRemainingMs() > 0) { showLockout(); timer = setInterval(showLockout, 1000); }
      return m;
    },

    change: function (onDone) {
      Lock.unlock(function (session, m) {
        chooseSecret(m, t("নতুন PIN/প্যাটার্ন", "New PIN or pattern"), async function (kind, secret) {
          m.busy(true, t("সেভ হচ্ছে…", "Saving…"));
          try {
            await V.changeSecret(session, kind, secret);
            m.busy(false); m.clear(); m.setSub("");
            m.body.appendChild(el("div", "lock-success", "✓"));
            m.info(t("বদলানো হয়েছে।", "Changed."));
            setTimeout(function () { m.close(); if (onDone) onDone(); }, 1100);
          } catch (e) { m.busy(false); m.error(t("বদলানো যায়নি।", "Couldn't change it.")); }
        });
      }, t("বর্তমান PIN/প্যাটার্ন দিন", "Enter your current PIN or pattern"));
    },
    onReset: null,
  };

  window.NoorLock = Lock;
})();
