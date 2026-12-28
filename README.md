# zan_audit_cli

Free, offline trade-log auditor for Indian and global traders — checks data cleanliness, IST/UTC timing, cost drag, and risk metrics without uploading your trades.

> **Privacy First:** Runs 100% on your own computer. Never upload or commit your live trading logs to GitHub.

## How It Works (Plain Language)

zan_audit_cli acts like a strict **post-mortem inspector** for your closed trades. Instead of telling you what to buy or sell, it checks whether your backtest or journal numbers hold up under reality.

1. **Data Check:** Flags missing columns, invalid sides, impossible exit-before-entry times, or zero/negative risk before any scoring runs.
2. **Clock Alignment:** Aligns local timestamps (including Asia/Kolkata / IST) to UTC so sessions and holding periods stay accurate.
3. **Reality & Stress Checks:** Looks past headline profit to check expectancy, concentration (whether one symbol or a few trades carry everything), period-to-period consistency, extra fee/slippage drag, and resampling confidence ranges.
4. **Readable Audit Brief:** Outputs a clean Markdown report locally—your raw CSV stays on your machine.

### What It Does *Not* Do
- Does **not** connect to your broker, place orders, or ask for API keys.
- Does **not** expose private research models—this public CLI runs standalone audit checks.
- Is **not** financial advice.

## Required CSV Format
Columns: symbol,side,entry_time,exit_time,pnl_net,risk_money (optional: _multiple)

- side: LONG or SHORT
- entry_time / exit_time: ISO timestamps (naive timestamps default to --tz)
- isk_money: must be strictly positive (> 0)

## Quick Start
`ash
git clone [https://github.com/Zanfx/zan_audit_cli.git](https://github.com/Zanfx/zan_audit_cli.git)
cd zan_audit_cli
pip install -r requirements.txt
python scripts/run_audit.py --csv samples/sample_trades_indian.csv --out my_audit.md --tz Asia/Kolkata --extra-cost-r 0.0
Support / Optional Tip
This tool is free to use. If it helped you spot a flaw in your strategy, you can optionally support future updates:
- UPI / Buy Me a Coffee / GitHub Sponsors: < 8050779066@kotakbank >
Disclaimer: Research and educational use only. Sample-dependent and NOT financial advice.

## Acknowledgements / Credits

Synthetic latency edge cases were provided by Pietro Panaro (La Vela Futura).
