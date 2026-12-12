# Silver Price Bale Bot

Small Python 3.12 service that fetches Silver 999 prices from four public Iranian APIs plus the global XAG spot price, normalizes local prices to Toman/gram, rejects invalid/outlier values, stores an SQLite audit trail, and publishes the weighted average to Bale.

## Deploy on Ubuntu VPS

Install Docker and Compose, then:

```sh
cp .env.example .env
mkdir -p data
# edit .env and set BALE_BOT_TOKEN and BALE_CHANNEL_ID
docker compose up --build -d
docker compose logs -f
```

The container has no inbound ports, runs as an unprivileged user, restarts automatically, and persists the database at `./data/silver_price_bot.db`. Add the bot as an administrator of the Bale channel. Use `docker compose exec silver-bot python -m silver_bot healthcheck` to verify the latest successful cycle.

## Local commands

With `PYTHONPATH=src` and a configured `.env`: `python -m silver_bot once --dry-run`, `python -m silver_bot doctor`, or `python -m silver_bot run`. Configuration defaults and source multipliers are documented in `.env.example` and the PRD.

Back up SQLite with the SQLite backup API (for example, `sqlite3 data/silver_price_bot.db ".backup 'backup.db'"`) while the service is running.

## Noghre Time website

The public Persian RTL website and editorial panel run from the same Python image as the worker. Start the full stack with:

```sh
cp .env.example .env
# set DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS, SITE_URL, and Bale settings
docker compose up --build -d
docker compose logs -f web
```

Create the first editorial administrator once:

```sh
docker compose run --rm web python manage.py createsuperuser
```

Open `/admin/` to publish reports and predictions. Draft records are private; only records marked published appear on the public site. Reports use Markdown and predictions retain their historical outcomes. No content is seeded automatically.

The public pages are `/`, `/price/`, `/chart/`, `/reports/`, `/predictions/`, and `/about/`. Read-only JSON endpoints live under `/api/v1/`. Caddy terminates HTTPS when `SITE_ADDRESS` is set to the production domain; backend and SQLite ports are not exposed.

The channel’s `🌍 XAG` line comes from Gold API’s free, unauthenticated USD-per-troy-ounce endpoint. If that external quote is unavailable, the local silver message is still published without the line.

Premium (حباب) is calculated as each valid Iranian source price minus the global XAG price converted with the configured USDT quote: `XAG USD/oz × USDT Toman/USD ÷ 31.1034768`. The message includes each source premium and the same-weighted average premium; missing global inputs omit premium lines without blocking publication.
# Silver ETF reports

The optional `etf-reporter` worker publishes a website report hourly at 12:00–18:00 Tehran time, Saturday through Wednesday, when at least three eligible funds have traded within the previous 10 minutes. The existing website broadcaster sends the resulting report link to Bale; it does not send to Telegram. Set `ETF_REPORT_ENABLED=true` only after review and after disabling any overlapping scheduler. It defaults to false. `python manage.py broadcast_etf --dry-run` fetches and prints a report without publishing it.

Prices, last-trade timestamps, redemption NAV (`pRedTran`), NAV time, and best bid/ask quantities come directly from TSETMC's fund and market APIs. A relative-value alert appears when the highest bid/NAV minus the lowest ask/NAV is at least 1 percentage point; this is a gross watchlist threshold, not expected profit. Each quote and NAV must be at most 10 minutes old; the top-of-book response has no exchange timestamp, so its retrieval time is shown. Missing or stale NAV, invalid or crossed books, and missing quantities suppress the affected fund. The report links both instrument pages. Switching funds requires owning the sold units or having a permitted short; different holdings, spreads, fees, slippage and convergence risk mean this is not risk-free arbitrage. Fees and executable hedge access are not verified. The `tehran-stocks` project offers a useful SDK for the same TSETMC APIs; the narrowly scoped standard-library adapter avoids introducing its larger dependency tree for these three endpoints.

One unique website report slug per local hour prevents duplicate reports across restarts. The website broadcaster uses its existing delivery and retry behavior. The fresh-trade requirement also suppresses publication when data is unavailable, though it is not an official exchange calendar. Schedule changes must be updated in the worker.
