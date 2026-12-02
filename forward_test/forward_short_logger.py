#!/usr/bin/env python3
"""Append new BTCUSDT 4H SHORT forward-test entries to a CSV ledger.

Standard-library only. No exchange connection and no order placement.
"""
import argparse
import csv
import math
import os
from datetime import datetime

FIELDS = [
    "signal_time_utc", "entry_time_utc", "direction",
    "di_plus", "di_minus", "adx", "atr",
    "atr_rank", "adx_rank", "risk_fixed_pct", "risk_adaptive_pct",
    "adaptive_reason", "entry_open", "stop_price", "stop_distance_pct",
    "fee_round_trip_pct", "fixed_net_return_pct", "adaptive_net_return_pct",
    "exit_time_utc", "exit_reason", "notes",
]


def rma(values, period):
    out = [float("nan")] * len(values)
    total = 0.0
    count = 0
    for i, value in enumerate(values):
        if not math.isfinite(value):
            continue
        if count < period:
            total += value
            count += 1
            if count == period:
                out[i] = total / period
        else:
            out[i] = (out[i - 1] * (period - 1) + value) / period
    return out


def percentile_rank(series, i, window=100):
    sample = [x for x in series[i-window:i] if math.isfinite(x)]
    if len(sample) < int(window * 0.8) or not math.isfinite(series[i]):
        return float("nan")
    return 100.0 * sum(x <= series[i] for x in sample) / len(sample)


def load_bars(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required = {"timestamp_utc", "open", "high", "low", "close"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("CSV missing required columns: " + ", ".join(sorted(required)))
        bars = []
        for row in reader:
            bars.append({
                "time": row["timestamp_utc"],
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
            })
    bars.sort(key=lambda x: x["time"])
    if len({b["time"] for b in bars}) != len(bars):
        raise ValueError("Duplicate candle timestamps found.")
    return bars


def build_indicators(bars):
    n = len(bars)
    tr = [float("nan")] * n
    plus_dm = [0.0] * n
    minus_dm = [0.0] * n
    for i in range(1, n):
        h, lo, prev_c = bars[i]["high"], bars[i]["low"], bars[i-1]["close"]
        tr[i] = max(h-lo, abs(h-prev_c), abs(lo-prev_c))
        up = h - bars[i-1]["high"]
        down = bars[i-1]["low"] - lo
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0
    atr = rma(tr, 14)
    p_rma, m_rma = rma(plus_dm, 14), rma(minus_dm, 14)
    plus_di = [100*p_rma[i]/atr[i] if math.isfinite(atr[i]) and atr[i] else float("nan") for i in range(n)]
    minus_di = [100*m_rma[i]/atr[i] if math.isfinite(atr[i]) and atr[i] else float("nan") for i in range(n)]
    dx = [100*abs(plus_di[i]-minus_di[i])/(plus_di[i]+minus_di[i])
          if math.isfinite(plus_di[i]) and math.isfinite(minus_di[i]) and plus_di[i]+minus_di[i] else float("nan")
          for i in range(n)]
    adx = rma(dx, 14)
    atr_rank = [percentile_rank(atr, i) for i in range(n)]
    adx_rank = [percentile_rank(adx, i) for i in range(n)]
    return plus_di, minus_di, adx, atr, atr_rank, adx_rank


def accepted_signals(bars, plus_di, minus_di, adx_rank, atr):
    candidates = []
    for i in range(210, len(bars)-1):
        vals = (plus_di[i], minus_di[i], adx_rank[i], atr[i])
        if not all(math.isfinite(x) for x in vals):
            continue
        di_falling = all(plus_di[k] < plus_di[k-1] for k in range(i-2, i+1))
        dm_rising = all(minus_di[k] > minus_di[k-1] for k in range(i-2, i+1))
        gap = abs(plus_di[i] - minus_di[i])
        gap3 = abs(plus_di[i-3] - minus_di[i-3])
        gap6 = abs(plus_di[i-6] - minus_di[i-6])
        if (minus_di[i] > plus_di[i] and di_falling and dm_rising
                and gap > gap3 and gap3 < gap6 and adx_rank[i] >= 50):
            candidates.append(i)
    accepted, last = [], -10**9
    for i in candidates:
        if i - last >= 13:
            accepted.append(i)
            last = i
    return accepted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candles_csv")
    parser.add_argument("--ledger", default="forward_short_ledger.csv")
    parser.add_argument("--start-after", default=None,
                        help="Optional UTC timestamp override; otherwise persistent .state checkpoint is used")
    parser.add_argument("--fee-pct", type=float, default=0.20)
    args = parser.parse_args()

    bars = load_bars(args.candles_csv)
    if len(bars) < 400:
        raise ValueError("Need at least 400 4H candles for warm-up and rank history.")
    plus_di, minus_di, adx, atr, atr_rank, adx_rank = build_indicators(bars)
    signals = accepted_signals(bars, plus_di, minus_di, adx_rank, atr)

    state_path = args.ledger + ".state"
    if args.start_after is not None:
        cutoff = args.start_after
    elif os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as sf:
            cutoff = sf.read().strip()
    else:
        # First run anchors at the latest available candle; no historical trades are imported.
        cutoff = bars[-1]["time"]

    known = set()
    if os.path.exists(args.ledger):
        with open(args.ledger, newline="", encoding="utf-8-sig") as f:
            known = {row["signal_time_utc"] for row in csv.DictReader(f)}

    additions = []
    for i in signals:
        signal_time = bars[i]["time"]
        if signal_time < cutoff or signal_time in known or i+1 >= len(bars):
            continue
        entry = bars[i+1]["open"]
        stop = max(b["high"] for b in bars[i-9:i+1]) + 0.25*atr[i]
        distance_pct = 100*(stop-entry)/entry
        ar, dr = atr_rank[i], adx_rank[i]
        if distance_pct <= 0 or not math.isfinite(ar) or not math.isfinite(dr):
            continue
        flagged = ar > 70 or dr > 70
        additions.append({
            "signal_time_utc": signal_time,
            "entry_time_utc": bars[i+1]["time"],
            "direction": "SHORT",
            "di_plus": f"{plus_di[i]:.6f}",
            "di_minus": f"{minus_di[i]:.6f}",
            "adx": f"{adx[i]:.6f}",
            "atr": f"{atr[i]:.6f}",
            "atr_rank": f"{ar:.2f}",
            "adx_rank": f"{dr:.2f}",
            "risk_fixed_pct": "1.00",
            "risk_adaptive_pct": "0.60" if flagged else "1.00",
            "adaptive_reason": ("ATR>70" if ar > 70 else "") + ("|ADX>70" if dr > 70 else "") if flagged else "none",
            "entry_open": f"{entry:.8f}",
            "stop_price": f"{stop:.8f}",
            "stop_distance_pct": f"{distance_pct:.6f}",
            "fee_round_trip_pct": f"{args.fee_pct:.4f}",
            "fixed_net_return_pct": "",
            "adaptive_net_return_pct": "",
            "exit_time_utc": "",
            "exit_reason": "",
            "notes": "",
        })

    write_header = not os.path.exists(args.ledger) or os.path.getsize(args.ledger) == 0
    with open(args.ledger, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerows(additions)

    # Advance checkpoint after processing every signal with a known next-candle open.
    with open(state_path, "w", encoding="utf-8") as sf:
        sf.write(bars[-1]["time"] + "\n")

    print(f"Bars loaded: {len(bars)}; accepted historical signals: {len(signals)}")
    print(f"Forward entries appended: {len(additions)}; ledger: {args.ledger}")
    print("Checkpoint advanced to latest input candle.")
    if not additions:
        print("No new forward entry was ready. The next candle after a signal must exist in the input CSV.")


if __name__ == "__main__":
    main()
