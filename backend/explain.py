"""Plain-language explanations for beginners.

Every news item, conflict event and data panel gets a short "what this
means" in everyday words. Where a lesson from the books applies, we quote
it in plain words and link the mega brain item it comes from, so you can
read the original in the Mega brain tab.
"""
from __future__ import annotations

# Lessons from the books, rewritten in plain words. The id points to the
# original item in data/mega_brain/oil_geopolitics_core.csv.
LESSONS = {
    "CV-0017": "Oil users can't cut back quickly, so even a small loss of supply can push the price up a lot. One book estimates a 5% loss can almost double the price when stocks are low.",
    "CV-0039": "When OPEC has spare capacity (oil it can add quickly), it can fill a gap and the price spike stays small. When there is little spare capacity, the same loss hurts much more.",
    "CV-0077": "The 1990 Gulf War spike reversed fast because Saudi Arabia pumped more and emergency stocks were released. Watch for these two answers after any big outage.",
    "OTM-0090": "A trader's rule from a North Sea strike: prices rose while the outage lasted and fell back once it was fixed. Close the trade when the problem is solved, not after.",
    "CV-0086": "In 2003 prices rose for months before the Iraq war and fell sharply within days after it started. 'Buy the rumour, sell the news.'",
    "CV-0059": "In 1979 a 3% supply loss caused a 126% price rise, because buyers panicked and hoarded. Fear can move prices more than the real barrels.",
    "CP-0046": "Iran's main pressure tool is the Strait of Hormuz: threats alone raise tanker insurance and freight costs, which lifts prices even if no oil is lost.",
    "O101-0009": "OPEC members often pump more than their quota. What they actually produce matters more than what they announce.",
    "CV-0117": "One study found OPEC produced above its official quotas 96% of the time between 1982 and 2009. Treat cut announcements with caution.",
    "OTM-0025": "In 1983 prices fell sharply because a minister left an OPEC meeting looking upset. He had eaten a bad oyster. Markets overreact to unconfirmed rumours.",
    "O101-0020": "Hurricanes (June to November) shut US Gulf oil platforms and refineries. Fuel prices like gasoline usually jump more than crude.",
    "CD-0020": "Hurricane Katrina in 2005 shut about 90% of US Gulf of Mexico oil output and 10% of US refining.",
    "VB-0003": "Cushing, Oklahoma is where WTI oil is physically delivered. Low stocks there push WTI up versus Brent; high stocks push it down.",
    "OTM-0116": "When near-term oil costs more than later oil (backwardation), the market is short of oil right now. When later oil costs more (contango), there is plenty and traders store it.",
    "CV-0096": "Near the 2008 top, forecasts of $200 oil were everywhere. When everyone is extremely bullish, the top is often close.",
    "OTM-0032": "Russian Urals crude trades at a discount to Brent. Sanctions widen that discount because fewer buyers can take it.",
}

NEWS = {
    "Supply attack": {
        "plain": "Oil equipment or a ship was attacked. If oil can't flow, there is less to sell, so prices usually rise.",
        "watch": "How much oil is lost, and for how long. If it is fixed in days, the price jump usually fades fast.",
        "lessons": ["CV-0039", "OTM-0090"],
    },
    "Supply outage": {
        "plain": "Oil production or exports stopped somewhere. Less oil on the market usually pushes prices up.",
        "watch": "Whether other producers (mainly Saudi Arabia) can replace it, and when it restarts.",
        "lessons": ["CV-0039", "CV-0017"],
    },
    "OPEC": {
        "plain": "News about OPEC+, the group of big producers that agrees how much oil to pump. Cuts usually lift prices; increases usually lower them.",
        "watch": "Only a surprise moves prices. If the decision was expected, it's already in the price. Also watch if members really follow it.",
        "lessons": ["O101-0009", "CV-0117"],
    },
    "Sanctions": {
        "plain": "Sanctions limit who can buy or ship oil from a country (often Russia, Iran or Venezuela). Tougher sanctions can tighten supply and lift prices; easing does the opposite.",
        "watch": "Whether the oil really stops flowing, or just finds other buyers at a discount (often China or India).",
        "lessons": ["OTM-0032"],
    },
    "Weather": {
        "plain": "A storm near oil platforms or refineries. It can shut production for days, which usually lifts prices, especially gasoline and diesel.",
        "watch": "The storm's path through the US Gulf of Mexico, and how many platforms are evacuated.",
        "lessons": ["O101-0020", "CD-0020"],
    },
    "Tension": {
        "plain": "Military or political tension in an oil region. No oil is lost yet, but traders add a 'risk premium' to the price in case it gets worse.",
        "watch": "Whether it turns into a real supply loss. If not, the risk premium often disappears just as fast.",
        "lessons": ["CV-0086", "CV-0059"],
    },
    "Inventories": {
        "plain": "News about how much oil is in storage. Falling stocks (a draw) usually support prices; rising stocks (a build) usually weigh on them.",
        "watch": "The surprise versus what analysts expected, not the raw number.",
        "lessons": ["VB-0003"],
    },
    "Macro": {
        "plain": "News about the economy, interest rates or trade. A stronger economy means more oil demand; a recession or tariffs mean less.",
        "watch": "The US dollar: oil is priced in dollars, so a weaker dollar often lifts oil.",
        "lessons": [],
    },
    "Market": {
        "plain": "General oil-market news, with no direct supply effect.",
        "watch": "Background only. You can usually ignore green items when trading.",
        "lessons": [],
    },
}

STRAIT_EXTRA = {
    "hormuz": ("The Strait of Hormuz carries about a fifth of the world's oil. Even threats there raise shipping insurance and prices.", ["CP-0046"]),
    "red sea": ("Ships avoiding the Red Sea sail around Africa instead: 10 to 14 extra days, higher freight costs and later deliveries to Europe.", []),
    "bab el-mandeb": ("Ships avoiding the Red Sea sail around Africa instead: 10 to 14 extra days, higher freight costs and later deliveries to Europe.", []),
    "houthi": ("Houthi attacks target Red Sea shipping and Saudi oil sites. Ships avoiding the Red Sea sail around Africa: 10 to 14 extra days.", []),
    "refiner": ("A refinery turns crude into fuel. Hitting refineries cuts fuel supply (gasoline, diesel) more than crude: fuel prices rise, and the country may export more crude it can't process.", []),
    "russia": ("Russia is the world's second-largest oil exporter. Attacks on its ports or refineries can cut exports or fuel supply.", []),
    "rumour": ("Unconfirmed news. Wait for confirmation before trading on it.", ["OTM-0025"]),
    "report": ("Unconfirmed news. Wait for confirmation before trading on it.", []),
}


def _lesson(i: str) -> dict:
    return {"id": i, "text": LESSONS[i]}


def explain_news(title: str, category: str, bias: str, level: str) -> dict:
    base = NEWS.get(category, NEWS["Market"])
    t = title.lower()
    extra, lessons = [], list(base["lessons"])
    for key, (text, ls) in STRAIT_EXTRA.items():
        if key in t and text not in extra:
            extra.append(text)
            lessons += [x for x in ls if x not in lessons]
        if len(extra) >= 1:
            break
    direction = {"bullish": "Usually pushes oil prices UP.", "bearish": "Usually pushes oil prices DOWN.",
                 "neutral": "No clear direction for oil prices."}[bias]
    size = {"red": "Big: could move oil 3% or more within days.",
            "orange": "Medium: could move oil 1 to 3%, or raises the risk of a bigger move.",
            "green": "Small: background news, under 1% expected effect."}[level]
    return {
        "plain": " ".join([base["plain"]] + extra),
        "direction": direction,
        "size": size,
        "watch": base["watch"],
        "lessons": [_lesson(i) for i in lessons[:2]],
    }


def explain_event(what: str, near: str, km: int, level: str) -> str:
    if level == "red":
        return (f"A {what.lower()} was reported {km} km from {near}, and the article mentions oil, ships, drones or missiles. "
                "If oil sites or tankers are hit, supply can drop and prices rise. Check the article before acting: these events are machine-read from the news.")
    if level == "orange":
        return (f"A {what.lower()} was reported {km} km from {near}. It may not involve oil at all. "
                "It matters only if fighting spreads to oil sites or shipping.")
    return f"Violence reported {km} km from {near}. Probably unrelated to oil; shown for context."
