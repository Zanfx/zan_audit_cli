"""Self-contained HTML report renderer for strategy audit scorecards.

Uses only Python standard library modules plus ``audit_core.audit_card.verdict``
to produce deterministic, escaped, printable HTML reports without external
assets or JavaScript.
"""
from __future__ import annotations

import html
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from audit_core.audit_card import verdict

PathLike = Union[str, Path]

_HEADLINE_TEXT: Dict[str, str] = {
    "PASS": "No major red flags found",
    "CAVEATS": "Edge looks solid, with caveats",
    "NEEDS_ATTENTION": "Edge present, but needs attention",
    "NO_EDGE": "No statistical edge detected",
}

_STATUS_BADGE: Dict[str, str] = {
    "green": "PASS",
    "yellow": "CAUTION",
    "red": "FAIL",
    "na": "N/A",
}

_CHECK_HUMAN_NAME: Dict[str, str] = {
    "edge": "Edge",
    "fee_robustness": "Fee robustness",
    "concentration": "Symbol concentration",
    "stability": "Year-to-year stability",
    "drawdown_risk": "Drawdown risk",
    "data_quality": "Data quality",
}

_SECTION_ORDER: Tuple[str, ...] = (
    "verdict",
    "checks",
    "key-numbers",
    "fee-stress",
    "yearly",
    "drawdown",
    "concentration",
    "methodology",
    "disclaimer",
)

_CSS = """
:root {
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-alt: #f1f5f9;
  --text: #0f172a;
  --muted: #475569;
  --border: #cbd5e1;
  --green-bg: #dcfce7;
  --green-fg: #166534;
  --green-bd: #86efac;
  --yellow-bg: #fef9c3;
  --yellow-fg: #854d0e;
  --yellow-bd: #fde047;
  --red-bg: #fee2e2;
  --red-fg: #991b1b;
  --red-bd: #fca5a5;
  --na-bg: #e2e8f0;
  --na-fg: #334155;
  --na-bd: #cbd5e1;
}

* {
  box-sizing: border-box;
}

body {
  margin: 0;
  padding: 24px 16px;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  line-height: 1.5;
}

main {
  max-width: 900px;
  margin: 0 auto;
}

header {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 20px 24px;
  margin-bottom: 18px;
}

header h1 {
  margin: 0 0 6px 0;
  font-size: 1.65rem;
  line-height: 1.25;
}

.meta-line {
  margin: 4px 0 0 0;
  color: var(--muted);
  font-size: 0.92rem;
}

section {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 20px 24px;
  margin-bottom: 18px;
}

section h2 {
  margin: 0 0 12px 0;
  font-size: 1.2rem;
  border-bottom: 1px solid var(--surface-alt);
  padding-bottom: 8px;
}

.headline {
  padding: 12px 16px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
}

.headline h2 {
  margin: 0;
  border: 0;
  padding: 0;
  font-size: 1.25rem;
}

.headline-pass {
  background: var(--green-bg);
  border-color: var(--green-bd);
  color: var(--green-fg);
}

.headline-caveats {
  background: var(--yellow-bg);
  border-color: var(--yellow-bd);
  color: var(--yellow-fg);
}

.headline-needs_attention,
.headline-no_edge {
  background: var(--red-bg);
  border-color: var(--red-bd);
  color: var(--red-fg);
}

.counts {
  margin: 10px 0 0 0;
  font-size: 0.95rem;
  color: var(--muted);
  font-weight: 600;
}

.takeaways {
  margin: 8px 0 0 0;
  font-size: 0.94rem;
  color: var(--text);
}

.check {
  border: 1px solid var(--border);
  border-left-width: 5px;
  border-radius: 8px;
  padding: 12px 14px;
  margin-bottom: 10px;
  background: var(--surface);
}

.check:last-child {
  margin-bottom: 0;
}

.check.status-green {
  border-left-color: #16a34a;
}

.check.status-yellow {
  border-left-color: #ca8a04;
}

.check.status-red {
  border-left-color: #dc2626;
}

.check.status-na {
  border-left-color: #64748b;
}

.check h3 {
  display: inline;
  margin: 0 0 0 8px;
  font-size: 1rem;
}

.check p {
  margin: 6px 0 0 0;
  color: var(--muted);
  font-size: 0.94rem;
}

.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 0.75rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  border: 1px solid transparent;
}

.badge-green {
  background: var(--green-bg);
  color: var(--green-fg);
  border-color: var(--green-bd);
}

.badge-yellow {
  background: var(--yellow-bg);
  color: var(--yellow-fg);
  border-color: var(--yellow-bd);
}

.badge-red {
  background: var(--red-bg);
  color: var(--red-fg);
  border-color: var(--red-bd);
}

.badge-na {
  background: var(--na-bg);
  color: var(--na-fg);
  border-color: var(--na-bd);
}

dl {
  display: grid;
  grid-template-columns: minmax(170px, 230px) 1fr;
  gap: 8px 16px;
  margin: 0;
}

dt {
  color: var(--muted);
  font-weight: 600;
}

dd {
  margin: 0;
  font-variant-numeric: tabular-nums;
}

.table-wrap {
  width: 100%;
  overflow-x: auto;
  margin: 10px 0;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.88rem;
  font-variant-numeric: tabular-nums;
}

th, td {
  padding: 8px 10px;
  border-bottom: 1px solid var(--border);
  text-align: left;
  white-space: nowrap;
}

th {
  background: var(--surface-alt);
  font-weight: 600;
  white-space: normal;
}

th:first-child,
td:first-child {
  min-width: 9rem;
}

.note, .explainer {
  color: var(--muted);
  font-size: 0.9rem;
}

ul {
  margin: 0;
  padding-left: 20px;
}

li {
  margin-bottom: 6px;
}

.dd-chart {
  width: 100%;
  height: auto;
  max-width: 100%;
  display: block;
  margin-top: 14px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
}

.grid {
  stroke: #e2e8f0;
  stroke-width: 1;
}

.axis-label {
  font-size: 11px;
  fill: #475569;
}

.bar-shuffled {
  fill: #3b82f6;
}

.bar-clustered {
  fill: #d97706;
}

.bar-label {
  font-size: 12px;
  font-weight: 600;
  fill: #0f172a;
}

.bar-cat {
  font-size: 11px;
  fill: #475569;
}

@media (max-width: 640px) {
  body {
    padding: 12px 10px;
  }
  header, section {
    padding: 14px 16px;
  }
  dl {
    grid-template-columns: 1fr;
    gap: 2px 0;
  }
  dd {
    margin-bottom: 8px;
  }
}

@media print {
  * {
    print-color-adjust: exact;
    -webkit-print-color-adjust: exact;
  }
  body {
    background: #ffffff;
    padding: 0;
  }
  header, section, .check, table {
    break-inside: avoid;
    page-break-inside: avoid;
  }
  .table-wrap {
    overflow-x: visible;
  }
}
""".strip()


def _to_float_or_none(x: Any) -> Optional[float]:
    if x is None or isinstance(x, bool):
        return None
    try:
        val = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(val):
        return None
    return val


def fmt_r(x: Any) -> str:
    """Format an R-multiple value with sign and 3 decimals."""
    val = _to_float_or_none(x)
    if val is None:
        return "n/a"
    if math.isinf(val):
        return "+∞" if val > 0.0 else "-∞"
    if round(val, 3) == 0.0:
        return "+0.000"
    return f"{val:+.3f}"


def fmt_pct(x: Any) -> str:
    """Format a fraction as a percentage with 1 decimal."""
    val = _to_float_or_none(x)
    if val is None or math.isinf(val):
        return "n/a"
    return f"{val * 100.0:.1f}%"


def fmt_pf(x: Any) -> str:
    """Format a profit factor with 2 decimals or infinity symbol."""
    val = _to_float_or_none(x)
    if val is None or (math.isinf(val) and val < 0.0):
        return "n/a"
    if math.isinf(val) and val > 0.0:
        return "∞"
    return f"{val:.2f}"


def fmt_money(x: Any) -> str:
    """Format a monetary amount with thousands separators and 2 decimals."""
    val = _to_float_or_none(x)
    if val is None or math.isinf(val):
        return "n/a"
    if round(val, 2) == 0.0:
        return "0.00"
    return f"{val:,.2f}"


def fmt_mult(x: Any) -> str:
    """Format a cost multiplier with 1 decimal and 'x' suffix."""
    val = _to_float_or_none(x)
    if val is None or (math.isinf(val) and val < 0.0):
        return "n/a"
    if math.isinf(val) and val > 0.0:
        return "∞"
    return f"{val:.1f}x"


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def _render_verdict_section(verdict_result: Dict[str, Any]) -> str:
    headline = str(verdict_result.get("headline", "NEEDS_ATTENTION"))
    counts = verdict_result.get("counts") or {}
    g = int(counts.get("green", 0))
    y = int(counts.get("yellow", 0))
    r = int(counts.get("red", 0))
    na = int(counts.get("na", 0))
    human_headline = _HEADLINE_TEXT.get(headline, headline)
    headline_cls = f"headline-{headline.lower()}"

    red_names: List[str] = []
    yellow_names: List[str] = []
    for chk in verdict_result.get("checks") or []:
        name = str(chk.get("name", ""))
        status = str(chk.get("status", ""))
        human = _CHECK_HUMAN_NAME.get(name, name)
        if status == "red":
            red_names.append(human)
        elif status == "yellow":
            yellow_names.append(human)

    takeaway_lines: List[str] = []
    if red_names:
        takeaway_lines.append(f'<p class="takeaways">Main concerns: {_esc(", ".join(red_names))}.</p>')
    if yellow_names:
        takeaway_lines.append(f'<p class="takeaways">Caveats: {_esc(", ".join(yellow_names))}.</p>')
    if not red_names and not yellow_names:
        takeaway_lines.append('<p class="takeaways">No concerns or caveats flagged.</p>')

    return (
        f'<section id="verdict"><h2>Verdict</h2>'
        f'<div class="headline {_esc(headline_cls)}" data-headline="{_esc(headline)}"><h2>{_esc(human_headline)}</h2></div>'
        f'<p class="counts">{g} pass, {y} caution, {r} fail, {na} n/a</p>'
        f'{"".join(takeaway_lines)}'
        f"</section>"
    )


def _render_checks_section(verdict_result: Dict[str, Any]) -> str:
    items: List[str] = []
    for chk in verdict_result.get("checks") or []:
        name = str(chk.get("name", ""))
        status = str(chk.get("status", "na"))
        msg = str(chk.get("message", ""))
        badge = _STATUS_BADGE.get(status, "N/A")
        human_name = _CHECK_HUMAN_NAME.get(name, name)
        items.append(
            f'<article class="check status-{_esc(status)}" data-check="{_esc(name)}" data-status="{_esc(status)}">'
            f'<span class="badge badge-{_esc(status)}">{_esc(badge)}</span>'
            f"<h3>{_esc(human_name)}</h3>"
            f"<p>{_esc(msg)}</p>"
            f"</article>"
        )
    return f'<section id="checks"><h2>Checks</h2>{"".join(items)}</section>'


def _render_key_numbers_section(card: Dict[str, Any]) -> str:
    first_exit = _esc(card.get("first_exit", ""))
    last_exit = _esc(card.get("last_exit", ""))
    n_trades = int(card.get("n_trades", 0))
    mean_r_str = fmt_r(card.get("mean_r"))

    edge = card.get("edge") or {}
    ci_str = f"{fmt_r(edge.get('lo'))} to {fmt_r(edge.get('hi'))} ({int(edge.get('n_months', 0))} months)"

    summary = card.get("summary") or {}
    streaks = card.get("streaks") or {}
    max_dd_r_val = _to_float_or_none(card.get("max_dd_r"))
    max_dd_r_str = "n/a" if (max_dd_r_val is None or math.isinf(max_dd_r_val)) else f"{max_dd_r_val:.1f} R"
    max_loss_streak = int(streaks.get("max_loss_streak", 0))

    pairs = [
        ("Period", f"{first_exit} to {last_exit}"),
        ("Trades", f"{n_trades:,}"),
        ("Mean R", _esc(mean_r_str)),
        ("90% CI", _esc(ci_str)),
        ("Win rate", _esc(fmt_pct(summary.get("win_rate")))),
        ("Profit factor", _esc(fmt_pf(summary.get("profit_factor")))),
        ("Net PnL", _esc(fmt_money(summary.get("net_pnl")))),
        ("Max drawdown (R)", _esc(max_dd_r_str)),
        ("Longest losing streak", _esc(f"{max_loss_streak} trades")),
    ]
    dl_html = "".join(f"<dt>{_esc(k)}</dt><dd>{v}</dd>" for k, v in pairs)
    return f'<section id="key-numbers"><h2>Key Numbers</h2><dl>{dl_html}</dl></section>'


def _render_fee_stress_section(card: Dict[str, Any]) -> str:
    stress_rows = card.get("fee_stress")
    if stress_rows is None:
        return '<section id="fee-stress"><h2>Fee Stress</h2><p>Fee stress unavailable</p></section>'

    body_rows: List[str] = []
    for row in stress_rows:
        m_cell = _esc(fmt_mult(row.get("multiplier")))
        r_cell = _esc(fmt_r(row.get("mean_r")))
        pnl_cell = _esc(fmt_money(row.get("net_pnl")))
        pf_cell = _esc(fmt_pf(row.get("profit_factor")))
        body_rows.append(
            f'<tr class="fee-row"><td>{m_cell}</td><td>{r_cell}</td><td>{pnl_cell}</td><td>{pf_cell}</td></tr>'
        )

    be_str = _esc(fmt_mult(card.get("breakeven_multiplier")))
    return (
        f'<section id="fee-stress"><h2>Fee Stress</h2>'
        f'<div class="table-wrap"><table>'
        f"<thead><tr><th>Fee multiplier</th><th>Mean R</th><th>Net PnL</th><th>Profit factor</th></tr></thead>"
        f'<tbody>{"".join(body_rows)}</tbody>'
        f"</table></div>"
        f"<p>Breakeven fee multiplier: {be_str}</p>"
        f'<p class="note">Fees only; slippage and funding are not stressed.</p>'
        f"</section>"
    )


def _render_yearly_section(card: Dict[str, Any]) -> str:
    rows_html: List[str] = []
    for row in card.get("yearly") or []:
        period_str = _esc(row.get("period", ""))
        n_str = _esc(int(row.get("n_trades", 0)))
        r_str = _esc(fmt_r(row.get("mean_r")))
        pnl_str = _esc(fmt_money(row.get("net_pnl")))
        rows_html.append(
            f'<tr class="year-row"><td>{period_str}</td><td>{n_str}</td><td>{r_str}</td><td>{pnl_str}</td></tr>'
        )
    return (
        f'<section id="yearly"><h2>Yearly Breakdown</h2>'
        f'<div class="table-wrap"><table>'
        f"<thead><tr><th>Year</th><th>Trades</th><th>Mean R</th><th>Net PnL</th></tr></thead>"
        f'<tbody>{"".join(rows_html)}</tbody>'
        f"</table></div></section>"
    )


def _threshold_header_label(key: str) -> str:
    pct_val = float(key) * 100.0
    return f"P(DD > {pct_val:g}%)"


def _compute_axis_max_pct(raw_vals: List[Optional[float]]) -> int:
    finite_vals = [
        min(max(v, 0.0), 1.0) * 100.0
        for v in raw_vals
        if v is not None and not math.isinf(v) and v > 0.0
    ]
    top_pct = max(finite_vals) if finite_vals else 0.0
    if top_pct <= 0.0:
        return 10
    rounded = int(math.ceil(top_pct / 10.0) * 10)
    return max(10, min(100, rounded))


def _render_dd_svg(shuffled: Dict[str, Any], clustered: Dict[str, Any]) -> str:
    vals = [
        ("Shuffled median", _to_float_or_none(shuffled.get("median_max_dd")), "bar-shuffled"),
        ("Shuffled 90th pct", _to_float_or_none(shuffled.get("p90_max_dd")), "bar-shuffled"),
        ("Clustered median", _to_float_or_none(clustered.get("median_max_dd")), "bar-clustered"),
        ("Clustered 90th pct", _to_float_or_none(clustered.get("p90_max_dd")), "bar-clustered"),
    ]

    axis_max_pct = _compute_axis_max_pct([v for _, v, _ in vals])
    axis_max_frac = axis_max_pct / 100.0

    plot_left = 64
    plot_right = 616
    chart_top = 34
    chart_bottom = 195
    max_bar_h = chart_bottom - chart_top
    n_bars = len(vals)
    col_width = (plot_right - plot_left) / n_bars
    bar_width = 56.0

    elements: List[str] = []

    for tick in range(0, axis_max_pct + 10, 10):
        frac = tick / float(axis_max_pct)
        y_tick = chart_bottom - frac * max_bar_h
        elements.append(
            f'<line class="grid" x1="{plot_left}" y1="{y_tick:.1f}" x2="{plot_right}" y2="{y_tick:.1f}"/>'
        )
        elements.append(
            f'<text class="axis-label" x="{plot_left - 8}" y="{y_tick + 4:.1f}" text-anchor="end">{_esc(f"{tick}%")}</text>'
        )

    for idx, (label, raw_val, cls_name) in enumerate(vals):
        x_center = plot_left + (idx + 0.5) * col_width
        x_bar = x_center - bar_width / 2.0

        if raw_val is None or math.isinf(raw_val) or raw_val <= 0.0:
            bar_h = 0.0
        else:
            capped = min(max(raw_val, 0.0), 1.0)
            ratio = min(capped / axis_max_frac, 1.0)
            bar_h = ratio * max_bar_h

        y_bar = chart_bottom - bar_h
        val_text = _esc(fmt_pct(raw_val))
        y_val_text = max(16.0, y_bar - 6.0)

        elements.append(
            f'<rect class="{cls_name}" x="{x_bar:.1f}" y="{y_bar:.1f}" width="{bar_width:.1f}" height="{bar_h:.1f}" rx="3"/>'
        )
        elements.append(
            f'<text class="bar-label" x="{x_center:.1f}" y="{y_val_text:.1f}" text-anchor="middle">{val_text}</text>'
        )
        elements.append(
            f'<text class="bar-cat" x="{x_center:.1f}" y="222" text-anchor="middle">{_esc(label)}</text>'
        )

    return (
        f'<svg class="dd-chart" role="img" aria-label="Maximum drawdown: shuffled vs clustered trades" '
        f'viewBox="0 0 640 260">{"".join(elements)}</svg>'
    )


def _render_drawdown_section(card: Dict[str, Any]) -> str:
    shuffled = card.get("simulation_shuffled") or {}
    clustered = card.get("simulation_clustered") or {}

    n_paths = int(clustered.get("n_paths", shuffled.get("n_paths", 0)))
    horizon = int(clustered.get("horizon", shuffled.get("horizon", 0)))
    rf_raw = clustered.get("risk_fraction", shuffled.get("risk_fraction", 0.0))
    rf_pct = float(rf_raw) * 100.0 if _to_float_or_none(rf_raw) is not None else 0.0
    block_size = int(clustered.get("block_size", 20))

    shuf_pe = shuffled.get("prob_exceed") or {}
    clus_pe = clustered.get("prob_exceed") or {}
    all_keys = sorted(set(shuf_pe.keys()) | set(clus_pe.keys()), key=lambda k: float(k))

    headers = ["Scenario", "Median max drawdown", "90th percentile"]
    headers.extend(_threshold_header_label(k) for k in all_keys)
    headers.append("P(end below start)")
    th_html = "".join(f"<th>{_esc(h)}</th>" for h in headers)

    def _sim_row(scenario_label: str, sim: Dict[str, Any]) -> str:
        pe = sim.get("prob_exceed") or {}
        cells = [
            _esc(scenario_label),
            _esc(fmt_pct(sim.get("median_max_dd"))),
            _esc(fmt_pct(sim.get("p90_max_dd"))),
        ]
        for k in all_keys:
            if k in pe:
                cells.append(_esc(fmt_pct(pe.get(k))))
            else:
                cells.append("n/a")
        cells.append(_esc(fmt_pct(sim.get("prob_end_below_start"))))
        return f'<tr>{"".join(f"<td>{c}</td>" for c in cells)}</tr>'

    row1 = _sim_row("Shuffled trades", shuffled)
    row2 = _sim_row(f"Clustered losses (block {block_size})", clustered)
    svg_html = _render_dd_svg(shuffled, clustered)

    return (
        f'<section id="drawdown"><h2>Drawdown Simulation</h2>'
        f"<p>{_esc(f'{n_paths:,}')} simulated paths over {_esc(f'{horizon:,}')} trades</p>"
        f"<p>Risk per trade: {_esc(f'{rf_pct:.1f}')}% of equity</p>"
        f'<div class="table-wrap"><table>'
        f"<thead><tr>{th_html}</tr></thead>"
        f"<tbody>{row1}{row2}</tbody>"
        f"</table></div>"
        f"{svg_html}"
        f'<p class="explainer">Shuffled trades randomly mix trade order; clustered losses keep losing streaks together in blocks. '
        f"Bars show the worst drawdown in a typical simulated history (median) and in a bad one (90th percentile); "
        f"assumes risk per trade compounds on current equity.</p>"
        f"</section>"
    )


def _render_concentration_section(card: Dict[str, Any]) -> str:
    conc = card.get("concentration") or {}
    if conc.get("applicable") is not True:
        return (
            '<section id="concentration"><h2>Symbol Concentration</h2>'
            "<p>Not applicable: fewer than 2 symbols.</p></section>"
        )

    top_sym = _esc(conc.get("top_symbol", ""))
    n_syms = int(conc.get("n_symbols", 0))
    share_val = _to_float_or_none(conc.get("top_share"))

    if share_val is None or math.isinf(share_val):
        body = f"<p>Top symbol: {top_sym} (share n/a, {n_syms} symbols)</p>"
    else:
        share_str = _esc(fmt_pct(share_val))
        body = f"<p>Top symbol: {top_sym} ({share_str} of total R, {n_syms} symbols)</p>"

    return f'<section id="concentration"><h2>Symbol Concentration</h2>{body}</section>'


def _render_methodology_section(card: Dict[str, Any]) -> str:
    f_inc = card.get("funding_included")
    if f_inc is True:
        funding_line = "Funding included: yes"
    elif f_inc is False:
        funding_line = "Funding included: no"
    else:
        funding_line = "Funding included: not declared"

    bullets = [
        "Fee stress scales trading fees only; slippage and funding are not stressed.",
        "Drawdown simulation resamples historical R-multiples and is not a forecast.",
        "The equity curve is realized-PnL only (no mark-to-market of open trades).",
        "The 90% confidence interval uses a monthly cluster bootstrap.",
        "This audit evaluates the supplied trade log only; it cannot detect overfitting or look-ahead bias in how the strategy was designed.",
        funding_line,
    ]
    lis = "".join(f"<li>{_esc(b)}</li>" for b in bullets)
    return f'<section id="methodology"><h2>Methodology</h2><ul>{lis}</ul></section>'


def _render_disclaimer_section() -> str:
    return (
        '<section id="disclaimer"><h2>Disclaimer</h2>'
        "<p>This report is not financial advice.</p>"
        "<p>It describes historical trade data only and does not predict future results.</p>"
        "</section>"
    )


def render_report(
    card: Dict[str, Any],
    verdict_result: Optional[Dict[str, Any]] = None,
    title: str = "Strategy Audit Report",
    client_label: Optional[str] = None,
    generated_on: Optional[str] = None,
) -> str:
    """Render a complete standalone HTML audit report string from a scorecard."""
    v_res = verdict(card) if verdict_result is None else verdict_result

    esc_title = _esc(title)
    header_parts = [f"<h1>{esc_title}</h1>"]
    if client_label is not None:
        header_parts.append(f'<p class="meta-line">Prepared for: {_esc(client_label)}</p>')
    if generated_on is not None:
        header_parts.append(f'<p class="meta-line">Generated: {_esc(generated_on)}</p>')

    renderers = {
        "verdict": lambda: _render_verdict_section(v_res),
        "checks": lambda: _render_checks_section(v_res),
        "key-numbers": lambda: _render_key_numbers_section(card),
        "fee-stress": lambda: _render_fee_stress_section(card),
        "yearly": lambda: _render_yearly_section(card),
        "drawdown": lambda: _render_drawdown_section(card),
        "concentration": lambda: _render_concentration_section(card),
        "methodology": lambda: _render_methodology_section(card),
        "disclaimer": lambda: _render_disclaimer_section(),
    }

    sections_html = "".join(renderers[sid]() for sid in _SECTION_ORDER)

    return (
        f"<!DOCTYPE html>"
        f'<html lang="en">'
        f"<head>"
        f'<meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc_title}</title>"
        f"<style>{_CSS}</style>"
        f"</head>"
        f"<body><main>"
        f"<header>{''.join(header_parts)}</header>"
        f"{sections_html}"
        f"</main></body></html>"
    )


def write_report(
    path: PathLike,
    card: Dict[str, Any],
    verdict_result: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Path:
    """Render an HTML audit report and write it to disk as UTF-8."""
    out_path = Path(path)
    if out_path.suffix.lower() != ".html":
        raise ValueError(f"report output path must have a .html suffix, got {out_path!r}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    html_str = render_report(card, verdict_result=verdict_result, **kwargs)
    out_path.write_text(html_str, encoding="utf-8")
    return out_path


def build_markdown_report(
    df: Any,
    metrics_bundle: Dict[str, Any],
    title: str = "Strategy Audit Report",
) -> str:
    """Build a concise offline Markdown report from audit metric outputs."""
    bundle = metrics_bundle if isinstance(metrics_bundle, dict) else {}

    summary = bundle.get("summary") or bundle.get("summarize") or {}
    if not isinstance(summary, dict):
        summary = {}

    expectancy = summary.get(
        "expectancy",
        summary.get("expectancy_r", summary.get("avg_r", 0.0)),
    )
    net_pnl = summary.get("net_pnl", 0.0)
    win_rate = summary.get("win_rate", 0.0)
    n_trades = summary.get("n_trades", len(df) if df is not None else 0)

    concentration = bundle.get("concentration") or {}
    if not isinstance(concentration, dict):
        concentration = {}

    quarterly = bundle.get("quarterly_consistency")
    if quarterly is None:
        quarterly = bundle.get("quarterly")
    if hasattr(quarterly, "to_dict"):
        quarterly = quarterly.to_dict("records")
    elif not isinstance(quarterly, list):
        quarterly = []

    cost_stress = bundle.get("cost_stress")
    has_cost_stress = cost_stress is not None
    if hasattr(cost_stress, "to_dict"):
        cost_stress = cost_stress.to_dict("records")
    elif not isinstance(cost_stress, list):
        cost_stress = []

    bootstrap = bundle.get("bootstrap_ci")
    if bootstrap is None:
        bootstrap = bundle.get("edge_ci")

    lines = [
        f"# {title}",
        "",
        "## Synthetic / Sample Dependency",
        "",
        "This report is generated from the supplied CSV only. If the CSV is the "
        "provided synthetic Indian-style sample, it is sample-dependent demo data "
        "and does not represent a real account or live trading record.",
        "",
        "## Expectancy",
        "",
        f"- Trades: {n_trades}",
        f"- Net PnL: {float(net_pnl):.6g}",
        f"- Win rate: {float(win_rate):.2%}",
        f"- Expectancy: {float(expectancy):.6g}",
        "",
        "## Concentration",
        "",
    ]
    if concentration:
        top_symbol = concentration.get("top_symbol", "N/A")
        top_share = concentration.get("top_share")
        applicable = concentration.get("applicable")
        lines.append(f"- Top symbol: {top_symbol}")
        if top_share is not None:
            try:
                lines.append(f"- Top-symbol share: {float(top_share):.2%}")
            except (TypeError, ValueError):
                lines.append("- Top-symbol share: unavailable")
        lines.append(f"- Applicable: {'yes' if applicable else 'no'}")
    else:
        lines.append("- Concentration data unavailable.")

    lines.extend(["", "## Quarterly Consistency", ""])
    if quarterly:
        lines.extend([
            "| Quarter | Trades | Mean R | Net PnL |",
            "|---|---:|---:|---:|",
        ])
        for row in quarterly:
            if not isinstance(row, dict):
                continue
            lines.append(
                "| {period} | {n_trades} | {mean_r:.6g} | {net_pnl:.6g} |".format(
                    period=row.get("period", "N/A"),
                    n_trades=row.get("n_trades", 0),
                    mean_r=float(row.get("mean_r", 0.0)),
                    net_pnl=float(row.get("net_pnl", 0.0)),
                )
            )
    else:
        lines.append("- Quarterly consistency data unavailable.")

    lines.extend(["", "## Cost Stress", ""])
    if cost_stress:
        lines.append(
            "Stressed PnL = baseline net PnL - (multiplier - 1) x baseline costs; "
            "R = stressed PnL / risk_money. R-denominated costs are converted "
            "using risk_money."
        )
        lines.append("")
        lines.extend([
            "| Multiplier | Mean R | Net PnL | Profit Factor |",
            "|---|---:|---:|---:|",
        ])
        for row in cost_stress:
            if not isinstance(row, dict):
                continue
            lines.append(
                "| {multiplier:g} | {mean_r:.6g} | {net_pnl:.6g} | {profit_factor:.6g} |".format(
                    multiplier=float(row.get("multiplier", 0.0)),
                    mean_r=float(row.get("mean_r", 0.0)),
                    net_pnl=float(row.get("net_pnl", 0.0)),
                    profit_factor=float(row.get("profit_factor", 0.0)),
                )
            )
    elif not has_cost_stress:
        lines.append(
            "- Not calculated: no non-zero baseline costs were supplied. Provide "
            "fees/slippage/cost columns, cost_r/slippage_r, or --extra-cost-r."
        )
    else:
        lines.append("- Cost stress data unavailable.")

    lines.extend(["", "## Bootstrap CI", ""])
    if isinstance(bootstrap, dict) and bootstrap:
        lo = bootstrap.get("lo")
        hi = bootstrap.get("hi")
        n_months = bootstrap.get("n_months")
        reliable = bootstrap.get("reliable")
        if lo is not None and hi is not None:
            lines.append(f"- 90% CI: {float(lo):.6g} to {float(hi):.6g}")
        if n_months is not None:
            lines.append(f"- Months: {n_months}")
        if reliable is not None:
            lines.append(f"- Reliable: {'yes' if reliable else 'no'}")
    else:
        lines.append("- Bootstrap confidence interval not present.")

    lines.extend([
        "",
        "## Disclaimer",
        "",
        "**NOT financial advice.** This synthetic or sample-dependent audit is "
        "for informational and software-validation purposes only.",
        "",
    ])
    return "\n".join(lines)