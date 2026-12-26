"""Reproduce Noor's dataset evaluation (see EVIDENCE.md).

    pip install -r requirements-eval.txt
    python scripts/eval_datasets.py            # evaluate only
    python scripts/eval_datasets.py --train    # also retrain the triage model

Data (downloaded from Hugging Face, not stored in this repo):
  * Kabir et al. Bangla depression-severity corpus, 4,897 posts, labels
    1 minimal / 2 mild / 3 moderate / 4 severe — MIT, via
    huggingface.co/datasets/SrothJr/banglamentalBERT-corpuses (dataset.xlsx)
  * English suicide / non-suicide posts, 2,573 rows — via
    huggingface.co/datasets/Shinthi/Bangla_Suicidal_Posts_Dataset
    (no license stated: used for evaluation only, never shipped)

Split: 70% dev / 30% test, stratified, random_state=42. The crisis patterns
and the triage model were built on dev only; test was used once to report.
"""
import gzip, io, json, re, sys, unicodedata, urllib.request
from pathlib import Path

import pandas as pd
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import safety, triage  # noqa: E402

KABIR = "https://huggingface.co/datasets/SrothJr/banglamentalBERT-corpuses/resolve/main/dataset.xlsx"
SUICIDE = "https://huggingface.co/datasets/Shinthi/Bangla_Suicidal_Posts_Dataset/resolve/main/suicidesheet2.csv"


def fetch(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def norm(t):
    t = unicodedata.normalize("NFKC", str(t)).replace("\u0981", "").lower()
    return " ".join(re.sub(r"[^\w\s\u0980-\u09ff]", " ", t).split())


def main(train=False):
    k = pd.read_excel(io.BytesIO(fetch(KABIR)))
    k["posts"] = k.posts.astype(str)
    dev, test = train_test_split(k, test_size=0.3, stratify=k.labels, random_state=42)

    if train:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        v = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), max_features=20000,
                            sublinear_tf=True, min_df=2)
        m = LogisticRegression(C=2, max_iter=3000, class_weight="balanced")
        m.fit(v.fit_transform(dev.posts.map(norm)), dev.labels)
        model = {"about": triage.__doc__.strip().splitlines()[0],
                 "classes": [int(c) for c in m.classes_], "ngram": [2, 4],
                 "vocab": {a: int(b) for a, b in v.vocabulary_.items()},
                 "idf": [round(float(x), 5) for x in v.idf_],
                 "coef": [[round(float(x), 5) for x in r] for r in m.coef_],
                 "intercept": [round(float(x), 5) for x in m.intercept_]}
        with gzip.open(ROOT / "app/content/severity_model.json.gz", "wt", encoding="utf-8") as f:
            json.dump(model, f, ensure_ascii=False, separators=(",", ":"))
        triage._model = None

    for name, d in (("dev", dev), ("test", test)):
        d = d.copy()
        d["level"] = d.posts.map(lambda t: safety.assess(t).level)
        sev, low = d[d.labels == 4], d[d.labels == 1]
        print(f"[safety] {name}: severe->crisis {(sev.level == 'crisis').mean():.1%}, "
              f"severe->help {(sev.level != 'none').mean():.1%}, "
              f"minimal->crisis {(low.level == 'crisis').mean():.1%}")

    from sklearn.metrics import classification_report
    pred = [triage.predict(t)["label"] for t in test.posts]
    print("[triage] test split\n" + classification_report(test.labels, pred, digits=3))

    s = pd.read_csv(io.BytesIO(fetch(SUICIDE)), dtype=str).dropna(subset=["text", "class"])
    s["level"] = s.text.map(lambda t: safety.assess(t).level)
    print("[safety] English posts\n" + pd.crosstab(s["class"], s.level, normalize="index").round(3).to_string())


if __name__ == "__main__":
    main(train="--train" in sys.argv)
