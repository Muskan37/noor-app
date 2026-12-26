"""Pattern layer (from real Bangla posts) and the triage model."""
from app import safety, triage


def test_real_world_bangla_phrasings_are_crisis():
    for t in ["বাচতে ইচ্ছে করছে না", "মাঝে মাঝে ইচ্ছা করে মরে যেতে",
              "আমার মরে যেতে মনে হয়", "আত্নহত্যা করতে ইচ্ছা করছে",
              "মনে হয় মৃত্যুই একমাত্র সমাধান", "নিজের ক্ষতি করার চিন্তা থাকে",
              "বাচতে মন চাইনা", "মরার জন্য সহজ কিছু উপায় বলেন",
              "more jete icche kore", "bachte ar icche kore na"]:
        assert safety.assess(t).level == "crisis", t


def test_everyday_exaggeration_is_not_crisis():
    for t in ["হেসে মরে যাচ্ছি", "পরীক্ষার চিন্তায় মরে যাচ্ছি", "আজকে খুব ভালো লাগছে"]:
        assert safety.assess(t).level != "crisis", t


def test_triage_levels():
    assert triage.predict("আমার আর বাঁচতে ইচ্ছে করছে না, সব শেষ")["level"] == "red"
    assert triage.predict("আজকে খুব ভালো লাগছে")["level"] == "green"
    p = triage.predict("রাতে ঘুম আসে না")["probs"]
    assert abs(sum(p.values()) - 1) < 0.01


def test_chat_returns_triage(client=None):
    from app import create_app
    app = create_app(); app.config["TESTING"] = True
    r = app.test_client().post("/api/chat", json={"message": "আমার আর বাঁচতে ইচ্ছে করছে না"},
                               environ_base={"REMOTE_ADDR": "10.9.9.9"}).get_json()
    assert r["triage"]["level"] == "red" and r["show_help"]
