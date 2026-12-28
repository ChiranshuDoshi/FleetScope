"""Static fleet-health page, built from the warehouse views that Looker reads.

It lets the project be looked at without a Looker instance. The LookML in
lookml/ is the real dashboard definition.
"""

from html import escape
from pathlib import Path

import pandas as pd

from .constants import JOINTS
from .warehouse import is_live, query

MODES = [
    ("motor_overheat", "Motor overheat", "overheat_failures"),
    ("encoder_dropout", "Encoder dropout", "dropout_failures"),
    ("controller_instability", "Controller instability", "instability_failures"),
]
LABEL = {key: label for key, label, _ in MODES}

STYLE = """
:root{color-scheme:light;--bg:#f7f7f7;--card:#fff;--ink:#191919;--muted:#666;--line:#e4e4e4;
--s1:#257de0;--s2:#f47230;--s3:#00b894}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#111;--card:#191919;--ink:#efefef;
--muted:#9c9c9c;--line:#333;--s1:#338ced;--s2:#e76624;--s3:#00a888}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:14px/1.45 system-ui,sans-serif}main{max-width:1080px;margin:auto;padding:28px 20px}
h1{font-size:22px;margin:0}h2{font-size:15px;margin:0 0 12px}.sub{color:var(--muted);margin:4px 0 20px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px;
margin-bottom:16px;overflow-x:auto}.tiles .card{margin:0 0 16px}
.num{font-size:26px;font-weight:600}.muted{color:var(--muted)}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:16px}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 10px 6px 0;
border-bottom:1px solid var(--line);white-space:nowrap}th{color:var(--muted);font-weight:500}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.key{display:inline-block;width:10px;height:10px;border-radius:2px;margin:0 6px 0 14px}
.key:first-child{margin-left:0}svg text{fill:var(--muted);font-size:12px}svg rect:hover{opacity:.8}
"""


def _table(frame: pd.DataFrame, numeric: set[str]) -> str:
    def cells(tag, values):
        return "".join(
            f"<{tag}{' class=n' if c in numeric else ''}>{escape(str(v))}</{tag}>"
            for c, v in zip(frame.columns, values, strict=True)
        )

    body = "".join(f"<tr>{cells('td', row)}</tr>" for row in frame.itertuples(index=False))
    head = f"<thead><tr>{cells('th', frame.columns)}</tr></thead>"
    return f"<table>{head}<tbody>{body}</tbody></table>"


def _stacked_bars(rows: list[tuple[str, list[int]]]) -> str:
    """Vertical stacks, one per row: (label, count per mode)."""
    width, height, base = 1000, 230, 200
    top = max(max(sum(v) for _, v in rows), 1)
    step = width / len(rows)
    bar = min(step * 0.55, 44)
    parts = [f'<line x1="0" x2="{width}" y1="{base}" y2="{base}" stroke="var(--line)"/>']
    for i, (label, values) in enumerate(rows):
        x, y = i * step + (step - bar) / 2, base
        for m, value in enumerate(values):
            if value:
                h = value / top * (base - 24)
                y -= h
                tip = f"{label}: {value} {MODES[m][1].lower()}"
                parts.append(
                    f'<rect x="{x:.1f}" y="{y + 1:.1f}" width="{bar:.1f}" '
                    f'height="{max(h - 2, 1):.1f}" rx="2" fill="var(--s{m + 1})">'
                    f"<title>{escape(tip)}</title></rect>"
                )
        middle = x + bar / 2
        parts.append(
            f'<text x="{middle:.1f}" y="{y - 6:.1f}" text-anchor="middle">{sum(values)}</text>'
        )
        parts.append(f'<text x="{middle:.1f}" y="{base + 18}" text-anchor="middle">{label}</text>')
    legend = "".join(
        f'<span class="key" style="background:var(--s{i + 1})"></span>{label}'
        for i, (_, label, _) in enumerate(MODES)
    )
    svg = f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">{"".join(parts)}</svg>'
    return f'<div class="muted">{legend}</div>{svg}'


def render(connection) -> str:
    fleet = query(connection, "SELECT * FROM V_FLEET_HEALTH ORDER BY robot_id")
    daily = query(
        connection,
        "SELECT DATE_TRUNC('day', failed_at) AS day, mode, COUNT(*) AS n "
        "FROM V_FAILURES GROUP BY 1, 2 ORDER BY 1",
    )
    issues = query(connection, "SELECT * FROM V_DATA_QUALITY ORDER BY issues DESC")
    quality = query(connection, "SELECT * FROM V_DETECTION_QUALITY ORDER BY mode")
    recent = query(connection, "SELECT * FROM V_FAILURES ORDER BY failed_at DESC LIMIT 15")
    tickets = int(query(connection, "SELECT COUNT(*) AS n FROM JIRA_TICKETS").n[0])

    runs, failed = int(fleet.runs.sum()), int(fleet.failed_runs.sum())
    counts = quality[["alarms", "correct_alarms", "injected", "detected"]].sum().astype(int)
    tiles = [
        ("Robots", len(fleet)),
        ("Runs", runs),
        ("Runs without a failure", f"{1 - failed / runs:.0%}"),
        ("Jira tickets sent", tickets),
        ("Precision", f"{counts.correct_alarms / max(counts.alarms, 1):.1%}"),
        ("Recall", f"{counts.detected / max(counts.injected, 1):.1%}"),
    ]
    per_robot = [
        (r.robot_id, [int(getattr(r, column)) for _, _, column in MODES])
        for r in fleet.itertuples()
    ]
    daily["day"] = pd.to_datetime(daily["day"]).dt.strftime("%Y-%m-%d")
    pivot = daily.pivot(index="day", columns="mode", values="n").fillna(0)
    pivot = pivot.reindex(columns=[k for k, _, _ in MODES], fill_value=0)
    per_day = [
        (day[5:], [int(v) for v in row]) for day, row in zip(pivot.index, pivot.values, strict=True)
    ]

    detection = pd.DataFrame(
        {
            "Failure mode": quality["mode"].map(LABEL),
            "Injected": quality.injected.astype(int),
            "Found": quality.detected.astype(int),
            "Alarms": quality.alarms.astype(int),
            "Precision": quality.alarm_precision.astype(float).map("{:.0%}".format),
            "Recall": quality.fault_recall.astype(float).map("{:.0%}".format),
        }
    )
    defects = pd.DataFrame(
        {
            "Check": issues.check_name.str.replace("_", " "),
            "Column": issues.column_name,
            "Issues": issues.issues.astype(int),
            "Runs": issues.runs.astype(int),
        }
    )
    latest = pd.DataFrame(
        {
            "Time (UTC)": pd.to_datetime(recent.failed_at).dt.strftime("%Y-%m-%d %H:%M:%S"),
            "Run": recent.run_id,
            "Joint": recent.joint.astype(int).map(lambda j: JOINTS[j].replace("_", " ")),
            "Failure mode": recent["mode"].map(LABEL),
            "Detector": recent.detector,
            "Confidence": recent.confidence.astype(float).map("{:.2f}".format),
        }
    )
    source = "Snowflake" if is_live() else "local Snowflake emulator"
    tile_html = "".join(
        f'<div class="card"><div class="muted">{k}</div><div class="num">{v}</div></div>'
        for k, v in tiles
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>FleetScope fleet health</title>
<style>{STYLE}</style></head><body><main><h1>Fleet health</h1>
<p class="sub">Simulated robots. Source: {source}. Precision and recall use the evaluation runs only.</p>
<div class="tiles">{tile_html}</div>
<div class="card"><h2>Failures by robot</h2>{_stacked_bars(per_robot)}</div>
<div class="card"><h2>Failures by day</h2>{_stacked_bars(per_day)}</div>
<div class="two"><div class="card"><h2>Detection against injected faults</h2>
{_table(detection, {"Injected", "Found", "Alarms", "Precision", "Recall"})}</div>
<div class="card"><h2>Data-quality issues</h2>{_table(defects, {"Issues", "Runs"})}</div></div>
<div class="card"><h2>Latest failures</h2>{_table(latest, {"Confidence"})}</div>
</main></body></html>"""


def write(connection, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(connection))
    return out
