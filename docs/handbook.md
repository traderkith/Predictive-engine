# Desk handbook (read by every research round)

The person's firm rule: the desk works on its own, keeps finding and improving profitable strategies, and only
reports real, tested edges. Never report lists of failed or untested ideas to the person. Failures go quietly
into the Test lab archive (backend/lab/playbook.py BOOK_SYSTEMS, docs/method_log.md).

## The 24/7 desk

`backend/watch.py` runs every 15 minutes on GitHub (`.github/workflows/desk.yml`, free for this public repo).
Its memory is on the `desk-data` branch:

| File | What it holds |
| --- | --- |
| heartbeat.json | Last check, open tested trades, news archive progress |
| scoreboard.json | Every forecaster scored against the base rate, 1 hour to 3 months ahead, plus the daily search of signal pairs |
| forecast_log.csv | Live calls written down before the outcome, scored when their time is up |
| desk_log.md | One line per daily research review |
| news_oil.csv | GDELT daily oil news count, total articles and tone since 2017 |

Phone alerts (Telegram, secret TELEGRAM_BOT_TOKEN) go out only for: a tested trade opening, a tested trade
closing, a forecaster or signal pair newly earning an edge, or an edge being lost.

## Weekly method review (step added to every weekly round)

1. Fetch the `desk-data` branch and read heartbeat.json, scoreboard.json, desk_log.md and the live record in
   forecast_log.csv. If the heartbeat is more than 2 hours old, find out why from the latest workflow runs and fix it.
2. Work out which desks, data and methods add skill and which never do.
3. Improve the process with the research methods in the master brain (data/mega_brain/):
   - Superforecasting (Tetlock): base rates first, small updates, Brier scoring, extremizing the combined forecast.
   - Handbook of News Analytics: news volume, tone, novelty and surprise (news_oil.csv, the GPR index).
   - Data Analytics in Finance: walk-forward only, leakage checks, feature selection.
   - Murphy, Intermarket Analysis: dollar, bonds, stocks, commodities and their lead/lag.
   - Aronson, Evidence-Based Technical Analysis: data-mining bias, luck checks.
   - Carver, Clenow: volatility sizing, robustness across periods.
4. Make at most 2 concrete method changes a week (a new forecaster state in `scoreboard.daily_states`, a better
   calibration or combination step, a fairer test). Keep a change only if the Scoreboard improves in the
   confirmation years (2013 on) without getting worse in the design years. Log each change and its effect in one
   line in docs/method_log.md.
5. Forecast ideas (odds of up or down) go into the Scoreboard; trade ideas go through research.py as before.

## Edge standard (backend/lab/scoreboard.py)

A forecaster has an edge only if it beats the base rate in 1988-2012, since 2013 and in the last 3 years, passes
the block-bootstrap luck check (p < 0.05, or p < 0.01 for signal pairs), and is big enough to trade: skill of 0.5%
or more since 2013 with at least 30 strong calls, 55% of them right. Do not loosen this standard to find edges.
