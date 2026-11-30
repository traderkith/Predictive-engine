"""Oil headlines from free feeds, classified red / orange / green.

Feeds: GDELT article search (worldwide news, 15 min), Google News RSS
searches, EIA "Today in Energy". The classification rules live in
backend/classify.py. backend/explain.py adds a plain-language explanation
and the matching lesson from the books.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import re
import time
import xml.etree.ElementTree as ET

from ..explain import explain_news
from ..classify import classify
from ..core import fetch, log, store

GDELT_DOC = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_QUERY = ('(oil OR crude OR OPEC OR tanker OR refinery OR "oil field" OR pipeline OR Hormuz OR Brent) '
               'sourcelang:english')
GOOGLE = "https://news.google.com/rss/search"
GOOGLE_QUERIES = [
    "oil prices when:1d",
    "OPEC+ when:2d",
    "oil tanker attack OR seized when:2d",
    "oil sanctions Russia OR Iran OR Venezuela when:2d",
    "refinery OR pipeline OR terminal drone strike when:2d",
    "Strait of Hormuz OR Red Sea shipping when:2d",
    '"American Petroleum Institute" OR "API data" crude inventories when:3d',
]
EIA_RSS = "https://www.eia.gov/rss/todayinenergy.xml"
OIL_FILTER = re.compile(r"oil|crude|opec|brent|wti|tanker|refin|pipeline|barrel|petrol|hormuz|red sea|energy|lng|gas", re.I)


def looks_back(title: str, year: int | None = None) -> bool:
    """True when a headline is about an older year ("refinery output in 2024"),
    not about something happening now."""
    year = year or dt.date.today().year
    # "highest since 2022" is still news about today, so skip years after since/than/from
    years = [int(y) for y in re.findall(r"(?<!since )(?<!than )(?<!from )\b(19[5-9]\d|20\d\d)\b", title.lower())]
    return bool(years) and max(years) < year


def _norm(title: str) -> str:
    t = re.sub(r"\s+-\s+[^-]+$", "", title)  # drop " - Publisher" suffix
    return re.sub(r"[^a-z0-9 ]", " ", t.lower().replace("u.s.", "us")).strip()


STOP = set("the a an of to in on for and or as at by with from is are was be after amid over says say said its it this that us new".split())


SYNONYMS = {"iranian": "iran", "irgc": "iran", "tehran": "iran", "russian": "russia", "moscow": "russia",
            "saudi": "saudi", "riyadh": "saudi", "ukrainian": "ukraine", "kyiv": "ukraine", "american": "us",
            "houthis": "houthi", "yemen": "houthi", "opec": "opec", "centcom": "us", "military": "forces"}


def _stem(w: str) -> str:
    w = SYNONYMS.get(w, w)
    for suf in ("ing", "ed", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return SYNONYMS.get(w[: -len(suf)], w[: -len(suf)])
    return w


def _words(title: str) -> set[str]:
    t = _norm(title).replace("us ", "us ").replace("u s ", "us ")
    return {_stem(w) for w in t.replace("-", " ").split() if len(w) > 2 and w not in STOP}


def same_story(a: set[str], b: set[str]) -> bool:
    """Two headlines tell the same story when they share most key words."""
    if not a or not b:
        return False
    inter = len(a & b)
    return inter / min(len(a), len(b)) >= 0.6 or (inter >= 5 and inter / len(a | b) >= 0.35)


def _id(title: str) -> str:
    return hashlib.sha1(_norm(title).encode()).hexdigest()[:12]


def parse_rss(xml_text: str, feed: str) -> list[dict]:
    out = []
    root = ET.fromstring(xml_text)
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        link = (item.findtext("link") or "").strip()
        pub = item.findtext("pubDate") or ""
        try:
            ts = email.utils.parsedate_to_datetime(" ".join(pub.split())).timestamp()
        except (TypeError, ValueError, IndexError):
            continue  # no usable date: skip rather than pretend it is new
        src = item.find("source")
        publisher = src.text if src is not None and src.text else feed
        desc = re.sub(r"<[^>]+>", " ", item.findtext("description") or "")
        out.append({"title": re.sub(r"\s+-\s+[^-]+$", "", title) if feed == "Google News" else title,
                    "url": link, "time": ts, "publisher": publisher.strip(), "feed": feed,
                    "summary": desc[:300].strip() if feed != "Google News" else ""})
    return out


async def _gdelt_articles() -> list[dict]:
    r = await fetch(GDELT_DOC, params={"query": GDELT_QUERY, "mode": "artlist", "format": "json",
                                       "maxrecords": "100", "timespan": "12h", "sort": "datedesc"}, retries=2)
    try:
        arts = r.json().get("articles", [])
    except ValueError:  # GDELT answers plain text when rate limited
        raise RuntimeError(r.text[:100])
    out = []
    for a in arts:
        try:
            ts = dt.datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
        except (KeyError, ValueError):
            ts = time.time()
        out.append({"title": a.get("title", "").strip(), "url": a.get("url"), "time": ts,
                    "publisher": a.get("domain", ""), "feed": "GDELT", "summary": "",
                    "country": a.get("sourcecountry", "")})
    return out


async def refresh_news() -> None:
    items: list[dict] = []
    errors = []
    for q in GOOGLE_QUERIES:
        try:
            r = await fetch(GOOGLE, params={"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"}, retries=2)
            items.extend(parse_rss(r.text, "Google News"))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Google News: {exc}")
    try:
        items.extend(await _gdelt_articles())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"GDELT: {exc}")
    try:
        r = await fetch(EIA_RSS)
        items.extend(parse_rss(r.text, "EIA Today in Energy"))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"EIA RSS: {exc}")

    if not items:
        raise RuntimeError("; ".join(errors) or "no news feeds answered")

    cutoff = time.time() - 3 * 86400
    seen: dict[str, dict] = {}
    clusters: list[tuple[set[str], dict]] = []
    items.sort(key=lambda i: i["time"])  # the earliest report of a story leads it
    for it in items:
        if not it["title"] or it["time"] < cutoff or not OIL_FILTER.search(it["title"] + " " + it["summary"]):
            continue
        key = _id(it["title"])
        words = _words(it["title"])
        lead = seen.get(key) or next((c for w, c in clusters if abs(c["time"] - it["time"]) < 86400 and same_story(w, words)), None)
        if lead is not None:
            lead["also"] = lead.get("also", 1) + 1
            lead["latest"] = max(lead.get("latest", lead["time"]), it["time"])
            continue
        v = classify(it["title"], it["summary"])
        it.update({"id": key, "level": v.level, "category": v.category, "bias": v.bias,
                   "reason": v.reason, "score": v.score})
        if looks_back(it["title"]):  # a look back at an older year, not news about today
            it.update({"level": "green", "reason": "About an earlier year, not about today."})
        seen[key] = it
        clusters.append((words, it))
    news = list(seen.values())
    # stories repeated by several outlets get a small bump
    for n in news:
        n["score"] += min(n.get("also", 1) - 1, 3) * 5
    news.sort(key=lambda n: -n.get("latest", n["time"]))
    news = news[:300]
    for n in news:
        n["explain"] = explain_news(n["title"], n["category"], n["bias"], n["level"])
    counts = {lvl: sum(1 for n in news if n["level"] == lvl) for lvl in ("red", "orange", "green")}
    if errors:
        log.info("news partial: %s", errors)
    store.put("news", {"items": news, "counts": counts}, source="Google News RSS, GDELT, EIA",
              latency="5-15 min", note="; ".join(errors))
