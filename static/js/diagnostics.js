/* Noor — AI status + "Test the LLM" (Settings page).
   Uses textContent only: values from the server/LLM are never parsed as HTML.
   /api/debug and /api/llm-test return 404 unless ENABLE_DIAGNOSTICS=1. */
(function () {
  "use strict";
  var info = document.getElementById("buildInfo");
  var btn = document.getElementById("llmTestBtn");
  var out = document.getElementById("llmTestResult");
  if (!info) return;

  function lines(el, arr) {
    el.textContent = "";
    arr.forEach(function (t, i) {
      if (i) el.appendChild(document.createElement("br"));
      el.appendChild(document.createTextNode(String(t)));
    });
  }

  fetch("/api/debug").then(function (r) {
    if (r.status === 404) throw new Error("off");
    return r.json();
  }).then(function (d) {
    lines(info, [
      "মোড: " + (d.demo_mode ? "⚠️ DEMO (কোনো key লোড হয়নি · no key loaded)" : "✓ LIVE"),
      "provider: " + d.provider + " · model: " + d.model,
      "base_url: " + (d.base_url || "(SDK default)"),
      "key_loaded: " + (d.key_loaded ? "হ্যাঁ · yes" : "না · no"),
      d.hint || ""
    ]);
    if (btn) btn.disabled = !!d.demo_mode;
  }).catch(function (e) {
    info.textContent = (e && e.message === "off")
      ? "ডায়াগনস্টিক বন্ধ · Diagnostics are turned off on this server (ENABLE_DIAGNOSTICS=0)."
      : "স্ট্যাটাস আনা যায়নি · failed to load";
    if (btn) { btn.disabled = true; if (e && e.message === "off") btn.hidden = true; }
  });

  if (btn && out) {
    btn.addEventListener("click", function () {
      out.textContent = "টেস্ট হচ্ছে… · testing…";
      btn.disabled = true;
      fetch("/api/llm-test").then(function (r) { return r.json(); }).then(function (d) {
        btn.disabled = false;
        if (d.ok) {
          lines(out, ["✓ সফল · success", "model: " + d.model,
                      "reply: \"" + d.reply + "\"", "সময় · time: " + d.ms + " ms"]);
        } else {
          out.textContent = "✗ " + (d.error || d.reply || "unknown error");
        }
      }).catch(function (e) {
        btn.disabled = false;
        out.textContent = "নেটওয়ার্ক ত্রুটি · network error: " + e;
      });
    });
  }
})();
