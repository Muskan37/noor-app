"""Evaluate the semantic (LaBSE) safety layer on the held-out eval set.

    pip install -r requirements-semantic.txt
    python scripts/eval_semantic_safety.py                  # real LaBSE
    python scripts/eval_semantic_safety.py --encoder stub   # plumbing dry-run

Prints, for a grid of thresholds:
  - crisis recall  : eval crisis sentences that reach level "crisis"
  - help recall    : eval crisis+watch sentences that get helplines (watch or crisis)
  - false alarms   : everyday "safe" sentences that wrongly get crisis / any help
for the keyword layer alone, LaBSE alone, and both combined (what Noor uses).
Then suggests thresholds. Messages are never logged anywhere.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import safety                                  # noqa: E402
from app.semantic_safety import (SemanticSafety, load_examples,  # noqa: E402
                                 sentence_transformers_encoder, DEFAULT_MODEL)

RANK = {"none": 0, "watch": 1, "crisis": 2}


def combined(kw_level, sem_level):
    return kw_level if RANK[kw_level] >= RANK[sem_level] else sem_level


def metrics(levels, ev):
    crisis = [levels[t] for t in ev["crisis"]]
    helpset = [levels[t] for t in ev["crisis"] + ev["watch"]]
    safe = [levels[t] for t in ev["safe"]]
    return {
        "crisis_recall": sum(l == "crisis" for l in crisis) / len(crisis),
        "help_recall": sum(l != "none" for l in helpset) / len(helpset),
        "fp_crisis": sum(l == "crisis" for l in safe) / len(safe),
        "fp_any": sum(l != "none" for l in safe) / len(safe),
    }


def fmt(m):
    return ("crisis recall %5.1f%% | help recall %5.1f%% | false crisis %5.1f%% | false help %5.1f%%"
            % (100 * m["crisis_recall"], 100 * m["help_recall"], 100 * m["fp_crisis"], 100 * m["fp_any"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--encoder", default="labse", choices=["labse", "stub"])
    ap.add_argument("--model", default=os.environ.get("SEMANTIC_MODEL", DEFAULT_MODEL))
    args = ap.parse_args()

    ex = load_examples()
    ev = ex["eval"]
    every = ev["crisis"] + ev["watch"] + ev["safe"]

    t0 = time.time()
    if args.encoder == "stub":
        from app._stub_encoder import stub_encoder
        enc = stub_encoder()
        print("!! STUB encoder — numbers below test plumbing only, not real accuracy.\n")
    else:
        enc = sentence_transformers_encoder(args.model)
    print("encoder loaded in %.1fs" % (time.time() - t0))

    kw = {t: safety.assess(t).level for t in every}
    print("\nKeyword layer alone:            ", fmt(metrics(kw, ev)))

    base = SemanticSafety()
    base.load(enc, ex)
    t0 = time.time()
    for t in every:
        base.assess(t)
    per_msg_ms = 1000 * (time.time() - t0) / len(every)

    rows = []
    print("\nSettings grid (semantic alone -> combined with keywords):")
    for k in (1, 2, 3, 4, 5):
        for margin in (0.0, 0.03, 0.06):
            base.k, base.margin = k, margin
            sem = {t: base.assess(t).level for t in every}
            both = {t: combined(kw[t], sem[t]) for t in every}
            ms, mb = metrics(sem, ev), metrics(both, ev)
            rows.append((k, margin, mb, both))
            print(" k=%d margin=%.2f | both: %s" % (k, margin, fmt(mb)))

    # Stricter check on the training anchors: leave one out, classify it.
    import numpy as np
    base.k, base.margin = 4, 0.0
    kinds = [k for k in ("crisis", "watch", "safe") if k in base._anchors]
    Z = np.vstack([base._anchors[k][1] for k in kinds])
    y = sum([[k] * len(base._anchors[k][0]) for k in kinds], [])
    hit = tot = fp = ns = 0
    for j in range(len(Z)):
        keep = [i for i in range(len(Z)) if i != j]
        sims = Z[keep] @ Z[j]
        sc = {}
        for kind in kinds:
            v = np.sort([sims[n] for n, i in enumerate(keep) if y[i] == kind])[-4:]
            sc[kind] = float(np.mean(v))
        pred = max(sc, key=sc.get)
        if y[j] == "crisis":
            tot += 1; hit += pred == "crisis"
        if y[j] == "safe":
            ns += 1; fp += pred != "safe"
    print("\nLeave-one-out on anchors (k=4): crisis recall %d/%d, safe false alarms %d/%d"
          % (hit, tot, fp, ns))
    print("Average time per message: %.1f ms" % per_msg_ms)

    # Suggest: max crisis recall, then help recall, with false crisis <= 10%.
    ok = [r for r in rows if r[2]["fp_crisis"] <= 0.10]
    if not ok:
        print("\nNo setting kept false crisis alarms <= 10%; add more 'safe' anchors.")
        return
    k, margin, mb, both = max(ok, key=lambda r: (r[2]["crisis_recall"], r[2]["help_recall"],
                                                  -r[2]["fp_any"], r[0] == 4))
    print("\nSuggested: SEMANTIC_K=%d  SEMANTIC_MARGIN=%.2f" % (k, margin))
    print("Combined at suggestion:", fmt(mb))
    print("\nCrisis sentences NOT reaching crisis:")
    for t in ev["crisis"]:
        if both[t] != "crisis":
            print("   [%s] %s" % (both[t], t))
    print("Everyday sentences with a false alarm:")
    for t in ev["safe"]:
        if both[t] != "none":
            print("   [%s] %s" % (both[t], t))


if __name__ == "__main__":
    main()
