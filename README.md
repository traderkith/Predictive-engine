# Predictive Engine: oil geopolitics portal (phase 1)

A private, real-time dashboard for trading oil around geopolitics. It runs on your own Mac and uses free data only (€0 a month).

What you get:

- **Globe map**: tanker routes, pipelines, the main oil fields (Brent-linked and WTI-linked), export terminals, the 10 key straits with tanker traffic versus normal, conflicts and strikes near oil assets, and sanctioned countries. Everything is coloured red, orange or green by impact.
- **Alerts feed**: red and orange news, strait anomalies and conflict events, each with the matching rule from the mega brain (the oil and geopolitics items from the books and research papers in the library).
- **Scorecard**: every desk writes down the chance that oil will be higher in 4 hours, 1 week, 4 weeks and 3 months. The portal scores each call when it comes due (Brier score, as in Superforecasting) against oil's normal odds, replays 35 years of weekly calls so there is a track record from day one, and keeps a live log on your Mac (`journal/forecasts.json`).
- **Tabs**: News (red, orange, green), Sanctions (with end and renewal dates), Calendar (FOMC, ECB, EIA, COT, OPEC+), OPEC+ production, COT positioning, US inventories, the supply-shock calculator seeded from historical shocks, a mega brain search, and a data-source health page.

## Start it (first time, about 5 minutes)

1. **Download the code.** On the GitHub page of this repository, click the green **Code** button, then **Download ZIP**. Double-click the ZIP in your Downloads folder to unpack it.
2. **Allow the start file.** Open the unpacked folder. Right-click **start.command**, choose **Open**, then click **Open** again in the warning. (macOS asks this once because the file comes from the internet. If there is no **Open** button, open **System Settings > Privacy & Security**, scroll down and click **Open Anyway** next to start.command.)
3. **Wait for the browser.** A Terminal window opens and installs what it needs the first time (about a minute). Your browser then opens the portal at <http://localhost:8800>. Keep the Terminal window open while you use the portal; close it to stop the portal.

Next time, just double-click **start.command**.

Some feeds take a minute or two to fill on the first start. The **Data sources** tab shows what is loaded.

## Optional free keys (better data, still €0)

Open the **Data sources** tab in the portal, paste the key in the **Your free keys** box and click **Save keys**. It works straight away and is stored only on your Mac (in the hidden `.env` file). No restart needed.

4. **EIA key** (1 minute): unlocks OPEC+ production by country. Go to <https://www.eia.gov/opendata/register.php>, fill in your name and email, and copy the key from the email into `EIA_API_KEY=`.
5. **aisstream.io key** (2 minutes): shows live tankers near the straits. aisstream.io shuts down on 31 December 2026 and no longer accepts new sign-ups; after that date the portal switches it off by itself. Go to <https://aisstream.io>, sign in with GitHub, open **API Keys**, create one, and paste it into `AISSTREAM_API_KEY=`.
6. **IG demo account** (5 minutes, no money needed): real-time Brent and WTI prices instead of 15-minute delayed ones. Create a demo account at ig.com, then in My IG go to **Settings > API keys**, create a key for the demo account, and fill in `IG_API_KEY=`, `IG_USERNAME=` and `IG_PASSWORD=` with your demo login.

7. **Telegram phone alerts** (2 minutes): new playbook trades and big red oil news on your phone. In Telegram, message **@BotFather**, send `/newbot` and pick a name; it replies with a token. Open your new bot and press **Start**. Paste the token in the **Telegram bot token** box (under "Phone alerts"), click **Save keys**, then **Send test message**. Alerts only go out while the portal runs on your Mac.

## The 24/7 desk (runs without your Mac)

GitHub runs the desk for free every 15 minutes, day and night (`.github/workflows/desk.yml`). Each check reads live prices, the Playbook and the current-market setups, keeps the oil news archive up to date, writes down every forecaster's odds and scores the ones whose time is up. Once a day after the US close it refreshes all history and re-scores everything on the **Scoreboard** (Test lab tab), including a search of every pair of signals.

Your phone only hears from it when a tested trade opens or closes, or when a forecaster newly earns (or loses) a proven edge. While the desk runs, your Mac stops sending phone alerts, so nothing arrives twice.

Phone alerts on the desk, once (2 minutes):

1. Copy your Telegram bot token (from @BotFather, the same one as in the portal).
2. On GitHub, open this repository's **Settings > Secrets and variables > Actions**, click **New repository secret**, name it `TELEGRAM_BOT_TOKEN`, paste the token and save.
3. In Telegram, open your bot and send it any message. Within 15 minutes it replies that the desk is watching.

The desk's memory lives on the `desk-data` branch. Its rules for each weekly research round are in `docs/handbook.md`.

## Change it yourself

Everything that is opinion or a list lives in plain files in the **data** folder, so you can edit it without touching code:

| File | What it holds |
| --- | --- |
| `data/assets.json` | Straits, oil fields, terminals, pipelines and tanker routes on the map |
| `data/sanctions.json` | Sanction programmes, their impact colour and end dates |
| `data/calendar_manual.json` | Your own dates: OPEC+ meetings once announced, elections |
| `data/shocks.json` | Historical supply shocks that calibrate the calculator |
| `backend/classify.py` | The red, orange and green rules for news and events |

Restart the portal after a change.

## Data sources (all free)

| Feed | Source | Freshness |
| --- | --- | --- |
| Brent and WTI prices, futures curve | Yahoo Finance futures (or IG demo if set up) | about 15 min delayed (IG: live) |
| Conflicts and strikes | GDELT 2.0 event files | 15 min |
| News | Google News RSS, GDELT, EIA | 5 to 15 min |
| Strait traffic | IMF PortWatch daily chokepoint transits | daily, 3 to 5 days lag |
| Live tankers | aisstream.io (straits, optional key, until 31 Dec 2026) + Digitraffic Finland (Baltic, free, no key) | seconds to 1 minute |
| Sanctions actions | US Treasury OFAC recent actions + your list | hours |
| Calendar | Federal Reserve, ECB, EIA and CFTC schedules | daily |
| COT | CFTC disaggregated report | weekly |
| Inventories, US output | EIA weekly petroleum status | weekly |
| OPEC+ output by country | EIA international data (needs free key) | monthly |

## Honest limits

- **Prices are 15 minutes late** until the IG demo key is added. Fine for watching, not for exact entries.
- **Free ship data is coastal.** Open-ocean and dark-fleet tankers are mostly invisible. IMF PortWatch strait counts come from satellite AIS but arrive a few days late, and its server sometimes refuses requests; the portal retries every 30 minutes and shows grey ("no data") meanwhile.
- **GDELT is fast but noisy.** It machine-codes news worldwide and sometimes puts an ordinary crime at the nearest oil city. Red needs the article itself to mention oil, shipping, drones or missiles; treat a single event as a lead.
- **The calculator shows what history did**, with a wide range. It is not a forecast. Spare capacity defaults are estimates.
- **Sanction end dates marked "verify"** follow the usual renewal rule; check the source link.
- Nothing here is financial advice, and the colours are a starting point that phase 2 tunes with a backtest.

## For developers

```bash
uv run python -m backend      # start (http://localhost:8800)
uv run pytest                 # offline tests on saved copies of real pages
```

Python FastAPI backend (`backend/`), plain HTML/JS front end with MapLibre GL (`web/`), no build step. Collectors refresh in the background and cache their last good result in `cache/`.

## Test lab

The **Test lab** tab tests the books' rules on free oil history (EIA Brent since 1987, New York petrol and heating oil prices, US crude stocks, WTI futures curve to April 2024, CFTC hedge fund positions since 2006). Each rule gets a plain score: how often it was right, against chance, in older and recent years. The **Now** page uses only the rules that passed for its "history-tested odds", and says so when the method itself has not proved an edge yet.

- Code: `backend/lab/` (no extra service; it runs once a day inside the portal).
- Saved history: `data/lab/history/` (newer copies go to `cache/lab/`).
- Historical events (wars, OPEC decisions, sanctions): `data/lab/events.json`. Add your own events there.

## Trade journal

The **Journal** tab logs your own trades (day, swing or investment). When you save a trade, it also saves what every signal and the tested odds said at that moment. Once trades are closed, "What helps your trades" shows your win rate when each signal agreed with you and when it was against you. Trades are stored only on your Mac, in `journal/trades.json`, which is not uploaded to GitHub.

## Playbook (tested setups, tracked live)

The **Playbook** tab shows the setups that survived the research desk (`backend/lab/research.py`). 27 ideas from 8 desks (technical, fundamental, positioning, geopolitics, warfare, macro, news and meetings, sanctions) were written down with fixed rules, then tested as real trades after costs. They ran on a rolled WTI futures index (1985 to 2024) and on Brent spot (to today), with design years 1988–2012, confirmation years 2013 onwards, and a false-discovery check.

Three setups made it: the 55-day breakout, spring strength and autumn weakness, and carry and trend agreeing. Traded together, they beat chance in the design years and stayed profitable afterwards. The portal checks them every 30 minutes (`backend/lab/playbook.py`), shows any open trade with its stop and exit date, adds new trades to the alerts, and sends a Mac notification.

Extra free history used: the Geopolitical Risk index (Caldara and Iacoviello, daily since 1985), Yahoo daily dollar index, S&P 500, VIX and 10-year yield, and EIA petrol, diesel, Cushing, refinery and US output data.

### Meters and high-probability setups
- **Direction meter**: how often oil was higher 4 weeks later, on the futures index since 1988, when the same number of Playbook setups leaned up or down as today. It updates every 5 minutes with the live price.
- **Momentum meter**: live trend strength (Carver's EWMAC blend, −20 to +20) and whether it is building or fading. It is descriptive, not a forecast.
- **High-probability setups**: rare combinations of the Playbook setups that won about 60% or more of their trades in both test periods, on futures and on Brent.
- `backend/lab/odds.py` holds the rejected all-pillar direction and momentum models (walk-forward, calibrated, test period 2016–2026), kept for the record.
