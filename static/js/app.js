/* Noor — shared client utilities.
   - Loads/saves preferences to localStorage (truly anonymous, server has nothing).
   - Applies theme + language.
   - Menu bar: "More" dropdown, slide-in drawer, bottom tab bar.
   - Gentle UI motion: scroll reveal, button ripple, breathing-orb label.
*/
(function () {
  "use strict";
  document.documentElement.classList.add("js");

  var NS = "noor.";   // namespace prefix to avoid colliding with other apps
  var KEYS = {
    language: NS + "language",
    mode: NS + "mode",
    faith: NS + "faith",
    theme: NS + "theme",
    chats: NS + "chats",
    mood: NS + "mood",
  };
  var DEFAULTS = { language: "auto", mode: "holistic", faith: "none", theme: "dark" };
  var reducedMotion = window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function get(key, fallback) {
    try {
      var v = localStorage.getItem(key);
      return v === null ? fallback : v;
    } catch (e) { return fallback; }
  }
  function set(key, val) {
    try { localStorage.setItem(key, val); } catch (e) {}
  }
  function del(key) {
    try { localStorage.removeItem(key); } catch (e) {}
  }

  function isDark() {
    var theme = get(KEYS.theme, DEFAULTS.theme);   // dark by default
    if (theme === "system") {
      return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    }
    return theme === "dark";
  }
  function applyTheme() {
    document.documentElement.setAttribute("data-theme", isDark() ? "dark" : "light");
  }

  function currentLang() {
    var lang = get(KEYS.language, "auto");
    if (lang === "auto") {
      var bl = (navigator.language || "en").toLowerCase();
      return bl.indexOf("bn") === 0 ? "bn" : "en";
    }
    return lang === "bn" ? "bn" : "en";
  }
  function applyLang() {
    var l = currentLang();
    document.documentElement.setAttribute("data-lang", l);
    document.documentElement.setAttribute("lang", l);
    document.querySelectorAll(".lang-opt").forEach(function (o) {
      o.classList.toggle("on", o.getAttribute("data-l") === l);
    });
  }

  // Apply as early as possible to avoid a flash of the wrong theme/language.
  applyTheme();
  applyLang();

  function syncPersistControls() {
    document.querySelectorAll("[data-persist]").forEach(function (el) {
      var name = el.getAttribute("data-persist");
      var key = KEYS[name];
      if (!key) return;
      var saved = get(key, DEFAULTS[name] || null);
      if (saved !== null) {
        var exists = Array.prototype.some.call(el.options, function (o) { return o.value === saved; });
        if (exists) el.value = saved;
      }
      el.addEventListener("change", function () {
        set(key, el.value);
        // Keep every other control for the same setting in sync.
        document.querySelectorAll('[data-persist="' + name + '"]').forEach(function (o) {
          if (o !== el) o.value = el.value;
        });
        if (name === "theme") applyTheme();
        if (name === "language") applyLang();
      });
    });
  }

  // ---------------- Menu bar ----------------
  function wireMore() {
    var btn = document.getElementById("moreBtn");
    var menu = document.getElementById("moreMenu");
    if (!btn || !menu) return;
    function close() { menu.hidden = true; btn.setAttribute("aria-expanded", "false"); }
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      var open = menu.hidden;
      menu.hidden = !open;
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", function (e) {
      if (!menu.hidden && !menu.contains(e.target)) close();
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });
  }

  function wireDrawer() {
    var drawer = document.getElementById("navDrawer");
    var backdrop = document.getElementById("drawerBackdrop");
    var toggle = document.getElementById("navToggle");
    var closeBtn = document.getElementById("drawerClose");
    var tabMore = document.getElementById("tabMore");
    if (!drawer || !backdrop) return;
    var lastFocus = null;

    function open() {
      lastFocus = document.activeElement;
      drawer.hidden = false; backdrop.hidden = false;
      drawer.classList.remove("closing");
      if (toggle) toggle.setAttribute("aria-expanded", "true");
      document.body.style.overflow = "hidden";
      var first = drawer.querySelector("a, button");
      if (first) first.focus();
    }
    function close() {
      if (drawer.hidden) return;
      if (toggle) toggle.setAttribute("aria-expanded", "false");
      document.body.style.overflow = "";
      backdrop.hidden = true;
      if (reducedMotion) { drawer.hidden = true; }
      else {
        drawer.classList.add("closing");
        setTimeout(function () { drawer.hidden = true; drawer.classList.remove("closing"); }, 240);
      }
      if (lastFocus && lastFocus.focus) lastFocus.focus();
    }
    [toggle, tabMore].forEach(function (b) { if (b) b.addEventListener("click", open); });
    if (closeBtn) closeBtn.addEventListener("click", close);
    backdrop.addEventListener("click", close);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });
    drawer.addEventListener("click", function (e) { if (e.target.closest("a")) close(); });
  }

  function wireHeaderButtons() {
    var t = document.getElementById("themeToggle");
    if (t) t.addEventListener("click", function () {
      set(KEYS.theme, isDark() ? "light" : "dark");
      applyTheme();
      document.querySelectorAll('[data-persist="theme"]').forEach(function (el) { el.value = get(KEYS.theme, DEFAULTS.theme); });
    });
    var l = document.getElementById("langSwitch");
    if (l) l.addEventListener("click", function () {
      set(KEYS.language, currentLang() === "bn" ? "en" : "bn");
      applyLang();
      document.querySelectorAll('[data-persist="language"]').forEach(function (el) { el.value = get(KEYS.language, "auto"); });
    });
  }

  function wireScrollShadow() {
    var bar = document.getElementById("topbar");
    if (!bar) return;
    function onScroll() { bar.classList.toggle("scrolled", window.scrollY > 8); }
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  // ---------------- Gentle motion ----------------
  function wireReveal() {
    var els = document.querySelectorAll(".reveal");
    if (!els.length) return;
    if (reducedMotion || !("IntersectionObserver" in window)) {
      els.forEach(function (el) { el.classList.add("in"); });
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
      });
    }, { threshold: 0.12 });
    els.forEach(function (el) { io.observe(el); });
  }

  function wireRipple() {
    if (reducedMotion) return;
    document.addEventListener("click", function (e) {
      var btn = e.target.closest(".btn");
      if (!btn || btn.disabled) return;
      var r = btn.getBoundingClientRect();
      var d = Math.max(r.width, r.height);
      var s = document.createElement("span");
      s.className = "ripple";
      s.style.width = s.style.height = d + "px";
      s.style.left = (e.clientX - r.left - d / 2) + "px";
      s.style.top = (e.clientY - r.top - d / 2) + "px";
      btn.appendChild(s);
      setTimeout(function () { s.remove(); }, 650);
    });
  }

  // Home-page orb: label follows the 10-second CSS breath (4s in, 1s hold, 5s out).
  function wireOrb() {
    var label = document.getElementById("orbLabel");
    if (!label || reducedMotion) return;
    var steps = [
      { bn: "শ্বাস নিন…", en: "Breathe in…", ms: 4000 },
      { bn: "একটু ধরে রাখুন", en: "Hold gently", ms: 1000 },
      { bn: "ধীরে ছাড়ুন…", en: "Breathe out slowly…", ms: 5000 },
    ];
    var i = 0;
    function show() {
      var st = steps[i];
      label.textContent = "";
      var span = document.createElement("span");
      span.className = "step";
      span.textContent = currentLang() === "bn" ? st.bn : st.en;
      label.appendChild(span);
      i = (i + 1) % steps.length;
      setTimeout(show, st.ms);
    }
    setTimeout(show, 1200);
  }

  // Replaces the old inline onclick on the exercise "live ▶" chips
  // (inline handlers are blocked by the Content-Security-Policy).
  function wireDataHref() {
    document.querySelectorAll("[data-href]").forEach(function (el) {
      el.addEventListener("click", function (e) {
        e.stopPropagation(); e.preventDefault();
        var href = el.getAttribute("data-href");
        if (href && href.charAt(0) === "/" && href.charAt(1) !== "/") window.location.href = href;
      });
    });
  }

  // Public API used by chat.js / mood.js / settings.js.
  window.NoorStore = {
    KEYS: KEYS,
    get: get, set: set, del: del,
    applyTheme: applyTheme, applyLang: applyLang, currentLang: currentLang,
    clearChats: function () { del(KEYS.chats); },
    clearMood: function () { del(KEYS.mood); },
    clearAll: function () {
      Object.keys(KEYS).forEach(function (k) { del(KEYS[k]); });
    },
  };

  document.addEventListener("DOMContentLoaded", function () {
    applyTheme();
    applyLang();
    syncPersistControls();
    wireMore();
    wireDrawer();
    wireHeaderButtons();
    wireScrollShadow();
    wireReveal();
    wireRipple();
    wireOrb();
    wireDataHref();
    if (window.matchMedia) {
      try {
        window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function () {
          if (get(KEYS.theme, DEFAULTS.theme) === "system") applyTheme();
        });
      } catch (e) {}
    }
  });
})();
