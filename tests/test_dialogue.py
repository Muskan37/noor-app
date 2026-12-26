"""Offline conversation: no repeats, fits short replies, stays on topic."""
from app import create_app, dialogue, intents


def _app():
    app = create_app({"TESTING": True}) if create_app.__code__.co_argcount else create_app()
    app.config["TESTING"] = True
    return app


def _talk(msgs):
    hist, replies = [], []
    with _app().app_context():
        for m in msgs:
            topic = intents.detect(m)
            r = dialogue.offline_reply(m, hist, topic, intents.detect_script(m))
            replies.append(r)
            hist += [{"role": "user", "content": m}, {"role": "assistant", "content": r}]
    return replies


def test_long_chat_never_repeats():
    msgs = ["ami kichui parina, ami useless", "shobai amar theke bhalo kore",
            "ha onek din dhore emon lagche", "jani na", "hmm",
            "nijeke niye kharap lage", "keu bujhe na", "ami jotheshto na",
            "kichu bhalo lage na", "ok", "abar same jinish", "thanks, bye"]
    replies = _talk(msgs)
    assert len(set(replies)) == len(replies)


def test_short_replies_keep_chat_language():
    replies = _talk(["ami khub tension e achi, kal viva", "hmm"])
    assert "bujhlam" in replies[1].lower() or "achi" in replies[1].lower()


def test_dont_know_and_closing():
    r = _talk(["রাতে একদম ঘুম আসে না", "জানি না", "আচ্ছা ধন্যবাদ"])
    assert "তাড়াহুড়ো" in r[1] or "জানি না" in r[1]
    assert "🕊️" in r[2]


def test_answer_stays_on_topic():
    r = _talk(["রাতে একদম ঘুম আসে না", "প্রায় দুই ঘণ্টা ফোন চালাই"])
    assert "ঘুম" in r[1] or "রাতে" in r[1]
