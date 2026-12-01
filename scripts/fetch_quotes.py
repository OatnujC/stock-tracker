#!/usr/bin/env python3
"""Refresh the dashboard from Yahoo's unofficial chart API; no API key required."""

import argparse
import concurrent.futures
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import exchange_calendars

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / 'data' / 'market.json'
MARKETS = {
    'FTSE': ('^FTSE', 'FTSE 100', 'GBP'),
    'GBPUSD': ('GBPUSD=X', 'GBP/USD', 'USD'),
    'BTC': ('BTC-USD', 'Bitcoin', 'USD'),
    'GOLD': ('GC=F', 'Gold', 'USD'),
    'BRENT': ('BZ=F', 'Brent crude', 'USD'),
    'SPX': ('^GSPC', 'S&P 500', 'USD'),
    'IXIC': ('^IXIC', 'Nasdaq', 'USD'),
    'US10Y': ('^TNX', 'US 10Y', 'USD'),
}
FX = {'USDCAD=X': 'CAD', 'GBPUSD=X': 'USD'}
PERIODS = {'intraday1d': ('1d', '5m'), 'intraday5d': ('5d', '15m'), 'daily1y': ('1y', '1d')}
USER_AGENT = 'Mozilla/5.0 (compatible; JTsBook/2.0; static market dashboard)'


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def numeric(value):
    return value if finite(value) and value > 0 else None


def fetch_chart(symbol, currency, period, now):
    span, interval = PERIODS[period]
    params = urlencode({'range': span, 'interval': interval, 'includePrePost': 'false'})
    last_error = None
    for attempt, host in enumerate(('query2.finance.yahoo.com', 'query1.finance.yahoo.com', 'query2.finance.yahoo.com')):
        try:
            url = f'https://{host}/v8/finance/chart/{quote(symbol, safe="")}?{params}'
            request = Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
            with urlopen(request, timeout=10) as response:
                payload = json.load(response)
            chart = payload.get('chart', {})
            if chart.get('error') or not chart.get('result'):
                raise ValueError(str(chart.get('error') or 'Empty chart response'))
            result = chart['result'][0]
            meta = result.get('meta', {})
            if meta.get('symbol') != symbol or meta.get('currency') != currency:
                raise ValueError('Unexpected symbol or currency')
            quotes = result.get('indicators', {}).get('quote', [])
            closes = quotes[0].get('close', []) if quotes else []
            series = [{'t': int(t), 'c': round(c, 6)}
                      for t, c in zip(result.get('timestamp', []), closes)
                      if finite(t) and 0 < t <= now + 60 and numeric(c) is not None]
            if not series:
                raise ValueError('No price bars returned')
            price, quoted_at = numeric(meta.get('regularMarketPrice')), meta.get('regularMarketTime')
            if period == 'intraday1d' and (price is None or not finite(quoted_at)
                                          or not 0 < quoted_at <= now + 60):
                raise ValueError('Missing or invalid price timestamp')
            return {
                'priceAt': quoted_at,
                'price': price,
                'exchange': meta.get('exchangeName'),
                'previousClose': numeric(meta.get('previousClose', meta.get('chartPreviousClose'))),
                'series': sorted(series, key=lambda p: p['t']),
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
            last_error = error
            if attempt < 2:
                time.sleep(2 ** attempt)
    raise RuntimeError(f'{symbol} {period}: {last_error}')


def market_sessions(now):
    """Publish UTC session boundaries so the browser can classify cached quotes."""
    start, end = now.date() - timedelta(days=10), now.date() + timedelta(days=14)
    sessions = {}
    for code in ('XLON', 'XNYS', 'XTSE'):
        cal = exchange_calendars.get_calendar(code)
        sessions[code] = [
            [int(cal.session_open(day).timestamp()), int(cal.session_close(day).timestamp())]
            for day in cal.sessions_in_range(start.isoformat(), end.isoformat())
        ]
    # The FX spot week follows New York rollover, including across DST changes.
    ny = ZoneInfo('America/New_York')
    sessions['FX'] = []
    for offset in range((end - start).days):
        day = start + timedelta(days=offset)
        if day.weekday() == 6:
            opening = datetime(day.year, day.month, day.day, 17, tzinfo=ny)
            sessions['FX'].append([int(opening.timestamp()),
                                   int((opening + timedelta(days=5)).timestamp())])
    return sessions


def in_refresh_window(windows, timestamp):
    # Leave time for delayed feeds to deliver the closing print.
    return any(opening <= timestamp < closing + 1200 for opening, closing in windows)


def load_previous():
    if DESTINATION.exists():
        previous = json.loads(DESTINATION.read_text())
        if previous.get('schemaVersion') != 2:
            raise ValueError('Unrecognized market.json schema')
        return previous
    return {}


def entries(holdings):
    for holding in holdings:
        venue = ('XTSE' if holding['exchange'] in ('TSX', 'TSXV') else
                 'XLON' if holding['exchange'] == 'LSE' else 'XNYS')
        yield 'holdings', holding['key'], holding['yahoo'], holding['name'], holding['currency'], venue
    for key, (symbol, name, currency) in MARKETS.items():
        venue = {'FTSE': 'XLON', 'GBPUSD': 'FX', 'BTC': '24/7'}.get(key, 'XNYS')
        yield 'markets', key, symbol, name, currency, venue
    for symbol, currency in FX.items():
        yield 'fx', symbol, symbol, symbol, currency, 'FX'


def update_entry(target, entry, group, period):
    old_series = target.get(period) or []
    if old_series and entry['series'][-1]['t'] < old_series[-1]['t']:
        raise ValueError('Received older price history')
    if period == 'intraday1d' and entry['priceAt'] < (target.get('priceAt') or 0):
        raise ValueError('Received an older quote')
    if group != 'fx' or period == 'daily1y':
        target[period] = entry['series']
    if group == 'markets' and period == 'intraday1d':
        target['series'] = entry['series']
    if period == 'intraday1d':
        target.update(price=entry['price'], priceAt=entry['priceAt'], exchange=entry['exchange'])
        if entry['previousClose'] is not None:
            target['previousClose'] = entry['previousClose']
        if group == 'fx':
            target['latest'] = entry['price']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scheduled', action='store_true', help='Respect exchange sessions')
    parser.add_argument('--bitcoin', action='store_true', help='Include Bitcoin in this scheduled slot')
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    timestamp = int(now.timestamp())
    sessions = market_sessions(now)
    previous = load_previous()
    holdings = json.loads((ROOT / 'holdings.json').read_text())['holdings']
    result = {'schemaVersion': 2, 'updatedAt': previous.get('updatedAt'),
              'source': 'Yahoo Finance (unofficial chart API)', 'sessions': sessions,
              'sessionsThrough': int(datetime.combine(
                  now.date() + timedelta(days=13), datetime.min.time(), tzinfo=timezone.utc).timestamp()),
              'holdings': {}, 'markets': {}, 'fx': {}}
    jobs = {}
    for group, key, symbol, name, currency, venue in entries(holdings):
        old = previous.get(group, {}).get(key, {})
        target = dict(old) if old.get('symbol') == symbol and old.get('currency') == currency else {}
        target.update(symbol=symbol, name=name, currency=currency, venue=venue)
        result[group][key] = target
        due = args.bitcoin if venue == '24/7' else in_refresh_window(sessions[venue], timestamp)
        if args.scheduled and not due:
            continue
        for period in ('intraday1d', 'daily1y') if group == 'fx' else PERIODS:
            jobs.setdefault((symbol, currency, period), []).append((group, key))
    if not jobs:
        print('No quotes due.')
        return 0

    failures = successes = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        pending = {pool.submit(fetch_chart, *job, timestamp): job for job in jobs}
        for future in concurrent.futures.as_completed(pending):
            symbol, currency, period = pending[future]
            try:
                entry = future.result()
                for group, key in jobs[symbol, currency, period]:
                    update_entry(result[group][key], entry, group, period)
                successes += 1
            except (RuntimeError, ValueError) as error:
                print(f'Unavailable {symbol}/{period}: {error}', file=sys.stderr)
                failures += 1
    if not successes:
        print('All requests failed; preserving existing data/market.json.', file=sys.stderr)
        return 1

    result['updatedAt'] = now.isoformat()
    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=DESTINATION.parent,
                                         suffix='.tmp', delete=False) as handle:
            temporary = handle.name
            json.dump(result, handle, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            handle.write('\n')
        os.replace(temporary, DESTINATION)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
    print(f'Wrote {DESTINATION}: {successes}/{len(jobs)} requests succeeded.')
    return int(failures > 0)


if __name__ == '__main__':
    sys.exit(main())
