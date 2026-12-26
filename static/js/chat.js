/* Noor — chat logic.
   - The open conversation lives in memory only.
   - If the user has set a chat lock, every turn is saved ENCRYPTED on this
     device (vault.js). Nothing is ever written in plain text. Previous
     chats open only with the user's PIN or pattern (lockui.js).
   - Sends only the trimmed recent history with each request.
   - Renders bot reply, optional passage label, and the crisis banner
     whenever the safety layer asks for it.
*/
(function () {
  "use strict";
  if (!window.NoorStore) return;
  var store = window.NoorStore;
  var V = window.NoorVault;
  var conv = null;            // encryption handle for the open conversation
  var nudgeDismissed = false; // "lock your chats?" card closed this visit

  var form = document.getElementById("chatForm");
  var input = document.getElementById("msgInput");
  var log = document.getElementById("chatLog");
  var typing = document.getElementById("typing");
  var banner = document.getElementById("crisisBanner");
  var phones = document.getElementById("crisisPhones");
  var sendBtn = document.getElementById("sendBtn");
  var actionBtn = document.getElementById("actionPlanBtn");
  var clearBtn = document.getElementById("clearChatBtn");
  var suggestions = document.getElementById("suggestions");

  if (!form || !input || !log) return;

  // Faith chips <-> the Faith select in settings (same saved value).
  (function faithBar() {
    var bar = document.getElementById("faithBar");
    var sel = document.getElementById("cFaith");
    if (!bar) return;
    function paint(v) {
      bar.querySelectorAll(".faith-chip").forEach(function (b) {
        var on = b.getAttribute("data-faith") === v;
        b.classList.toggle("is-on", on);
        b.setAttribute("aria-checked", on ? "true" : "false");
      });
    }
    paint(store.get(store.KEYS.faith, "none"));
    bar.addEventListener("click", function (e) {
      var b = e.target.closest(".faith-chip");
      if (!b) return;
      var v = b.getAttribute("data-faith");
      store.set(store.KEYS.faith, v);
      if (sel) sel.value = v;
      paint(v);
    });
    if (sel) sel.addEventListener("change", function () { paint(sel.value); });
  })();

  // In-memory mirror of the history (sent to the server each turn).
  // Each item: { role: "user"|"assistant", content: "..." }
  var history = [];

  // The very first bot greeting (in the HTML) is NOT counted as history
  // for the API; we keep it only for display.

  // Save the open conversation, encrypted. Never stores plain text.
  async function saveHistory() {
    if (!V || !V.isSupported() || !V.exists() || !history.length) return;
    try {
      if (!conv) conv = await V.startConversation();
      await V.save(conv, history.slice(-60));
      updatePrevButton();
    } catch (e) { /* storage full or crypto error: chat still works */ }
  }

  function scrollBottom() {
    log.scrollTop = log.scrollHeight;
  }

  function addUserMsg(text) {
    var row = document.createElement("div");
    row.className = "msg msg-user";
    row.innerHTML =
      '<div class="msg-bubble"></div>';
    row.querySelector(".msg-bubble").textContent = text;
    log.appendChild(row);
    scrollBottom();
  }

  var REDUCED = window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  // Reveal text word by word, like Noor is writing it. Long replies type
  // faster so the whole reveal stays around 1.5–3.5 seconds.
  async function typeInto(node, text) {
    if (REDUCED) { node.textContent = text; return; }
    var parts = text.split(/(\s+)/);          // keep the spaces/newlines
    var words = parts.filter(function (p) { return p.trim(); }).length || 1;
    var step = Math.max(18, Math.min(70, 2600 / words));
    var shown = "";
    for (var i = 0; i < parts.length; i++) {
      shown += parts[i];
      if (!parts[i].trim()) continue;
      node.textContent = shown;
      if (i % 4 === 0) scrollBottom();
      var last = parts[i].slice(-1);
      await wait(/[.!?।,—]/.test(last) ? step * 3 : step);   // pause at punctuation
    }
    node.textContent = text;
    scrollBottom();
  }

  async function addBotMsg(replyText, passage, animate) {
    var row = document.createElement("div");
    row.className = "msg msg-bot";
    var avatar = document.createElement("div");
    avatar.className = "msg-avatar";
    avatar.textContent = "🕊️";
    var bubble = document.createElement("div");
    bubble.className = "msg-bubble";
    // replyText may contain \n\n — preserve via CSS white-space: pre-wrap.
    var textNode = document.createElement("span");
    textNode.className = "msg-text";
    bubble.appendChild(textNode);
    row.appendChild(avatar);
    row.appendChild(bubble);
    log.appendChild(row);
    if (animate) {
      bubble.classList.add("is-writing");
      await typeInto(textNode, replyText);
      bubble.classList.remove("is-writing");
    } else {
      textNode.textContent = replyText;
    }

    // Skip the source line when the reply already ends with the citation.
    if (passage && !(passage.citation && replyText.indexOf(passage.citation) !== -1)) {
      var label = document.createElement("span");
      label.className = "passage-label";
      var lang = (document.documentElement.getAttribute("data-lang") || "en");
      label.textContent = lang === "bn"
        ? ("একটি প্রতিফলন — " + (passage.tradition || ""))
        : ("A reflection from " + (passage.tradition || ""));
      var cite = document.createElement("span");
      cite.className = "passage-cite";
      cite.textContent = passage.source + " — " + passage.citation;
      bubble.appendChild(label);
      // The quote text is already in the reply (verified by the server).
      bubble.appendChild(cite);
    }
    scrollBottom();
  }

  function showCrisis(helplines) {
    if (!banner || !phones) return;
    phones.innerHTML = "";
    (helplines || []).forEach(function (h) {
      var a = document.createElement("a");
      var phonesList = h.phones || [];
      a.href = "tel:" + (phonesList[0] || "");
      a.textContent = h.name + ": " + phonesList.join(" · ");
      phones.appendChild(a);
    });
    banner.hidden = false;
    banner.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  var THINK_STEPS = [
    ["পড়ছি…", "Reading what you wrote…"],
    ["বোঝার চেষ্টা করছি…", "Understanding how you feel…"],
    ["উত্তর গুছিয়ে নিচ্ছি…", "Putting my thoughts together…"],
  ];
  var thinkRow = null, thinkTimer = null;

  function setTyping(on) {
    if (typing) typing.hidden = true;          // old pill no longer used
    if (on && !thinkRow) {
      thinkRow = document.createElement("div");
      thinkRow.className = "msg msg-bot msg-thinking";
      thinkRow.setAttribute("role", "status");
      var avatar = document.createElement("div");
      avatar.className = "msg-avatar";
      avatar.textContent = "🕊️";
      var bubble = document.createElement("div");
      bubble.className = "msg-bubble think-bubble";
      var dots = document.createElement("span");
      dots.className = "think-dots";
      for (var d = 0; d < 3; d++) dots.appendChild(document.createElement("i"));
      var label = document.createElement("span");
      label.className = "think-label";
      var bn = document.createElement("span"); bn.className = "bn";
      var en = document.createElement("span"); en.className = "en";
      label.appendChild(bn); label.appendChild(en);
      bubble.appendChild(dots); bubble.appendChild(label);
      thinkRow.appendChild(avatar); thinkRow.appendChild(bubble);
      log.appendChild(thinkRow);
      var i = 0;
      var show = function () {
        var st = THINK_STEPS[Math.min(i, THINK_STEPS.length - 1)];
        label.classList.remove("swap"); void label.offsetWidth; label.classList.add("swap");
        bn.textContent = st[0]; en.textContent = st[1];
        i++;
      };
      show();
      thinkTimer = setInterval(show, 900);
      scrollBottom();
    } else if (!on && thinkRow) {
      clearInterval(thinkTimer); thinkTimer = null;
      thinkRow.remove(); thinkRow = null;
    }
  }

  function setLoading(on) {
    sendBtn.disabled = on;
    input.disabled = on;
    if (on) setTyping(true); else setTyping(false);
  }

  function updateSuggestions() {
    if (suggestions) suggestions.hidden = history.length > 0;
  }

  function autoGrow() {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 180) + "px";
  }

  async function send(text) {
    addUserMsg(text);
    if (suggestions) suggestions.hidden = true;
    history.push({ role: "user", content: text });
    saveHistory();
    setLoading(true);

    var payload = {
      message: text,
      // History already contains the message we just pushed; the server
      // adds `message` itself, so send everything BEFORE it.
      history: history.slice(-25, -1).filter(function (h) {
        return h && h.content && (h.role === "user" || h.role === "assistant");
      }),
      language: store.get(store.KEYS.language, "auto"),
      mode: store.get(store.KEYS.mode, "holistic"),
      faith: store.get(store.KEYS.faith, "none"),
    };

    // Noor "thinks" for a moment even when the server answers instantly:
    // a little longer for longer messages, about 1.2–2.4 seconds.
    var minThink = REDUCED ? 0 : Math.min(2400, 1200 + text.length * 12);
    var started = Date.now();

    try {
      var resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      var data = await resp.json();

      if (data.show_help) {
        // Safety first: crisis help shows at once, with no thinking delay.
        showCrisis(data.helplines || []);
      } else {
        var left = minThink - (Date.now() - started);
        if (left > 0) await wait(left);
      }
      setTyping(false);

      var reply = data.reply || data.reply_en || data.reply_bn || "…";
      await addBotMsg(reply, data.used_passage || null, !data.show_help);
      setLoading(false);
      input.focus();
      // Only server-signed replies are kept as "assistant" history; the
      // server ignores unsigned ones. Error/notice replies have no sig.
      if (data.sig) {
        history.push({ role: "assistant", content: reply, sig: data.sig });
      }
      saveHistory();
      maybeNudge();
    } catch (err) {
      setLoading(false);
      addBotMsg(
        "আমার একটু সমস্যা হলো। একটু পরে আবার চেষ্টা করুন।\n" +
        "I had a small problem. Please try again in a moment."
      );
    }
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var text = (input.value || "").trim();
    if (!text) return;
    input.value = "";
    autoGrow();
    send(text);
  });

  input.addEventListener("input", autoGrow);

  // Quick-start chips: send a gentle starter in the current UI language.
  if (suggestions) {
    suggestions.addEventListener("click", function (e) {
      var b = e.target.closest(".suggestion");
      if (!b || sendBtn.disabled) return;
      var lang = store.currentLang ? store.currentLang() : "en";
      send(b.getAttribute(lang === "bn" ? "data-bn" : "data-en"));
    });
  }

  // Enter to send (Shift+Enter for newline)
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event("submit"));
    }
  });

  // Clear chat
  if (clearBtn) {
    clearBtn.addEventListener("click", function () {
      if (!confirm("সব কথা মুছে ফেলবেন? · Delete the whole conversation?")) return;
      if (conv && V) { V.deleteConversation(conv.id); }
      history = []; conv = null;
      updatePrevButton();
      // Keep the first greeting, drop everything else.
      var first = log.querySelector(".msg-bot");
      log.innerHTML = "";
      if (first) log.appendChild(first);
      if (banner) banner.hidden = true;
      updateSuggestions();
    });
  }

  // Action plan / summary
  if (actionBtn) {
    actionBtn.addEventListener("click", function () {
      if (history.length === 0) {
        addBotMsg("আগে একটু কথা বলুন, তারপর সারাংশ দিতে পারব। · Talk a little first, then I can summarize.");
        return;
      }
      var summaryReq =
        "আমাদের এই কথার একটি সংক্ষিপ্ত সারাংশ দিন এবং আগামী কয়েক দিনের জন্য " +
        "তিনটি ছোট, বাস্তবায়নযোগ্য পদক্ষেপ দিন। " +
        "Please give a brief summary of our conversation and three small, " +
        "doable next steps for the next few days.";
      send(summaryReq);
    });
  }

  // ---------------- Encrypted previous chats ----------------
  var prevBtn = document.getElementById("prevChatsBtn");
  var prevCount = document.getElementById("prevChatsCount");
  var newBtn = document.getElementById("newChatBtn");
  function L(bn, en) { return store.currentLang && store.currentLang() === "bn" ? bn : en; }

  function updatePrevButton() {
    if (!prevBtn || !V) return;
    var n = V.exists() ? V.count() : 0;
    if (prevCount) prevCount.textContent = n ? String(n) : "";
    prevBtn.classList.toggle("has", n > 0);
  }

  function resetScreen() {
    var first = log.querySelector(".msg-bot");
    log.textContent = "";
    if (first) log.appendChild(first);
    if (banner) banner.hidden = true;
  }

  function startNewChat() {
    history = []; conv = null;
    resetScreen();
    updateSuggestions();
    input.focus();
  }
  if (newBtn) newBtn.addEventListener("click", startNewChat);

  function fmtDate(iso) {
    try { return new Date(iso).toLocaleString(store.currentLang() === "bn" ? "bn-BD" : "en-GB",
            { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); }
    catch (e) { return iso; }
  }

  function openPrevious() {
    if (!V || !V.isSupported()) return;
    if (!V.exists()) {
      window.NoorLock.setup(function () { saveHistory(); updatePrevButton(); });
      return;
    }
    window.NoorLock.unlock(async function (session, m) {
      m.busy(true, L("কথাগুলো খোলা হচ্ছে…", "Decrypting your chats…"));
      var chats = await V.readAll(session);
      session = null;                       // drop the private key
      m.busy(false); m.clear(); m.info("");
      m.setTitle(L("আগের কথা", "Previous chats"));
      m.setSub(L("শুধু আপনি দেখতে পাচ্ছেন। বন্ধ করলে আবার লক হয়ে যাবে।",
                 "Only you can see these. They lock again when you close this."));
      var forgot = m.box.querySelector(".lock-forgot"); if (forgot) forgot.remove();
      m.onClose = function () { chats = null; };   // forget decrypted text
      if (!chats.length) {
        m.body.appendChild(Object.assign(document.createElement("p"),
          { className: "muted", textContent: L("এখনো কোনো সেভ করা কথা নেই।", "No saved chats yet.") }));
        return;
      }
      var list = document.createElement("ul"); list.className = "prev-list";
      chats.forEach(function (c) {
        var li = document.createElement("li"); li.className = "prev-item";
        var firstUser = (c.messages.find(function (x) { return x.role === "user"; }) || {}).content || "…";
        var meta = document.createElement("div"); meta.className = "prev-meta";
        meta.textContent = fmtDate(c.updated) + " · " + c.messages.length + L(" বার্তা", " messages");
        var title = document.createElement("div"); title.className = "prev-title";
        title.textContent = firstUser.length > 90 ? firstUser.slice(0, 90) + "…" : firstUser;
        var actions = document.createElement("div"); actions.className = "prev-actions";
        var open = document.createElement("button"); open.type = "button"; open.className = "btn btn-primary btn-sm";
        open.textContent = L("খুলুন", "Open");
        open.addEventListener("click", function () {
          history = c.messages.slice(); conv = c.conv;
          resetScreen();
          history.forEach(function (h) {
            if (h.role === "user") addUserMsg(h.content);
            else if (h.role === "assistant") addBotMsg(h.content, null);
          });
          updateSuggestions();
          m.close();
        });
        var del = document.createElement("button"); del.type = "button"; del.className = "btn btn-ghost btn-sm danger";
        del.textContent = L("মুছুন", "Delete");
        del.addEventListener("click", function () {
          if (!confirm(L("এই কথাটা চিরতরে মুছবেন?", "Delete this chat permanently?"))) return;
          V.deleteConversation(c.id);
          if (conv && conv.id === c.id) conv = null;
          li.remove(); updatePrevButton();
        });
        actions.appendChild(open); actions.appendChild(del);
        li.appendChild(title); li.appendChild(meta); li.appendChild(actions);
        list.appendChild(li);
      });
      m.body.appendChild(list);
    });
  }
  if (prevBtn) prevBtn.addEventListener("click", openPrevious);
  if (window.NoorLock) window.NoorLock.onReset = function () { conv = null; updatePrevButton(); };

  // Offer the lock once a conversation has started (never forced).
  function maybeNudge() {
    if (nudgeDismissed || !V || !V.isSupported() || V.exists() || history.length < 2) return;
    if (document.getElementById("lockNudge")) return;
    var card = document.createElement("div"); card.className = "lock-nudge"; card.id = "lockNudge";
    var txt = document.createElement("p");
    txt.textContent = L("এই কথা সেভ রাখতে চান? একটা PIN বা প্যাটার্ন দিন — এনক্রিপ্ট করে শুধু এই ডিভাইসে থাকবে, শুধু আপনিই খুলতে পারবেন।",
                        "Want to keep this chat? Set a PIN or pattern — it's encrypted, stays on this device, and only you can open it.");
    var yes = document.createElement("button"); yes.type = "button"; yes.className = "btn btn-primary btn-sm";
    yes.textContent = L("🔒 লক সেট করুন", "🔒 Set a lock");
    var no = document.createElement("button"); no.type = "button"; no.className = "btn btn-ghost btn-sm";
    no.textContent = L("এখন না", "Not now");
    yes.addEventListener("click", function () {
      window.NoorLock.setup(function () { card.remove(); saveHistory(); updatePrevButton(); });
    });
    no.addEventListener("click", function () { nudgeDismissed = true; card.remove(); });
    var row = document.createElement("div"); row.className = "lock-nudge-actions";
    row.appendChild(yes); row.appendChild(no);
    card.appendChild(txt); card.appendChild(row);
    log.appendChild(card); scrollBottom();
  }

  updatePrevButton();
  updateSuggestions();

  // Home-page check-in (?feel=1..5): pre-fill a starter sentence the user
  // can edit before sending. Only fixed phrases are used, never URL text.
  (function prefillFromCheckin() {
    var feel = new URLSearchParams(window.location.search).get("feel");
    var starters = {
      "1": { bn: "আজ মনটা খুব খারাপ লাগছে।", en: "I'm feeling really low today." },
      "2": { bn: "আমার খুব দুশ্চিন্তা হচ্ছে।", en: "I'm feeling worried." },
      "3": { bn: "আজ মোটামুটি আছি, একটু কথা বলতে চাই।", en: "I'm okay today, I'd like to talk a little." },
      "4": { bn: "আজ ভালো আছি।", en: "I'm feeling good today." },
      "5": { bn: "আজ খুব ভালো লাগছে!", en: "I'm feeling great today!" },
    };
    var st = starters[feel];
    if (!st) return;
    var lang = store.currentLang ? store.currentLang() : "en";
    input.value = lang === "bn" ? st.bn : st.en;
    autoGrow();
    input.focus();
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  })();
})();
