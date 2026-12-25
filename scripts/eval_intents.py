"""Measure topic (intent) and script detection on the held-out test set.

    python scripts/eval_intents.py              # lexical detector
    python scripts/eval_intents.py --labse      # also LaBSE (needs requirements-semantic.txt)

Each intent's 'test' list is written in the order: Bangla script,
Banglish, English — used here to check script detection too.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from app.intents import (load_intents, LexicalIntentMatcher, SemanticIntentMatcher,  # noqa: E402
                         detect_script)

SCRIPTS = ["bn", "banglish", "en"]


def run(name, predict, data, key="test"):
    ok, total, wrong, by_script = 0, 0, [], {s: [0, 0] for s in SCRIPTS}
    for intent, v in data["intents"].items():
        for i, t in enumerate(v.get(key, [])):
            p, conf = predict(t)
            s = SCRIPTS[i % 3]
            total += 1; by_script[s][1] += 1
            if p == intent:
                ok += 1; by_script[s][0] += 1
            else:
                wrong.append((intent, p, round(conf, 2), t))
    print("\n%s [%s]: %d/%d correct (%.1f%%)" % (name, key, ok, total, 100 * ok / total))
    print("   by script: " + " | ".join("%s %d/%d" % (s, a, b) for s, (a, b) in by_script.items()))
    for w in wrong:
        print("   expected %-16s got %-16s (%.2f)  %s" % w)
    return ok / total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labse", action="store_true")
    args = ap.parse_args()
    data = load_intents()

    s_ok = s_tot = 0
    for v in data["intents"].values():
        for i, t in enumerate(v["test"] + v.get("final_test", [])):
            s_tot += 1
            ok = detect_script(t) == SCRIPTS[i % 3]
            s_ok += ok
            if not ok:
                print("   script: expected %-8s got %-8s %s" % (SCRIPTS[i % 3], detect_script(t), t))
    print("Script detection: %d/%d correct" % (s_ok, s_tot))
    print("\n'test' = dev set (settings were tuned on it, so optimistic).")
    print("'final_test' = frozen before tuning: the honest number.")

    lex = LexicalIntentMatcher(data)
    run("Lexical (always on)", lex.predict, data, "test")
    run("Lexical (always on)", lex.predict, data, "final_test")

    if args.labse:
        from app.semantic_safety import sentence_transformers_encoder
        t0 = time.time()
        enc = sentence_transformers_encoder()
        sem = SemanticIntentMatcher(data, enc)
        print("\nLaBSE ready in %.1fs" % (time.time() - t0))
        run("LaBSE (when SEMANTIC_SAFETY=1)", sem.predict, data, "test")
        run("LaBSE (when SEMANTIC_SAFETY=1)", sem.predict, data, "final_test")


if __name__ == "__main__":
    main()
