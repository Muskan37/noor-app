"""Topic (intent) + script detection and topic-aware replies."""
import os
import re
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import intents, llm_service, create_app
from app.intents import load_intents, LexicalIntentMatcher, detect_script

BN = re.compile(r"[ঀ-৿]")
SCRIPTS = ["bn", "banglish", "en"]


def test_dataset_integrity():
    d = load_intents()
    seen = {}
    for name, v in d["intents"].items():
        for key in ("examples", "test", "final_test"):
            for t in v.get(key, []):
                assert t not in seen, f"'{t}' in both {seen[t]} and {name}/{key}"
                seen[t] = f"{name}/{key}"
        for s in SCRIPTS:
            assert len(v["replies"][s]) >= 2, (name, s)
            for r in v["replies"][s]:
                assert bool(BN.search(r)) == (s == "bn"), (name, s, r[:40])


def test_frozen_final_test_accuracy():
    """Regression guard: honest held-out accuracy must stay >= 80%."""
    d = load_intents()
    m = LexicalIntentMatcher(d)
    pairs = [(k, t) for k, v in d["intents"].items() for t in v["final_test"]]
    acc = sum(m.predict(t)[0] == k for k, t in pairs) / len(pairs)
    assert acc >= 0.80, acc


def test_script_detection_held_out():
    d = load_intents()
    pairs = [(SCRIPTS[i % 3], t) for v in d["intents"].values()
             for i, t in enumerate(v["test"] + v["final_test"])]
    acc = sum(detect_script(t) == s for s, t in pairs) / len(pairs)
    assert acc >= 0.95, acc


def test_english_not_mistaken_for_banglish():
    # The old substring check turned these into "Bangla".
    for t in ["My family is so kind but I feel alone", "I take the bus to the market",
              "Are you there?", "Here we go again", "She said we need to talk tomorrow"]:
        assert detect_script(t) == "en", t
        assert not llm_service._looks_bangla(t), t


def test_explicit_ui_language_wins():
    assert llm_service.reply_script("ami khub tension e achi", "en") == "en"
    assert llm_service.reply_script("I can't sleep", "bn") == "bn"
    assert llm_service.reply_script("ami khub tension e achi", "auto") == "banglish"


def _client():
    from tests.test_api import TestConfig
    return create_app(TestConfig).test_client()


def _ask(c, msg, ip, language="auto"):
    return c.post("/api/chat", json={"message": msg, "language": language},
                  environ_base={"REMOTE_ADDR": ip}).get_json()


def test_replies_match_topic_and_script():
    c = _client()
    cases = [
        ("raate ghum ase na, ki korbo", "sleep", "banglish"),
        ("কাল পরীক্ষা, কিছুই পড়া হয়নি", "study_stress", "bn"),
        ("My girlfriend broke up with me last night", "relationship", "en"),
        ("amar nanu mara gesen", "grief", "banglish"),
        ("আমার খুব একা লাগে", "loneliness", "bn"),
        ("I'm so angry I want to scream", "anger", "en"),
    ]
    for i, (msg, topic, script) in enumerate(cases):
        d = _ask(c, msg, f"10.0.0.{i}")
        assert d["topic"] == topic, (msg, d["topic"])
        assert d["script"] == script, (msg, d["script"])
        has_bn = bool(BN.search(d["reply"]))
        assert has_bn == (script == "bn"), (msg, d["reply"][:60])
        assert d["reply"] in intents.load_intents()["intents"][topic]["replies"][script]


def test_banglish_crisis_gets_bangla_crisis_message():
    d = _ask(_client(), "ami ar bachte chai na", "10.0.1.1")
    assert d["safety"]["level"] == "crisis" and d["show_help"]
    assert BN.search(d["reply"])


def test_prompt_tells_model_to_mirror_and_be_specific():
    app = create_app(__import__("tests.test_api", fromlist=["TestConfig"]).TestConfig)
    with app.app_context():
        msgs = llm_service._build_messages([], "ami khub tension e achi exam niye", "auto",
                                           None, None, None,
                                           topic=intents.detect("ami khub tension e achi exam niye"))
    sys_prompt = msgs[0]["content"]
    assert "Banglish" in sys_prompt and "Roman letters" in sys_prompt
    assert "specific detail" in sys_prompt
    assert "topic detector guesses" in sys_prompt


def test_bangla_vowel_signs_survive_normalisation():
    # Bug: [^\w\s] stripped া ি ে …, turning "মামা" into "ম ম".
    from app.intents import _norm
    from app.safety import _normalize
    assert _norm("মামা মারা গেছেন!") == "মামা মারা গেছেন"
    assert _normalize("আমি মরে যেতে চাই।") == "আমি মরে যেতে চাই"


def test_short_bangla_cue_is_whole_word_only():
    from app.intents import CueScorer
    c = CueScorer(load_intents())
    assert "family" not in c.hits("মামা গত সপ্তাহে মারা গেছেন")   # "মা" inside "মামা"
    assert c.hits("মামা গত সপ্তাহে মারা গেছেন") == {"grief": 1}
    assert "family" in c.hits("মা আমাকে বোঝে না")


def test_feeling_beats_situation_on_tie():
    assert intents.detect("My family is so kind but I feel alone").intent == "loneliness"


def test_crisis_turn_has_no_topic_advice():
    d = _ask(_client(), "ami ar bachte chai na, basay keu bojhe na", "10.0.2.1")
    assert d["safety"]["level"] == "crisis"
    fam = load_intents()["intents"]["family"]["replies"]
    assert not any(r in d["reply"] for s in fam.values() for r in s)
    assert llm_service.CRISIS_FOLLOWUP["bn"] in d["reply"]
