# BTCUSDT 4H SHORT Forward Test

This folder contains a **separate research logger**. It does not modify or connect to the production Pine indicators and it does not place orders.

## Frozen hypothesis

- Market: Bybit BTCUSDT Linear / USDT perpetual, 4H candles.
- DMI and ATR: Wilder(14).
- Signal: DI- is dominant; DI- rises on each of the previous three steps while DI+ falls on each step; DI gap expands from three bars ago to the signal bar; and the gap at three bars ago was smaller than six bars ago (contract-then-expand).
- ADX rank: at least 50 versus the preceding 100 completed bars.
- Signal spacing: at least 13 bars between accepted signals, applying the ADX-rank filter before spacing.
- Entry: next 4H candle open.
- Structural stop: highest high of the 10 bars ending at the signal bar, plus 0.25 * ATR(14) at signal.
- Exit model: 50% at 1R, 25% at 2R, final 25% at close after 18 bars; after price first reaches 1R, move stop to entry from the next candle. If stop and target are both touched in one candle, stop is assumed first.
- Fees: record 0.20% round-trip notional for the base comparison. Slippage is not included and must be recorded separately if known.

## Parallel risk models

For every accepted signal, log both hypothetical position sizes:

1. Fixed reference: risk 1.00% of current equity.
2. Adaptive candidate: risk 0.60% if ATR Rank > 70 **or** ADX Rank > 70 at signal; otherwise 1.00%.

Ranks use only the preceding 100 completed bars, excluding the signal bar from the reference distribution. Signal-time ranks are frozen and must not be updated after entry.

## How to run

Requires Python 3.10+ and no third-party packages.

```bash
python forward_short_logger.py BTCUSDT_LINEAR_4H_from_2021-12-02.csv --ledger forward_short_ledger.csv
```

The input CSV must use the repository's Bybit export columns:
`timestamp_utc,timestamp_ms,open,high,low,close,volume,turnover`.

The logger:
- Recalculates the frozen signal definition from the full available history.
- Adds only accepted signals strictly after the last historical candle timestamp (unless `--start-after` is supplied).
- Waits until the next candle exists before writing an entry, so the entry open is known.
- Appends new rows without overwriting existing ledger rows.
- Avoids duplicate signal timestamps.

On the first run, the logger creates a persistent checkpoint file named `forward_short_ledger.csv.state` (or `<ledger>.state`) at the latest timestamp in the input. This deliberately excludes all historical signals. On later runs, it processes signals at or after the saved checkpoint when their next candle is available, then advances the checkpoint. Append newer completed candles to the input file and rerun. Keep the ledger and its `.state` file together. `--start-after` can override the checkpoint for deliberate manual recovery; avoid using it during normal operation.

## Ledger discipline

Do not delete losing signals or change thresholds during the test. Fill the outcome columns only after the trade has completed. Keep screenshots or exchange candle references for any ambiguous intrabar stop/target sequence.

The minimum review sample is 20–30 **new, independent** trades. This is a research threshold, not proof of statistical significance. Compare fixed and adaptive risk on identical trades. The primary decision criteria are drawdown reduction, net growth after fees, profit factor, and stability across calendar periods.

## Limitations

- This is a signal/position-sizing research logger, not an execution bot or a live exchange feed.
- It does not monitor trades continuously; rerun it with an updated candle CSV.
- No exchange slippage, funding, liquidation, margin constraints, or partial-fill effects are modelled.
- The forward test starts after the historical file's final candle. Historical trades are not counted toward the new 20–30 trade target.


## Automatic Bybit data update (Windows)

Download `update_bybit_4h.py` and `run_forward_test.bat` into the same folder as the historical CSV, `forward_short_logger.py`, and the ledger/state files.

Double-click `run_forward_test.bat`. It:
1. Calls Bybit's public V5 market-kline endpoint for `category=linear`, `symbol=BTCUSDT`, `interval=240`.
2. Refreshes the most recent candle, downloads missing candles, excludes the still-open candle, deduplicates timestamps, and checks strict 4-hour continuity.
3. Runs the frozen SHORT forward logger only if the data update and continuity checks succeed.

No API key is required. The updater uses public market data only. It never accesses account endpoints or places orders. Internet access is required. If Bybit is unavailable from your network, the script stops without running the forward logger.

The first run still uses the existing ledger checkpoint. Keep the CSV, `.state`, and ledger together. Do not delete the checkpoint between runs.
