"""Red / orange / green impact rules for headlines and events.

The rules are deliberately simple and readable so you can tune them.
Thresholds follow the blueprint:
  red    = can move oil 3%+ within days, or removes 1 mb/d or more
  orange = could move oil 1-3%, or raises risk without cutting supply yet
  green  = background, under 1% expected effect
They are a starting point and get tuned in the phase 2 backtest.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Places and assets where trouble hits oil supply directly.
OIL_ASSETS = [
    "hormuz", "bab el-mandeb", "bab al-mandab", "red sea", "suez", "sumed", "abqaiq", "ras tanura",
    "kharg", "basra", "fujairah", "ceyhan", "novorossiysk", "cpc", "primorsk", "ust-luga",
    "tuapse", "druzhba", "yanbu", "ghawar", "khurais", "es sider", "ras lanuf", "sharara",
    "kirkuk", "cushing", "sullom voe", "johan sverdrup", "forties", "bonny", "tengiz",
    "permian", "gulf of mexico", "refinery", "refineries", "oil terminal", "export terminal",
    "pipeline", "oil field", "oilfield", "tanker", "oil depot", "oil facility", "oil facilities",
    "loading port", "crude export", "oil export", "oil exports",
]
ATTACK = [
    "attack", "attacked", "strike", "strikes", "struck", "drone", "drones", "missile", "missiles",
    "explosion", "blast", "fire at", "ablaze", "seized", "seizure", "hijack", "sabotage",
    "blockade", "shelling", "bombed", "hit by", "rocket",
]
SHUTDOWN = [
    "shut", "shut down", "shutdown", "halted", "halt", "suspended", "force majeure", "outage",
    "closed", "closure", "offline", "disrupted", "disruption", "blocked",
]
OPEC_SURPRISE = [
    "surprise cut", "emergency meeting", "unexpected cut", "deeper cut", "extra cut",
    "price war", "abandon quota", "quits opec", "leaves opec", "exit opec",
]
OPEC_NORMAL = ["opec", "opec+", "output quota", "production cut", "production increase", "output hike", "output increase", "unwind"]
SANCTIONS = ["sanction", "sanctions", "price cap", "embargo", "ofac", "shadow fleet", "blacklist", "designat"]
TENSION = [
    "houthi", "iran", "israel", "hezbollah", "missile", "navy", "warship", "military", "troops",
    "escalat", "tension", "threat", "ultimatum", "mobiliz", "invasion", "war", "ceasefire", "conflict",
    "ukraine", "russia", "venezuela", "libya", "nigeria militant", "kurdistan",
]
WEATHER = ["hurricane", "tropical storm", "cyclone", "typhoon", "freeze", "winter storm"]
MACRO = ["fed ", "fomc", "rate cut", "rate hike", "inflation", "recession", "china demand", "pmi", "gdp", "tariff"]
INVENTORY = ["inventor", "stockpile", "crude stocks", "eia report", "api report", "draw", "build", "spr"]

BEARISH_HINTS = [
    "ceasefire", "peace deal", "peace talks", "truce", "sanctions lifted", "lift sanctions", "eases sanctions",
    "output increase", "production increase", "output hike", "raise output", "boost output", "unwind",
    "restart", "resumed", "resumes", "reopen", "back online", "recession", "demand slump", "weak demand",
    "build", "glut", "surplus", "oversupply", "price war", "tariff",
]
BULLISH_HINTS = [
    "attack", "strike", "drone", "missile", "explosion", "seized", "blockade", "shut", "halt", "outage",
    "force majeure", "disrupt", "new sanctions", "tightens sanctions", "price cap", "production cut",
    "output cut", "deeper cut", "draw", "hurricane", "escalat", "closure",
]


def _has(text: str, words: list[str]) -> list[str]:
    hits = []
    for w in words:
        if w.endswith(" ") or not w[-1].isalnum():
            if w in text:
                hits.append(w.strip())
        elif re.search(r"(?<![a-z])" + re.escape(w), text):
            hits.append(w)
    return hits


@dataclass
class Verdict:
    level: str        # red / orange / green
    category: str     # Supply attack, OPEC, Sanctions, Tension, Weather, Macro, Inventories, Market
    bias: str         # bullish / bearish / neutral (for oil prices)
    reason: str       # plain-words explanation
    score: int


def classify(title: str, summary: str = "") -> Verdict:
    text = f" {title} {summary} ".lower()
    assets = _has(text, OIL_ASSETS)
    attack = _has(text, ATTACK)
    shut = _has(text, SHUTDOWN)
    sanc = _has(text, SANCTIONS)
    tension = _has(text, TENSION)
    weather = _has(text, WEATHER)
    opec_s = _has(text, OPEC_SURPRISE)
    opec_n = _has(text, OPEC_NORMAL)
    macro = _has(text, MACRO)
    inv = _has(text, INVENTORY)

    score = 0
    category = "Market"
    reason = "General oil-market news."

    if assets and (attack or shut):
        score = 90 if attack else 70
        category = "Supply attack" if attack else "Supply outage"
        reason = f"{(attack or shut)[0].capitalize()} involving {assets[0]}: direct risk to oil supply."
    elif opec_s:
        score = 85
        category = "OPEC"
        reason = f"OPEC+ surprise ({opec_s[0]}): can move prices several percent."
    elif sanc and (assets or "oil" in text or "crude" in text or "rosneft" in text or "lukoil" in text):
        score = 55
        category = "Sanctions"
        reason = "New or changed oil sanctions: shifts who can buy and ship crude."
    elif weather and ("gulf" in text or "oil" in text or "refiner" in text):
        score = 55
        category = "Weather"
        reason = f"{weather[0].capitalize()} near oil production or refining."
    elif opec_n:
        score = 45
        category = "OPEC"
        reason = "OPEC+ policy news. Watch for changes versus expectations."
    elif tension and (assets or attack):
        score = 45
        category = "Tension"
        reason = "Military or political tension in an oil region; supply not hit yet."
    elif tension:
        score = 25
        category = "Tension"
        reason = "Geopolitical background news."
    elif inv:
        score = 30
        category = "Inventories"
        reason = "Inventory data: moves prices on surprises versus forecasts."
    elif macro:
        score = 25
        category = "Macro"
        reason = "Macro news that affects oil demand."

    if score >= 70:
        level = "red"
    elif score >= 40:
        level = "orange"
    else:
        level = "green"

    bull = len(_has(text, BULLISH_HINTS))
    bear = len(_has(text, BEARISH_HINTS))
    if bull > bear:
        bias = "bullish"
    elif bear > bull:
        bias = "bearish"
    else:
        bias = "neutral"
    return Verdict(level=level, category=category, bias=bias, reason=reason, score=score)


def level_for_event(distance_km: float, root_code: str, mentions: int, oil_words: bool) -> str:
    """Colour for a GDELT conflict event (CAMEO root 18 assault, 19 fight,
    20 mass violence) by how close it is to oil infrastructure and whether
    the article mentions oil, shipping, drones or missiles."""
    # GDELT geocodes many ordinary crimes to the nearest city, so red needs
    # oil or military words in the article itself, not just proximity
    military = root_code in ("19", "20")
    if distance_km <= 80 and oil_words:
        return "red"
    if (distance_km <= 80 and (military or mentions >= 5)) or (distance_km <= 250 and (oil_words or (military and mentions >= 10))):
        return "orange"
    return "green"
