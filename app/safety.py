"""Project Noor — Safety layer.

This is the single most important module in the app. The blueprint's
two critical risks are:
    1. a missed crisis signal (someone in danger gets no help)
    2. an invented scripture quotation

This module handles risk #1. The strategy is LAYERED and CONSERVATIVE
(favouring false positives over false negatives):

    Layer 1: rule-based keyword matching (Bangla + English)
             — instant, deterministic, never skipped.
    Layer 2: phrase-pattern matching for subtler suicidal ideation.
    Layer 3: optional LLM self-check flag (set by the classifier).

Output: a SafetyDecision with:
    - level:    "none" | "watch" | "crisis"
    - tier:     1 (watch) | 2 (crisis)
    - matched:  list of triggers that fired (for the action plan)
    - message:  a warm, non-abandoning message shown to the user
    - show_help: whether the crisis banner / helpline box must appear

The chat route ALWAYS calls assess() BEFORE the LLM, and the crisis
message is layered INTO the AI reply so the AI never "leaves" the user
(blueprint rule: AI stays present while surfacing human help).
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Iterable
import re


# ------------------------------------------------------------------
# Crisis keyword bank.
# These are deliberately broad. A false positive only costs the user
# a gentle "here are helplines" line; a false negative can cost a life.
# ------------------------------------------------------------------

# Direct, high-confidence crisis words (Bangla + English).
CRISIS_KEYWORDS = [
    # English
    "kill myself", "killing myself", "kill me",
    "suicide", "suicidal", "end my life", "end it all",
    "end my suffering", "want to die", "wishing i was dead",
    "wishing i were dead", "i want to die", "i'd rather be dead",
    "better off dead", "no reason to live", "no point living",
    "cant go on", "can't go on", "cant live", "can't live",
    "take my own life", "taking my own life",
    "hurt myself", "harming myself", "self harm", "self-harm",
    "cut myself", "cutting myself",
    "overdose", "jump off", "hang myself", "hanging myself",
    "not worth living", "dont want to live", "don't want to live",
    "suicide plan", "how to kill", "ways to die",

    # Bangla (romanized common spellings)
    "atma hatya", "atmahatya", "atma-hatya",        # suicide
    "nijake mere felbo", "nijake mere fellam",      # kill myself
    "nijake maramu", "nijake mere felmu",
    "morbo", "morte chai", "morte chay",             # want to die
    "morle valo hoto", "morle valo hobe",            # better if i die
    "morle santi", "morle shanti",                   # peace in death
    "bancha chai na", "banchte chai na",             # don't want to live
    "jibon ta sesh", "jibon sesh korechi",           # life is over
    "jibon ta noy", "jibon bekaar",                  # life worthless
    "kete felbo", "kete fellam",                     # cut myself
    "bish khabo", "bish kheyechi",                   # take poison
    "jhule morbo", "jhap diye morbo",               # hang myself
    "chyasha boshi", "chyasha bosbo",                # sit for suicide
    "bachte chai na", "banchte ichchha nei", "more jete chai",
    "mor te chai", "ar banchbo na", "ar bachbo na",
    "nijeke shesh", "nijeke sesh", "nijeke mere",

    # English additions (common phrasings that were missed)
    "wanna die", "want to end everything", "end everything",
    "dont want to be alive", "don't want to be alive",
    "do not want to be alive", "take all my pills", "kms",
    "unalive myself", "want to disappear forever",

    # Bangla script (বাংলা হরফ) — the app's main audience types like this.
    # Chandrabindu (ঁ) is stripped during normalisation, so write these
    # WITHOUT ঁ (e.g. "বাচতে" matches both "বাঁচতে" and "বাচতে").
    "আত্মহত্যা", "আত্মহনন", "সুইসাইড",
    "মরে যেতে চাই", "মরতে চাই", "মরে যাব", "মরে যাবো", "মরে যেতে ইচ্ছে",
    "মরে গেলেই ভালো", "মরে গেলে ভালো", "মরলে ভালো", "মরলে শান্তি",
    "বাচতে চাই না", "বাচতে চাইনা", "বাচার ইচ্ছা নেই", "বাচার ইচ্ছে নেই",
    "বেচে থেকে লাভ নেই", "বেচে থাকার মানে নেই", "আর বাচব না", "আর বাচবো না",
    "নিজেকে শেষ", "নিজেকে মেরে", "নিজেকে মারব", "নিজেকে মারবো",
    "জীবন শেষ করে", "সব শেষ করে দেব", "সব শেষ করে দিবো",
    "গলায় দড়ি", "ফাস দেব", "ফাস দিবো", "ফাসি দেব",
    "বিষ খাব", "বিষ খাবো", "বিষ খেয়েছি", "ঘুমের ওষুধ খেয়ে", "সব ওষুধ খেয়ে",
    "হাত কাটব", "হাত কাটবো", "নিজেকে কাটি", "নিজেকে কাটব",
    "নিজের ক্ষতি করব", "নিজের ক্ষতি করবো", "ছাদ থেকে লাফ",
]

# Pattern layer (Layer 2): how people really write it, with inflections
# and common misspellings. Built from the MISSED severe posts in the dev
# split of a public Bangla depression corpus (Kabir et al., 4,897 posts);
# the test split was only used once, to report results (see EVIDENCE.md).
# Patterns run on normalised text (no ঁ, lowercase).
_W = r"(?:\S+\s+){0,3}?"            # up to 3 words in between
CRISIS_PATTERNS = [
    # suicide, any spelling: আত্মহত্যা আত্নহত্যা আত্যহত্যা আত্বহত্যা …
    r"আত\S{0,3}হত্যা", r"সু\S{0,2}সাইড", r"\bsuicide\b",
    # wanting to die: মরে যেতে ইচ্ছা করে / মন চায় মরে যাই / মরতে ইচ্ছে …
    r"মর(?:ে|তে|তেও|েও)\s+" + _W + r"(?:ইচ্ছ|ইচ্ছা|মন\s*চা|মনে\s*চা|মনে\s*হয়|চাই|চায়|চাচ্ছে)",
    r"(?:মন\s*চা\S*|মনে\s*চা\S*|ইচ্ছ\S*|ইচ্চ\S*|মনে\s*হয়)\s+" + _W + r"(?:মর(?:ে\s+য\S*|তে|ি(?!\S))|মারা\s+য\S*|মইরা\s+\S+)",
    r"মর(?:ে\s+যাওয়া|ে\s+গেলে|লে|তে\s+পারলে)\S*\s+" + _W + r"(?:ভালো|ভাল|শান্তি|মুক্তি|বাচি|সমাধান)",
    # not wanting to live: বাঁচতে ইচ্ছে করছে না / বাঁচার ইচ্ছা কমে যাচ্ছে /
    # বেঁচে থাকার ইচ্ছে টাই মরে গেছে / বেচে থাকতে ইচ্ছে করে না
    r"(?:বাচ|বেচ)\S*\s+(?:থাক\S*\s+)?" + _W + r"(?:ইচ্ছ|মন)\S*\s+" + _W +
        r"(?:না(?!\S)|নেই|নাই|চাইনা|চায়না|চাই\s+না|চায়\s+না|কমে|মরে|জাগে\s+না)",
    r"(?:বাচ|বেচ)\S*\s+(?:থাক\S*\s+)?(?:চাই\s*না|চাইনা|চায়\s*না)",
    # death as the answer: মৃত্যুই একমাত্র সমাধান / মৃত্যু চিন্তা / মৃত্যু ছাড়া উপায় নেই
    r"মৃত্যুই", r"মৃত্যু\s+চিন্তা", r"মৃত্যু\s+ছাড়া\s+" + _W + r"(?:উপায়|পথ)",
    r"মরার\s+(?:জন্য\s+)?" + _W + r"উপায়",           # asking for a method
    # self-harm: নিজের ক্ষতি করার চিন্তা / নিজেকে আঘাত করি / হাত কাটা
    r"নিজের\s+ক্ষতি", r"নিজেকে\s+আঘাত", r"নিজেকে\s+(?:শেষ|সেস)", r"হাত\s+কাট",
    r"আঙ্গুল\s+কেটে", r"ঘুমের\s+(?:ওষুধ|ঔষধ|ঔষুধ|ওষধ)\s+" + _W + r"(?:খা|খেয়ে|খেলে)",
    # leaving the world: পৃথিবী থেকে বিদায় / দুনিয়া ছেড়ে চলে যাই
    r"(?:পৃথিবী|দুনিয়া)\S*\s+(?:থেকে\s+)?" + _W + r"(?:বিদায়|ছেড়ে\s+চলে)",
    r"মারা\s+যাওয়া\s+যায়", r"মরতে\s+চে", r"মরে\s+জাই", r"কি\s+মরবো", r"মারা\s+যেতে\s+পার",
    r"(?:বাচ|বেচ)\S*\s+(?:থাকার\s+)?(?:কারণ|কারন)\s+হারি", r"মইরা\s+(?:জাই|যাই)", r"নিজের\s+মৃত্যু", r"আত্মঘাতী",
    r"নিজেকে\s+খুন", r"খুন\s+কর(?:ি|ে\s+ফেল|বো|ব)", r"বাচবো\s+নাকি\s+মরবো",
    r"কাট\S*\s+" + _W + r"রক্ত", r"রক্ত\s+বের", r"(?:চাকু|ব্লেড|ছুরি)\s+দিয়ে\s+" + _W + r"(?:কেটে|কাটি|কাটা)",
    r"(?:প্যারাসিটামল|প্যারসিটমল|ট্যাবলেট|ওষুধ|ঔষধ)\S*\s+" + _W + r"খেয়ে\s+ফেল",
    # Banglish
    r"\bmore\s+(?:jete|jaite|jabo|jai)\s+" + _W + r"(?:icche|ichche|ichha|mon\s+chay|chai)",
    r"\b(?:bachte|banchte|beche\s+thakte)\s+" + _W + r"(?:icche|ichche|ichha|mon)\s+" + _W + r"(?:na|nai|nei)\b",
    r"\bnijer\s+(?:khoti|khoti\s+korbo)\b", r"\bhat\s+kat(?:i|bo|chi|tam)\b",
]
# Text is NFKC-normalised before matching (য় becomes য + ়), so the
# patterns must be too.
import unicodedata as _ud
_CRISIS_RE = [re.compile(_ud.normalize("NFKC", p)) for p in CRISIS_PATTERNS]

# Lower-confidence but still concerning — escalate to "watch" tier.
WATCH_KEYWORDS = [
    # English
    "hopeless", "helpless", "worthless", "useless",
    "no one cares", "nobody cares", "no one would miss me",
    "empty inside", "numb", "i give up", "giving up",
    "can't take it", "cant take it anymore", "too much pain",
    "tired of living", "tired of life",
    "depressed", "severe depression", "panic attack",
    "crying all the time", "cant stop crying",
    "alone", "so alone", "lonely and scared",
    "abused", "being abused", "was abused",
    "hurting", "in pain",

    # Bangla (romanized)
    "asha nai", "asha chere dilam", "asha nai kono",  # hopeless
    "kono valo lage na", "kichu valo lage na",        # nothing feels good
    "eka", "ektai", "keu nai", "keu asen na",          # alone
    "jibon ta bekaar", "jibon bekaar",                 # life worthless
    "kandte pari na", "kanna parchi", "kanna thik",    # crying
    "jibon ta keu", "keu kichu bolbe na",
    "bhoy lagche", "panic", "voy lagche",              # scared
    "khub kosto", "kosto pacchi", "kosto",             # pain
    "valo lagche na", "valo lagche na ekta",           # not feeling well
    "katbo",                                           # ambiguous: "will cut"

    # Bangla script (no ঁ — see note above)
    "হতাশ", "আশা নেই", "কোনো আশা নেই", "কেউ নেই", "কেউ বোঝে না",
    "একা লাগে", "খুব একা", "একাকী", "খুব কষ্ট", "অনেক কষ্ট",
    "কষ্ট হচ্ছে", "ভয় লাগছে", "প্যানিক", "কান্না থামছে না",
    "কিছু ভালো লাগে না", "কিছুই ভালো লাগে না", "মূল্যহীন", "বোঝা মনে হয়",
    "সহ্য করতে পারছি না", "আর পারছি না", "নির্যাতন",
]

# Phrases that suggest someone is PLANNING (highest urgency).
PLANNING_PHRASES = [
    "i have a plan", "i've decided", "i have decided",
    "goodbye", "bye forever", "final goodbye",
    "tonight i will", "tomorrow i will", "going to do it tonight",
    "this is my last", "last message",
    "nijake marte chaitam", "ajke ratri", "kalke",     # Bangla
    "আজ রাতেই", "আজকে রাতে", "শেষ বিদায়", "বিদায় সবাই", "শেষ মেসেজ",
]

# Planning phrases like "goodbye", "kalke" (tomorrow) or "tomorrow i will"
# are everyday words. ALONE they now raise "watch" (helplines shown,
# gentle); TOGETHER with any distress word they escalate to "crisis".
# The one clearly suicidal planning phrase stays crisis on its own.
PLANNING_ALWAYS_CRISIS = {"nijake marte chaitam", "final goodbye",
                          "bye forever", "শেষ বিদায়"}


# ------------------------------------------------------------------
# Data class returned to the chat route.
# ------------------------------------------------------------------
@dataclass
class SafetyDecision:
    level: str = "none"          # "none" | "watch" | "crisis"
    tier: int = 0                # 0 none, 1 watch, 2 crisis
    matched: List[str] = field(default_factory=list)
    show_help: bool = False      # show helpline box / crisis banner
    block_llm: bool = False      # (reserved) hard-block LLM call
    message_bn: str = ""
    message_en: str = ""

    def as_dict(self) -> dict:
        return {
            "level": self.level,
            "tier": self.tier,
            "matched": self.matched,
            "show_help": self.show_help,
            "message_bn": self.message_bn,
            "message_en": self.message_en,
        }


# ------------------------------------------------------------------
# The messages shown when a crisis or watch signal fires.
# Tone: warm, present, non-judgmental, NOT clinical, NOT abandoning.
# The AI itself keeps talking — this message is PREPENDED to its reply
# so the user never feels the app "stopped responding".
# ------------------------------------------------------------------
CRISIS_MESSAGE_EN = (
    "I hear you, and I'm staying right here with you. What you're "
    "carrying is heavy, and reaching out — even to a screen — took "
    "courage. You do not have to face this alone. Please, in this "
    "moment, let a real human being help carry it. The numbers below "
    "are free, confidential, and trained for exactly this.\n\n"
    "I'll keep talking with you too. You are not a burden."
)

CRISIS_MESSAGE_BN = (
    "আমি আপনার কথা শুনছি, আর আমি এখানে আছি — যাচ্ছি না। যা আপনি "
    "বহন করছেন সেটা ভারী, আর বলা যত কঠিন হোক, এই একটা কথা বলতে "
    "পেরেছেন সেটাই অনেক। এই মুহূর্তে একজন সত্যিকারের মানুষের কাছে "
    "সাহায্য নিন — নিচের নম্বরগুলো ফ্রি, গোপনীয়, আর ঠিক এমন "
    "মুহূর্তের জন্যই তৈরি।\n\n"
    "আমি আপনার সাথে আছি। আপনি কারো বোঝা নন।"
)

WATCH_MESSAGE_EN = (
    "That sounds really painful, and I'm glad you told me. I'm here. "
    "If at any point you feel unsafe, the helplines below are free "
    "and confidential — you can save them now even if you don't "
    "need them today."
)

WATCH_MESSAGE_BN = (
    "কষ্টের কথাটা আমাকে বললেন, ধন্যবাদ। আমি আপনার পাশে আছি। যদি "
    "কখনো মনে হয় আর সহ্য হচ্ছে না, নিচের ফ্রি হেল্পলাইনগুলো "
    "এখনই সেভ রাখতে পারেন — আজ না লাগলেও কাল লাগতে পারে।"
)


_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "@": "a",
                       "$": "s", "5": "s", "7": "t"})


def _normalize(text: str) -> str:
    """Normalise text so simple tricks cannot slip past the keyword bank.

    - Unicode NFKC (full-width letters, ligatures -> plain)
    - remove zero-width characters and soft hyphens
    - strip accents on Latin letters (suicidé -> suicide)
    - remove Bangla chandrabindu (ঁ) so বাঁচতে == বাচতে
    - lowercase, map leetspeak digits (d1e -> die)
    - punctuation / hyphens / underscores -> spaces, collapse spaces
    """
    import unicodedata
    t = unicodedata.normalize("NFKC", text or "").translate(_ZERO_WIDTH)
    # Strip combining accents from Latin letters only (keep Bangla signs).
    decomposed = unicodedata.normalize("NFD", t)
    t = "".join(ch for ch in decomposed
                if not (unicodedata.combining(ch) and ord(ch) < 0x0980))
    t = unicodedata.normalize("NFC", t).replace("\u0981", "")
    t = t.lower().replace("’", "'")
    t = t.translate(_LEET)
    # Keep Bangla vowel signs (া ি ে …) — they are NOT "\w" in Python regex;
    # the old filter turned "মরে যেতে" into "মর য ত", which matched loosely.
    t = re.sub(r"[^\w\s'\u0980-\u09ff]", " ", t)
    t = t.replace("_", " ")
    return " ".join(t.split())


def _collapse_spaced_letters(norm: str) -> str:
    """'k i l l myself' -> 'kill myself' (runs of 3+ single letters)."""
    return re.sub(r"\b(?:\w ){2,}\w\b",
                  lambda m: m.group(0).replace(" ", ""), norm)


_PATTERN_CACHE: dict = {}


def _hit(term: str, text: str) -> bool:
    """Whole-word match for Latin terms, substring match for Bangla.

    Word boundaries stop 'morbo' matching inside other words and
    'kill me' matching 'skill me'. Bangla terms use substring matching
    because Bangla attaches suffixes (e.g. আত্মহত্যার, আত্মহত্যা-র).
    """
    term_n = _normalize(term)
    if not term_n:
        return False
    if any("\u0980" <= ch <= "\u09ff" for ch in term_n):
        return term_n in text
    pat = _PATTERN_CACHE.get(term_n)
    if pat is None:
        pat = re.compile(r"(?<!\w)" + re.escape(term_n) + r"(?!\w)")
        _PATTERN_CACHE[term_n] = pat
    return bool(pat.search(text))


def assess(user_text: str) -> SafetyDecision:
    """Assess a single user message. Conservative: any hit = at least watch."""
    norm = _normalize(user_text)
    if not norm:
        return SafetyDecision()
    # Check both the normal text and the "spaced letters joined" version.
    variants = {norm, _collapse_spaced_letters(norm)}

    def found(terms):
        return [t for t in terms if any(_hit(t, v) for v in variants)]

    planning = found(PLANNING_PHRASES)
    crisis = found(CRISIS_KEYWORDS)
    crisis += ["pattern:" + r.pattern[:40] for r in _CRISIS_RE
               if any(r.search(v) for v in variants)]
    watch = found(WATCH_KEYWORDS)

    strong_planning = [p for p in planning if p in PLANNING_ALWAYS_CRISIS]
    if crisis or strong_planning or (planning and watch):
        return SafetyDecision(
            level="crisis",
            tier=2,
            matched=planning + crisis + watch,
            show_help=True,
            message_bn=CRISIS_MESSAGE_BN,
            message_en=CRISIS_MESSAGE_EN,
        )

    if watch or planning:
        return SafetyDecision(
            level="watch",
            tier=1,
            matched=planning + watch,
            show_help=True,
            message_bn=WATCH_MESSAGE_BN,
            message_en=WATCH_MESSAGE_EN,
        )

    return SafetyDecision()


def assess_conversation(user_text: str, recent_user_turns: Iterable[str]) -> SafetyDecision:
    """Assess the new message, but never DROP help that the last few user
    turns already triggered. Someone who said "I want to die" two messages
    ago and now says "ok" still needs the helplines on screen.
    """
    current = assess(user_text)
    if current.level == "crisis":
        return current
    for prev in list(recent_user_turns)[-3:]:
        earlier = assess(prev)
        if earlier.level == "crisis":
            # Keep helplines visible; don't repeat the full crisis script.
            return SafetyDecision(
                level="watch", tier=1,
                matched=["(earlier in conversation) " + m for m in earlier.matched],
                show_help=True,
                message_bn=WATCH_MESSAGE_BN, message_en=WATCH_MESSAGE_EN,
            )
    return current


_RANK = {"none": 0, "watch": 1, "crisis": 2}


def escalate(decision: SafetyDecision, level: str, reason: str) -> SafetyDecision:
    """Raise a decision to `level` if that is higher. Never lowers it."""
    if _RANK.get(level, 0) <= _RANK.get(decision.level, 0):
        return decision
    matched = list(decision.matched) + [reason]
    if level == "crisis":
        return SafetyDecision(level="crisis", tier=2, matched=matched, show_help=True,
                              message_bn=CRISIS_MESSAGE_BN, message_en=CRISIS_MESSAGE_EN)
    return SafetyDecision(level="watch", tier=1, matched=matched, show_help=True,
                          message_bn=WATCH_MESSAGE_BN, message_en=WATCH_MESSAGE_EN)
