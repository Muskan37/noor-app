"""Offline conversation for Noor (used when the AI key is missing or the AI fails).

The old offline mode had two fixed replies per topic and rotated them, so a
long chat kept landing on the same line. This module keeps a real
conversation going without the AI:

* it never repeats a reply that is already in the conversation;
* it opens a topic with that topic's own reply (intents.json), then moves on
  to follow-up questions for that topic, then general ones (followups.json);
* when the user is answering Noor's question it reflects their own words back;
* "jani na" / "hmm" / "thanks, bye" get replies that fit them;
* every few turns it offers a tool (breathing, exercises, mood, summary);
* if a message has no clear topic it stays on the topic being discussed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from . import intents

_PATH = Path(__file__).parent / "content" / "followups.json"
_data: Optional[Dict] = None

# Topics that are about the conversation itself, not a problem to follow up.
_NON_TOPICS = {"other", "greeting", "thanks", "about_noor", "positive",
               "breathing_request"}

_DONT_KNOW = re.compile(
    r"(জানি\s*না|বুঝতে\s*পারছি\s*না|jani\s*na|janina|bujhtesi\s*na|bujhchi\s*na|"
    r"\bidk\b|don'?t\s+know|not\s+sure|no\s+idea)", re.I)
_CLOSING = re.compile(
    r"(ধন্যবাদ|বিদায়|পরে\s*কথা|ভালো\s*লাগলো|ভালো\s*লাগল|"
    r"\bbye\b|good\s*night|thank(s| you)|\bthanku\b|dhonnobad|"
    r"pore\s*kotha|bhalo\s*laglo|ttyl|see\s+you)", re.I)
_MINIMAL = {"hmm", "hm", "hmmm", "ok", "okay", "k", "acha", "accha", "achha",
            "thik", "ji", "hu", "huh", "um", "uh", "হুম", "আচ্ছা", "ঠিক", "হ্যাঁ",
            "ha", "haa", "yes", "no", "na", "না", "...", "?", ".",
            "ache", "ase", "achhe", "আছে", "thikache", "fine", "sure"}


def _load() -> Dict:
    global _data
    if _data is None:
        with open(_PATH, encoding="utf-8") as f:
            _data = json.load(f)
    return _data


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def _pool(block: Dict, script: str) -> List[str]:
    return list(block.get(script) or block.get("en") or [])


def _kind(text: str) -> str:
    t = _norm(text)
    words = re.findall(r"[\w\u0980-\u09ff']+", t)
    if _CLOSING.search(t) and len(words) <= 8:
        return "closing"
    if _DONT_KNOW.search(t) and len(words) <= 8:
        return "dont_know"
    if not words or (len(words) <= 2 and all(w in _MINIMAL for w in words)):
        return "minimal"
    return "normal"


def _echo(text: str) -> Optional[str]:
    """A short piece of the user's own words to reflect back, or None."""
    t = re.sub(r"\s+", " ", (text or "").strip()).strip(" .!?।,")
    words = t.split(" ")
    if not (3 <= len(words) <= 12) or len(t) > 90 or "\n" in text:
        return None
    if re.search(r"[\"“”<>{}]", t):
        return None
    return t


def _topic_of(text: str):
    r = intents.detect(text)
    return r.intent if r.intent not in _NON_TOPICS else None


def offline_reply(user_text: str, history: List[Dict], topic, script: str) -> str:
    """One reply that fits this message and the conversation so far."""
    data = _load()
    used = {_norm(h.get("content", "")) for h in history
            if h.get("role") == "assistant"}
    bot_turns = sum(1 for h in history if h.get("role") == "assistant")
    last_bot = next((h.get("content", "") for h in reversed(history)
                     if h.get("role") == "assistant"), "")

    def fresh(pool: List[str]) -> List[str]:
        # a reply counts as used even when an echo was put in front of it
        return [p for p in pool if not any(_norm(p) in u for u in used)]

    kind = _kind(user_text)
    # "hmm", "ok", "thanks bye" look English; answer in the chat's language.
    if script == "en" and (kind != "normal" or len(user_text.split()) <= 3):
        for h in reversed(history):
            if h.get("role") == "user":
                prev_script = intents.detect_script(h.get("content", ""))
                if prev_script != "en":
                    script = prev_script
                    break
    answering = last_bot.rstrip().endswith(("?", "？"))
    if kind in ("closing", "dont_know", "minimal"):
        cand = fresh(_pool(data[kind], script))
        if cand:
            return cand[bot_turns % len(cand)]
        if kind == "minimal":
            cand = fresh(_pool(data["generic"], script))
            if cand:
                return cand[0]

    # Which topic are we on? A message with no clear topic ("ha, kal theke")
    # stays on the topic of the last user messages.
    current = topic.intent if topic.intent not in _NON_TOPICS else None
    previous = None
    for h in reversed(history):
        if h.get("role") == "user":
            previous = _topic_of(h.get("content", ""))
            if previous:
                break
    if current is None and previous and (topic.confidence < 0.45 or answering
                                         or topic.intent in ("other", "positive")):
        current = previous
    # An answer to Noor's question stays on the same topic unless the new
    # topic is clear ("prai 2 ghonta phone chalai" is still about sleep).
    elif answering and previous and current != previous and topic.confidence < 0.55:
        current = previous

    # Non-problem intents (greeting, thanks, about Noor …) keep their own reply.
    if current is None and topic.intent in _NON_TOPICS and topic.intent != "other":
        cand = fresh(intents.topic_replies(topic.intent, script))
        if cand:
            return cand[0]

    candidates: List[str] = []
    is_new_topic = current is not None and current != previous
    if current:
        openers = fresh(intents.topic_replies(current, script))
        follow = fresh(_pool(data["topic"].get(current, {}), script))
        if is_new_topic or not follow:
            candidates = openers + follow
        else:
            candidates = follow + openers

    # A tool every few turns, once the talk has gone on a while
    # (never on the first reply to a new topic).
    offered_tool = False
    if bot_turns >= 4 and bot_turns % 4 == 0 and not is_new_topic:
        tools = fresh(_pool(data["tools"], script))
        if tools:
            candidates = tools[:1] + candidates
            offered_tool = True

    if not candidates:
        candidates = fresh(_pool(data["generic"], script))
        if candidates:
            # rotate so two chats don't always go the same way
            k = (len(_norm(user_text)) + bot_turns) % len(candidates)
            candidates = candidates[k:] + candidates[:k]
    if not candidates:
        candidates = fresh(_pool(data["tools"], script)) or \
                     fresh(intents.topic_replies("other", script))
    if not candidates:
        # Everything has been said once: reuse, but never the last reply.
        everything = _pool(data["generic"], script)
        candidates = [p for p in everything if _norm(p) != _norm(last_bot)] or everything

    reply = candidates[0]

    # The user is answering Noor's question: reflect their words first.
    echo = _echo(user_text)
    if answering and echo and kind == "normal" and not is_new_topic \
            and not offered_tool:
        lead = _pool(data["echo"], script)
        reply = lead[bot_turns % len(lead)].format(echo=echo) + reply
    return reply
