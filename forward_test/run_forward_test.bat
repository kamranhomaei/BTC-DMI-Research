@echo off
setlocal
cd /d "%~dp0"

set CSV=BTCUSDT_LINEAR_4H_from_2021-12-02.csv
set LEDGER=forward_short_ledger.csv

echo ==========================================
echo 1) Updating closed BTCUSDT 4H candles...
echo ==========================================
python update_bybit_4h.py --csv "%CSV%"
if errorlevel 1 (
  echo.
  echo Candle update failed. Forward logger was NOT run.
  pause
  exit /b 1
)

echo.
echo ==========================================
echo 2) Running frozen SHORT forward-test...
echo ==========================================
python forward_short_logger.py "%CSV%" --ledger "%LEDGER%"
if errorlevel 1 (
  echo.
  echo Forward logger failed. Review the error above.
  pause
  exit /b 1
)

echo.
echo Finished. Keep the CSV, ledger, and ledger.state files together.
pause
