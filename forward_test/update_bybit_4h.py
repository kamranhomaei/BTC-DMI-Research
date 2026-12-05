#!/usr/bin/env python3
"""Update the Bybit BTCUSDT linear 4H candle CSV using public market data only.

No API key, account access, or trading permissions are used.
"""
import argparse
import csv
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

INTERVAL_MS = 4 * 60 * 60 * 1000
FIELDS = ["timestamp_utc", "timestamp_ms", "open", "high", "low", "close", "volume", "turnover"]


def utc_text(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def request_page(base_url, params, timeout):
    url = base_url.rstrip("/") + "/v5/market/kline?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "BTC-DMI-Research-public-data-updater/1.1",
            "Accept": "application/json",
        },
    )
    retry_delays = (5, 15, 30)
    last_error = None
    for attempt in range(len(retry_delays) + 1):
        attempt_started = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                body = response.read().decode("utf-8")
            payload = json.loads(body)
            if payload.get("retCode") != 0:
                raise RuntimeError(
                    "Bybit API error HTTP {} retCode {}: {}".format(
                        status, payload.get("retCode"), payload.get("retMsg")
                    )
                )
            if attempt:
                print(
                    "API request recovered on attempt {}/{} at {}.".format(
                        attempt + 1, len(retry_delays) + 1, attempt_started
                    ),
                    file=sys.stderr,
                )
            return payload
        except Exception as exc:
            last_error = exc
            print(
                "API request attempt {}/{} failed at {} | URL: {} | Error: {}".format(
                    attempt + 1, len(retry_delays) + 1, attempt_started, url, repr(exc)
                ),
                file=sys.stderr,
                flush=True,
            )
            if attempt < len(retry_delays):
                delay = retry_delays[attempt]
                print("Retrying in {} seconds...".format(delay), file=sys.stderr, flush=True)
                time.sleep(delay)
    raise RuntimeError(
        "Bybit request failed after {} attempts. Last error: {}".format(
            len(retry_delays) + 1, repr(last_error)
        )
    )


def read_existing(path):
    if not os.path.exists(path):
        raise FileNotFoundError("Historical CSV not found: " + path)
    rows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None or not set(FIELDS).issubset(reader.fieldnames):
            raise ValueError("CSV header does not match expected Bybit 4H format.")
        for row in reader:
            ts = int(row["timestamp_ms"])
            rows[ts] = {key: row[key] for key in FIELDS}
    if not rows:
        raise ValueError("Historical CSV is empty.")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", default="BTCUSDT_LINEAR_4H_from_2021-12-02.csv")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--category", default="linear", choices=["linear"])
    parser.add_argument("--interval", default="240", choices=["240"])
    parser.add_argument("--base-url", default="https://api.bybit.com")
    parser.add_argument("--timeout", type=int, default=25)
    args = parser.parse_args()

    rows = read_existing(args.csv)
    original_count = len(rows)
    latest_existing = max(rows)

    params = {
        "category": args.category,
        "symbol": args.symbol,
        "interval": args.interval,
        "start": str(latest_existing),
        "end": str(int(time.time() * 1000)),
        "limit": "1000",
    }
    first = request_page(args.base_url, params, args.timeout)
    server_ms = int(first.get("time") or int(time.time() * 1000))
    collected = []
    page = first
    page_count = 0

    while True:
        page_count += 1
        items = page.get("result", {}).get("list", [])
        if not items:
            break
        for item in items:
            if len(item) < 7:
                raise ValueError("Unexpected kline row returned by Bybit.")
            start_ms = int(item[0])
            # Only include fully closed candles; the current live candle is excluded.
            if start_ms + INTERVAL_MS <= server_ms:
                collected.append(item)
        oldest = min(int(item[0]) for item in items)
        if oldest <= latest_existing or len(items) < 1000:
            break
        params["end"] = str(oldest - 1)
        page = request_page(args.base_url, params, args.timeout)

    for item in collected:
        ts = int(item[0])
        if ts + INTERVAL_MS > server_ms:
            continue
        rows[ts] = {
            "timestamp_utc": utc_text(ts),
            "timestamp_ms": str(ts),
            "open": item[1],
            "high": item[2],
            "low": item[3],
            "close": item[4],
            "volume": item[5],
            "turnover": item[6],
        }

    # Drop any still-open candle accidentally present at the tail of the source CSV.
    open_timestamps = [ts for ts in rows if ts + INTERVAL_MS > server_ms]
    for ts in open_timestamps:
        del rows[ts]

    ordered = [rows[ts] for ts in sorted(rows)]
    if not ordered:
        raise ValueError("No fully closed candles remain after update.")
    timestamps = [int(row["timestamp_ms"]) for row in ordered]
    gaps = [b-a for a, b in zip(timestamps, timestamps[1:]) if b-a != INTERVAL_MS]
    if gaps:
        raise RuntimeError(
            "Candle continuity check failed: {} interval gaps/irregularities. "
            "CSV was not rewritten. Investigate missing data before running the signal logger.".format(len(gaps))
        )

    temp_path = args.csv + ".tmp"
    with open(temp_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(ordered)
    os.replace(temp_path, args.csv)

    added = max(0, len(ordered) - original_count)
    replaced_or_refreshed = sum(1 for item in collected if int(item[0]) in rows)
    print("Source: Bybit V5 public market kline (category=linear, symbol={}, interval=240).".format(args.symbol))
    print("API pages read: {}".format(page_count))
    print("CSV rows before: {}".format(original_count))
    print("CSV rows after: {}".format(len(ordered)))
    print("Net new closed candles: {}".format(added))
    print("Fully closed latest candle UTC: {}".format(ordered[-1]["timestamp_utc"]))
    print("Open candles excluded/removed: {}".format(len(open_timestamps)))
    print("Continuity check: PASS (4-hour spacing, no gaps).")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("UPDATE FAILED: {}".format(exc), file=sys.stderr)
        sys.exit(1)
