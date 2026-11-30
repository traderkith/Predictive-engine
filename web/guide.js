/* "How to read this" boxes: plain-language guides for each tab. Edit freely. */
window.GUIDES = {
  map: {
    title: "How to read the map",
    points: [
      ["Teal lines", "the main routes oil tankers sail. Thicker means more oil."],
      ["Purple dashed lines", "oil pipelines on land."],
      ["Yellow circles", "oil fields whose oil is priced off Brent (Europe, Middle East, Africa). Blue circles are priced off WTI (the US). Bigger means more oil."],
      ["White rings", "export ports and hubs, where oil is loaded onto ships."],
      ["Big circles with a name", "the straits: narrow sea passages that tankers must use. If one closes, a lot of oil can't get through. The inner colour shows ship traffic versus normal; the glow turns red when the news names that strait."],
      ["Small red, orange and green dots", "fighting or attacks reported in the news near oil sites. Red is close to oil and mentions oil, ships, drones or missiles."],
      ["Shaded countries", "countries under oil sanctions."],
      ["Right-hand list", "the most important alerts. Click one with a location to fly there on the map."],
    ],
    tip: "Start with the summary box at the top of the alerts list. It sums up the whole dashboard in a few plain sentences.",
  },
  news: {
    title: "How to read the news",
    points: [
      ["Red", "big news that can move the oil price a lot today, for example an attack on an oil port."],
      ["Orange", "worth watching: it could grow into something bigger."],
      ["Green", "background. You can usually skip it."],
      ["▲ up / ▼ down", "the way oil prices usually go after news like this. A tendency, not a promise."],
      ["Click a story", "to see what it means, what to watch next, and a lesson from your books."],
    ],
    tip: "Markets react to surprises. News that everyone expected is usually already in the price. Big news that turns out short-lived (fixed in days) usually fades fast.",
  },
  sanctions: {
    title: "How to read sanctions",
    points: [
      ["What sanctions do", "they stop or limit who can buy, ship or insure oil from a country. Less oil reaching the market can lift prices."],
      ["Why the effect is often smaller", "sanctioned oil often still flows, to China or India, at a discount. Watch whether volumes really drop."],
      ["End dates", "EU sanctions on Russia must be renewed every six months by all EU countries. If one country blocks it, they lapse. That risk shows up in the news in the weeks before the date."],
      ["Open-ended", "US sanctions usually have no end date; they last until lifted."],
    ],
    tip: "Orange dots in the OFAC list are new US actions that mention oil countries. New tanker or buyer sanctions matter most.",
  },
  calendar: {
    title: "How to read the calendar",
    points: [
      ["Red", "OPEC+ decisions: they set how much oil the big producers pump. Surprises move oil the most."],
      ["Orange", "the EIA weekly stock report (Wednesday 10:30 US Eastern) and the Fed rate decision."],
      ["API preview", "the oil industry's own stock estimate, the evening before the EIA. A hint, not the answer."],
      ["Holiday weeks", "the EIA report moves to Thursday. The calendar reads the real dates from the EIA website."],
      ["Times", "shown in your own time zone."],
    ],
    tip: "Around a big release, prices can jump within seconds and the first move often reverses. Many traders don't hold a position through it.",
  },
  opec: {
    title: "How to read OPEC+",
    points: [
      ["What OPEC+ is", "a group of big oil producers (Saudi Arabia, Russia, Iraq, UAE and others) that agrees how much oil each one pumps."],
      ["Cuts and increases", "a cut means less oil (usually prices up); an increase means more oil (usually prices down)."],
      ["Real output", "the table shows what each country actually pumps (EIA data), which often differs from what was promised."],
      ["Spare capacity", "oil a country could add quickly, mostly Saudi Arabia and the UAE. It is the world's safety buffer when supply is lost elsewhere."],
    ],
    tip: "Your books note that OPEC members pumped above their quotas most of the time. Trust actual output over announcements.",
  },
  cot: {
    title: "How to read COT (who is betting on what)",
    points: [
      ["Money managers", "hedge funds and other speculators. The big number is their bets on rising oil minus their bets on falling oil."],
      ["Positive / negative", "positive means more of them bet on rising prices; negative means more bet on falling prices."],
      ["3-year percentile", "how extreme today's bets are. 90% means more bullish than 90% of the last 3 years."],
      ["Producers", "oil companies that sell future output to lock in prices. They are almost always short; that's normal."],
    ],
    tip: "Extremes are the signal. When funds are crowded one way (below 15% or above 85%), a surprise the other way can cause a sharp move as they all rush out. The data is three days old when it comes out (Friday, as of Tuesday).",
  },
  inventories: {
    title: "How to read US oil stocks (the EIA report)",
    points: [
      ["The big tank", "picture all US oil in storage as one tank. Oil comes in from production and imports, and goes out to refineries and exports."],
      ["Draw", "stocks fell: more went out than came in. Usually bullish (prices up)."],
      ["Build", "stocks rose. Usually bearish (prices down)."],
      ["Normal for this week", "stocks rise and fall with the seasons. We compare each change with the average for the same week over the last 5 years."],
      ["Cushing", "the town in Oklahoma where WTI oil is delivered. Stocks there move WTI extra."],
      ["Gasoline and diesel", "fuel stocks can tell a different story than crude, and prices can reverse because of them."],
      ["SPR", "the government's emergency reserve. It is not in the headline number."],
    ],
    tip: "Markets react to the surprise versus what analysts expected, not the raw number. Analyst forecasts are not free, so the portal compares with the seasonal normal and shows the API preview from the evening before. A draw of 6 million when 2 million was expected is bullish; a build when a draw was expected is bearish.",
  },
  shock: {
    title: "How to use the calculator",
    points: [
      ["Barrels lost", "how much oil stops flowing each day. The world uses about 105 million barrels a day."],
      ["Spare capacity", "how much OPEC can add quickly to fill the gap."],
      ["Emergency stocks", "governments can release oil from reserves (like the US SPR)."],
      ["Market mood", "panic buying makes moves much bigger (1979: a 3% loss gave +126%)."],
      ["Result", "how much Brent might rise, based on what similar shocks did in history. Use the range, not the single number."],
    ],
    tip: "Try a preset (for example a partial Hormuz blockade) to see how history played out, then change the sliders.",
  },
  brain: {
    title: "What the mega brain is",
    points: [
      ["What's in it", "rules, numbers and history lessons about oil and geopolitics, taken from your books."],
      ["How it's used now", "the portal quotes the matching book lesson next to news and in the calculator. It does not yet decide what is red, orange or green; simple, readable rules do that."],
      ["Next (phase 2)", "test the rules on 40 years of price data and keep only the ones that really worked."],
    ],
    tip: "Type a topic like 'Hormuz' or 'spare capacity' to read what the books say.",
  },
  sources: {
    title: "How to read this page",
    points: [
      ["Green dot", "the feed is working."],
      ["Orange dot", "the last refresh failed, but older data is still shown."],
      ["Red or grey dot", "no data yet. Some feeds need a free key: paste it in the box above."],
    ],
    tip: "",
  },
};

window.HEADER_TIPS = {
  brent: "Brent: the world's main oil price, set in London. Most oil from Europe, Africa and the Middle East is priced off it.",
  wti: "WTI: the US oil price, delivered in Cushing, Oklahoma.",
  spread: "Brent minus WTI. Usually a few dollars, because US oil must be shipped to reach world buyers.",
  curve: "Backwardation: oil now costs more than oil later, so the market is tight (bullish). Contango: oil later costs more, so supply is plentiful (bearish).",
  risk: "Big (red) and medium (orange) alerts in the last 24 hours.",
};
