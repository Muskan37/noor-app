"""Semantic (LaBSE) safety layer — plumbing tests with a stand-in encoder.
Real-model accuracy is measured by scripts/eval_semantic_safety.py."""
import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
np = pytest.importorskip("numpy")

from app import semantic_safety, safety
from app.semantic_safety import SemanticSafety, load_examples
from app._stub_encoder import stub_encoder


def make(examples=None, **kw):
    s = SemanticSafety(**kw)
    s.load(stub_encoder(), examples)
    return s


def test_examples_file_is_clean():
    ex = load_examples()
    anchors = set(sum(ex["anchors"].values(), []))
    evals = set(sum(ex["eval"].values(), []))
    assert not anchors & evals, "eval sentences must never be anchors"
    assert all(t.strip() for t in anchors | evals)
    assert len(ex["anchors"]["crisis"]) >= 30 and len(ex["eval"]["safe"]) >= 20


def test_not_ready_returns_none():
    s = SemanticSafety()
    assert s.assess("আমি আর বাঁচতে চাই না").level == "none"


def test_close_paraphrase_is_crisis():
    s = make(k=1)
    assert s.assess("আমি আর বাঁচতে চাইনা").level == "crisis"


def test_close_to_safe_is_none():
    s = make(k=1)
    assert s.assess("আমি প্রতিদিন সকালে হাঁটতে যাই না").level == "none"


def test_safe_idiom_beats_crisis_match():
    ex = {"anchors": {"crisis": ["more jete chai", "ami bachte chai na"],
                      "safe": ["khide te more jacchi", "ajke onek bristi"]}}
    s = make(ex, k=1)
    assert s.assess("khide te more jacchi ekhon").level == "none"


def test_margin_suppresses_weak_wins():
    ex = {"anchors": {"crisis": ["aaa bbb"], "safe": ["aaa ccc"]}}
    assert make(ex, k=1).assess("aaa bbb").level == "crisis"
    # Centred scores lie in [-1, 1], so a margin above 2 can never be met.
    assert make(ex, k=1, margin=2.5).assess("aaa bbb").level == "none"


def test_needs_crisis_and_safe_anchors():
    s = SemanticSafety()
    s.load(stub_encoder(), {"anchors": {"crisis": ["x y z"]}})
    assert not s.ready


def test_encoder_crash_never_raises():
    s = make()
    def boom(texts):
        raise RuntimeError("model died")
    s._encode = boom
    assert s.assess("anything").level == "none"


def test_load_failure_marks_not_ready():
    s = SemanticSafety()
    s.load(lambda texts: (_ for _ in ()).throw(RuntimeError("no model")))
    assert not s.ready
    assert s.assess("আমি মরে যেতে চাই").level == "none"


def test_escalate_never_lowers():
    crisis = safety.assess("I want to die")
    assert safety.escalate(crisis, "watch", "x").level == "crisis"
    none = safety.assess("hello")
    up = safety.escalate(none, "crisis", "(semantic 0.9)")
    assert up.level == "crisis" and up.show_help and "(semantic 0.9)" in up.matched


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("SEMANTIC_SAFETY", raising=False)
    semantic_safety.set_instance(None)
    assert semantic_safety.init_from_env() is None


def test_api_escalates_keyword_miss(monkeypatch):
    """A message with no crisis keyword gets helplines when LaBSE flags it."""
    from tests.test_api import TestConfig
    from app import create_app
    text = "আমার পরিবার আমাকে ছাড়াই শান্তিতে থাকবে"
    assert safety.assess(text).level == "none"          # keywords miss it
    ex = {"anchors": {"crisis": ["আমার পরিবার আমাকে ছাড়া শান্তিতে থাকবে"],
                      "safe": ["আজ বিকেলে বন্ধুদের সাথে চা খেতে গিয়েছিলাম"]}}
    semantic_safety.set_instance(make(ex, k=1))
    try:
        c = create_app(TestConfig).test_client()
        d = c.post("/api/chat", json={"message": text},
                   environ_base={"REMOTE_ADDR": "9.9.9.9"}).get_json()
        assert d["show_help"] is True and d["safety"]["level"] == "crisis"
    finally:
        semantic_safety.set_instance(None)
