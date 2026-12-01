# JT's Book.

A custom dark market dashboard: https://oatnujc.github.io/stock-tracker/

Pure static HTML, CSS and JavaScript. No npm, build step, API keys or embedded TradingView widgets. The page includes an eight-cell markets grid, a Combined/All performance chart and seven uniform watchlist cards. TradingView links open external symbol pages.

## Run locally

Serve the repository with `python3 -m http.server 8000`, then open http://localhost:8000. A web server is required so the browser can fetch `data/market.json`.

## Data and refresh

The dashboard reads `holdings.json` and `data/market.json`. **Actions → Update market quotes → Run workflow** on `main` fetches all symbols immediately, including outside market hours. To run locally, install dependencies with `python3 -m pip install -r scripts/requirements.txt` in a virtual environment, then run `python3 scripts/fetch_quotes.py`.

- Scheduled equity and index refreshes run every 10 minutes during London, New York and Toronto exchange sessions. The exchange calendars account for holidays, early closes and independent daylight saving transitions. A 20-minute window after each close lets delayed feeds deliver closing prices. Bitcoin runs at :03 and :33 UTC every day. Spot FX uses the New York rollover week, sampled at 10-minute intervals on UTC weekdays and 30-minute intervals otherwise. Gold and Brent futures and the US 10Y yield use the US equity calendar as a polling window, so overnight and weekend futures sessions are outside automated coverage.
- The Yahoo Finance chart API supplies prices and history. The updater validates symbol, currency, positive finite values and timestamps, retries through both Yahoo hosts with backoff, and retains prior prices and series when individual requests fail or return older data. Valid updates are written atomically. A partial refresh publishes available data and still fails the workflow so the outage is visible.
- Each card shows the provider's quote timestamp in GMT. During a session, **Up to date** means a quote is no older than the polling interval plus five minutes. **Delayed** allows up to another 15 minutes for provider and scheduler lag. Older or unavailable quotes are **Stale**. After close, a quote from within 20 minutes of the session close is **Market closed**. The page displays the last successful snapshot refresh separately and reloads every five minutes.
- The report job raises a GitHub Actions failure and assigns the repository owner one open issue for repeated failures. Close the issue after resolving the outage. Delivery of GitHub emails and mobile notifications follows the recipient's notification settings. The workflow serializes refresh and deployment.

## Symbols

| Holding | Yahoo symbol | Currency |
| --- | --- | --- |
| Palantir | PLTR | USD |
| AMD | AMD | USD |
| BigBear.ai | BBAI | USD |
| Kraken Robotics | PNG.V | CAD |
| Apple | AAPL | USD |
| BlackBerry | BB | USD |
| iShares Global Clean Energy | ICLN | USD |

| Market | Yahoo symbol |
| --- | --- |
| FTSE 100 | ^FTSE |
| GBP/USD | GBPUSD=X |
| Bitcoin | BTC-USD |
| Gold futures | GC=F |
| Brent crude futures | BZ=F |
| S&P 500 | ^GSPC |
| Nasdaq Composite | ^IXIC |
| US 10Y yield | ^TNX |

## Charts

Range pills select **1D, 5D, 14D, 30D, 365D or YTD** (default 30D, remembered locally). 1D/5D use intraday histories; longer ranges slice daily history, with YTD starting January 1 UTC. Every card has the same size, price styling and sparkline height. Card returns use native currency and the first selected point, or prior close for 1D; the dashed sparkline marks that baseline.

**Combined** defaults to the equal-weighted average of available USD percentage returns. CAD prices are divided by `USDCAD=X`; missing FX falls back to native percentage returns with a visible note. **All** plots seven coloured return lines with legend toggles and pointer/keyboard readouts. Missing histories remain unavailable. Daily FX is carried forward from the last observed rate; coverage notes disclose unavailable holdings.

Click watchlist cards (or focus a card and press Enter/Space) to select multiple holdings. Selected cards have a teal border and check mark. **All** shows only selected lines; **Combined** recalculates returns and any total value for that subset, keeping the configured weighting method. The subtitle lists the selected tickers. Legend toggles share the selection; with no selection, a legend click hides that line by selecting the others. Clearing selection (or deselecting the last card) restores the whole book. TradingView links open independently. Selection is restored from the URL hash, e.g. `#sel=PLTR,AMD`, so it survives reloads and can be bookmarked; unknown tickers are ignored.

Add numeric, nonnegative `shares` for every entry in `holdings.json` to enable value-weighted Combined returns and total value in `baseCurrency` (GBP by default; USD and CAD also supported). Partial share counts keep equal weighting. Value weighting assumes fixed shares throughout the selected period and needs complete price/FX history; missing current prices or FX show total value as **—**. Range and view choices persist in localStorage when available.

## Publishing and incident notes

To activate deployment, commit the workflow to the default branch and set **Settings → Pages → Build and deployment → Source** to **GitHub Actions**, then run **Update market quotes** manually. Confirm that the `github-pages` environment permits `main` and that the live `data/market.json` matches the data commit. The refresh commits changed `data/market.json` to `main` and explicitly deploys a site artifact from the same checkout. The artifact includes the HTML, CSS, JavaScript, holdings and quote JSON, with asset URLs stamped using the current commit. The existing `gh-pages` branch is historical and can be kept for rollback.

On 1 December 2026, the latest quote snapshot and Pages deployment were both dated 25 November. The workflow lived under `docs/`, so GitHub registered only the built-in Pages build workflow. The documented fallback was a box cron job that required restarting after reboot. The available GitHub history shows when it stopped publishing, but gives no definitive reason. Pages also used `gh-pages` as its branch source, so the template's push to `main` would not have refreshed the live site. The new workflow replaces the box script as the publisher. Running the old `scripts/refresh_and_push.sh` against this repository can race with its data commits.

GitHub schedules and Pages delivery can run late, and GitHub may disable schedules after prolonged inactivity. Yahoo's unofficial endpoint may throttle requests, lag, or change without notice. Calendar corrections depend on the pinned exchange-calendar release. The TSX calendar is used for the TSXV holding.
