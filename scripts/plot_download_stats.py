#!/usr/bin/env python3
"""Turn collected MAVLab download statistics into charts and a dashboard.

Reads docs/downloads/data/{latest.json,snapshots.jsonl,releases.csv,traffic.csv}
(written by scripts/download_stats.py) and writes:
  * docs/downloads/charts/*.png and *.svg
  * docs/downloads/index.html — standalone dashboard (charts embedded)

Honesty constraints baked into every chart:
  * GitHub `download_count` is cumulative per asset with no timestamps, so
    per-release bars show totals *as of collection*, and the cumulative
    chart attributes each release's current total to its publish date
    (a lower bound on the true curve, labelled as such).
  * Traffic is GitHub's retained 14-day window, preserved daily in
    traffic.csv; early history simply starts when tracking began.
  * Zenodo (paper PDF) and GitHub (app assets) count different things and
    are never summed into one number on the dashboard KPIs.
"""
import argparse
import base64
import csv
import html
import json
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Dark palette: chart surfaces match the dashboard cards (#111827) so PNGs
# blend into the page in both the T3 dark preview and standalone viewing.
BG = "#111827"
FG = "#e5e7eb"
GRID = "#2b3a52"
SPINE = "#42597a"
TEAL = "#2dd4bf"
AMBER = "#fbbf24"
SLATE = "#a8b6c8"
LIGHT = "#7d8aa0"
ZENODO_BLUE = "#60a5fa"


def load_inputs(data_dir):
    latest = json.loads((data_dir / "latest.json").read_text())
    snapshots = [json.loads(line) for line in
                 (data_dir / "snapshots.jsonl").read_text().splitlines() if line.strip()]
    releases = list(csv.DictReader((data_dir / "releases.csv").open()))
    traffic = list(csv.DictReader((data_dir / "traffic.csv").open()))
    return latest, snapshots, releases, traffic


def org_section(latest):
    return latest["sources"]["github_org"]


def per_release_rows(latest):
    """Chronological per-tag APK/AAB totals from the org repo."""
    rows = org_section(latest)["summary"]["per_release"]
    return sorted(rows, key=lambda row: row["published_at"] or "")


def collected_date(latest):
    return datetime.strptime(latest["collected_at"], "%Y-%m-%dT%H:%M:%SZ").date()


def published_date(row):
    return datetime.strptime(row["published_at"], "%Y-%m-%dT%H:%M:%SZ").date()


def channel_totals(latest):
    """Headline numbers, each labelled with exactly what it counts."""
    org = org_section(latest)
    totals = org["summary"]["totals"]
    zenodo = latest["sources"].get("zenodo") or {}
    traffic = org.get("traffic") or {}
    meta = org.get("meta") or {}
    return {
        "apk": totals["APK"], "aab": totals["AAB"], "total": totals["total"],
        "releases": len(org["summary"]["per_release"]),
        "zenodo_downloads": zenodo.get("downloads"),
        "zenodo_unique_downloads": zenodo.get("unique_downloads"),
        "zenodo_views": zenodo.get("views"),
        "zenodo_unique_views": zenodo.get("unique_views"),
        "stars": meta.get("stars"), "forks": meta.get("forks"),
        "clones_14d": traffic.get("clones_total_14d"),
        "clones_uniques_14d": traffic.get("clones_uniques_14d"),
        "views_14d": traffic.get("views_total_14d"),
        "views_uniques_14d": traffic.get("views_uniques_14d"),
    }


def setup_matplotlib():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "axes.edgecolor": SPINE,
        "axes.labelcolor": "#cbd5e1", "xtick.color": "#cbd5e1", "ytick.color": "#cbd5e1",
        "text.color": FG, "figure.facecolor": BG, "axes.facecolor": BG,
        "savefig.facecolor": BG,
    })
    return plt


def finish(fig, plt, charts_dir, name, title, subtitle=""):
    fig.text(0.02, 0.97, title, fontsize=14, fontweight="bold", va="top")
    if subtitle:
        fig.text(0.02, 0.925, subtitle, fontsize=10, color=SLATE, va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.88))
    paths = []
    for suffix in ("png", "svg"):
        path = charts_dir / f"{name}.{suffix}"
        fig.savefig(path, dpi=200, format=suffix)
        paths.append(path)
    plt.close(fig)
    return paths


def style_ax(ax, plt):
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def chart_by_release(plt, rows, charts_dir):
    fig, ax = plt.subplots(figsize=(10, 5.2))
    labels = [f"{row['tag']}\n{published_date(row).isoformat()}" for row in rows]
    x = range(len(rows))
    ax.bar(x, [row["APK"] for row in rows], label="APK (direct install)", color=TEAL)
    ax.bar(x, [row["AAB"] for row in rows], bottom=[row["APK"] for row in rows],
           label="AAB (store bundle)", color=AMBER)
    for i, row in enumerate(rows):
        ax.text(i, row["total"] + max(1, row["total"] * 0.02), str(row["total"]),
                ha="center", fontsize=10, fontweight="bold")
    ax.set_xticks(list(x), labels)
    ax.set_ylabel("Downloads (cumulative per asset, as of collection)")
    ax.legend(frameon=False)
    style_ax(ax, plt)
    return finish(fig, plt, charts_dir, "downloads_by_release",
                  "Downloads by release — APK vs AAB",
                  "GitHub release assets, Labs-Ascend/MAVLab. Totals are cumulative counters.")


def chart_cumulative(plt, rows, charts_dir):
    fig, ax = plt.subplots(figsize=(10, 5.2))
    dates = [published_date(row) for row in rows]
    cumulative, running = [], 0
    for row in rows:
        running += row["total"]
        cumulative.append(running)
    ax.step(dates, cumulative, where="post", color=TEAL, linewidth=2.5)
    ax.fill_between(dates, cumulative, step="post", color=TEAL, alpha=0.12)
    for day, value, row in zip(dates, cumulative, rows):
        ax.plot([day], [value], marker="o", color=TEAL)
        ax.annotate(f"{row['tag']}: {value}", (day, value), textcoords="offset points",
                    xytext=(0, 10), ha="center", fontsize=9, fontweight="bold")
    ax.set_ylabel("Cumulative downloads (all release assets)")
    style_ax(ax, plt)
    return finish(fig, plt, charts_dir, "cumulative_downloads",
                  "Cumulative release downloads over time",
                  "Each release's current total attributed to its publish date — true curve is at or above this.")


def chart_velocity(plt, rows, as_of, charts_dir):
    fig, ax = plt.subplots(figsize=(10, 5.2))
    days = [max(1, (as_of - published_date(row)).days) for row in rows]
    velocity = [row["total"] / span for row, span in zip(rows, days)]
    colors = [TEAL if i == len(rows) - 1 else LIGHT for i in range(len(rows))]
    bars = ax.bar(range(len(rows)), velocity, color=colors)
    labels = [f"{row['tag']}\n{span}d" for row, span in zip(rows, days)]
    ax.set_xticks(range(len(rows)), labels)
    for bar, value, row in zip(bars, velocity, rows):
        ax.text(bar.get_x() + bar.get_width() / 2, value * 1.05,
                f"{value:.2f}/d\n({row['total']})", ha="center", fontsize=9)
    ax.set_ylabel("Downloads per day since publish")
    style_ax(ax, plt)
    return finish(fig, plt, charts_dir, "download_velocity",
                  "Download velocity by release",
                  "Total downloads divided by days since publication, as of collection. Newest release highlighted.")


def chart_share(plt, totals, charts_dir):
    fig, ax = plt.subplots(figsize=(5.5, 5.2))
    ax.pie([totals["apk"], totals["aab"]], colors=[TEAL, AMBER],
           startangle=90, counterclock=False,
           wedgeprops={"width": 0.42, "edgecolor": BG, "linewidth": 2},
           autopct=lambda pct: f"{pct:.0f}%", pctdistance=0.79,
           textprops={"fontsize": 12, "fontweight": "bold", "color": BG})
    ax.legend([f"APK — {totals['apk']} downloads", f"AAB — {totals['aab']} downloads"],
              loc="center", bbox_to_anchor=(0.5, -0.08), frameon=False)
    return finish(fig, plt, charts_dir, "apk_aab_share",
                  "APK vs AAB share (all releases)",
                  "APK is the direct-install channel; AAB is for store upload.")


def chart_traffic(plt, traffic_rows, charts_dir):
    rows = [row for row in traffic_rows if row["views"] != "" or row["clones"] != ""]
    if not rows:
        return []
    fig, ax = plt.subplots(figsize=(10, 5.2))
    dates = [date.fromisoformat(row["date"]) for row in rows]
    x = list(range(len(dates)))
    width = 0.38
    views = [int(row["views"] or 0) for row in rows]
    clones = [int(row["clones"] or 0) for row in rows]
    ax.bar([pos - width / 2 for pos in x], views, width=width, color=TEAL, label="Repo page views")
    ax.bar([pos + width / 2 for pos in x], clones, width=width, color=AMBER, label="Git clones")
    spike = max(range(len(dates)), key=lambda i: clones[i])
    if clones[spike] >= 20:
        ax.annotate(f"{clones[spike]} clones — spike, unexplained\n(see README)",
                    (spike + width / 2, clones[spike]), textcoords="offset points",
                    xytext=(0, 10), ha="center", fontsize=9, fontweight="bold")
    ax.set_ylabel("Per day")
    ax.set_xticks(x, [d.strftime("%b %d") for d in dates], rotation=45, ha="right")
    ax.set_xlim(-0.6, len(dates) - 0.4)
    ax.legend(frameon=False)
    style_ax(ax, plt)
    return finish(fig, plt, charts_dir, "traffic_daily",
                  "Repository traffic — views and clones per day",
                  "GitHub retains 14 days; preserved daily in traffic.csv since tracking began.")


def chart_referrers(plt, traffic, charts_dir):
    referrers = sorted(traffic.get("referrers") or [], key=lambda item: item["count"])
    if not referrers:
        return []
    fig, ax = plt.subplots(figsize=(8, max(3.2, 0.8 * len(referrers) + 1.2)))
    ax.barh([item["referrer"] for item in referrers], [item["count"] for item in referrers],
            color=ZENODO_BLUE)
    for i, item in enumerate(referrers):
        ax.text(item["count"] + 0.4, i, str(item["count"]), va="center", fontweight="bold")
    ax.set_xlabel("Views (14-day window)")
    style_ax(ax, plt)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.grid(axis="y", visible=False)
    return finish(fig, plt, charts_dir, "traffic_referrers",
                  "Top referrers to the repository (14 days)",
                  "Where visitors discovered MAVLab.")


def chart_channels(plt, totals, charts_dir):
    fig, ax = plt.subplots(figsize=(10, 5.2))
    items = [
        ("GitHub release assets\n(APK+AAB, all time)", totals["total"], TEAL),
        ("GitHub clones\n(last 14 days only)", totals["clones_14d"] or 0, AMBER),
        ("Zenodo paper downloads\n(PDF, all time)", totals["zenodo_downloads"] or 0, ZENODO_BLUE),
        ("Zenodo paper views\n(all time)", totals["zenodo_views"] or 0, LIGHT),
    ]
    bars = ax.bar(range(len(items)), [value for _, value, _ in items],
                  color=[color for _, _, color in items])
    ax.set_xticks(range(len(items)), [label for label, _, _ in items])
    for bar, (_, value, _) in zip(bars, items):
        ax.text(bar.get_x() + bar.get_width() / 2, value * 1.02, f"{value:,}",
                ha="center", fontsize=12, fontweight="bold")
    ax.set_ylabel("Count (windows differ — see labels)")
    style_ax(ax, plt)
    return finish(fig, plt, charts_dir, "channels_at_a_glance",
                  "All channels at a glance",
                  "Different things are counted differently: never sum these bars into one \"downloads\" number.")


def embed_png(path):
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def fmt(value):
    return "—" if value is None else f"{value:,}"


def render_dashboard(latest, totals, rows, chart_paths, out_path):
    as_of = latest["collected_at"]
    release_table = "\n".join(
        "<tr><td>{tag}</td><td>{published}</td><td>{apk}</td><td>{aab}</td>"
        "<td><strong>{total}</strong></td></tr>".format(
            tag=html.escape(row["tag"]), published=html.escape(row["published_at"][:10]),
            apk=fmt(row["APK"]), aab=fmt(row["AAB"]), total=fmt(row["total"]))
        for row in rows)
    figures = "\n".join(
        f'<figure><img alt="{html.escape(path.stem.replace(chr(95), chr(32)))}" '
        f'src="{embed_png(path)}"></figure>'
        for path in chart_paths if path.suffix == ".png")
    mirror = latest["sources"].get("github_mirror") or {}
    mirror_count = len(mirror.get("releases", []))
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MAVLab downloads</title>
<style>
:root {{ color-scheme: dark; }}
body {{ font-family: var(--font-sans, system-ui, sans-serif); margin: 0; background: var(--background, #0b1120); color: var(--foreground, #e5e7eb); }}
main {{ max-width: 1080px; margin: 0 auto; padding: 1.25rem 12px 2rem; }}
.panel {{ background: var(--card, #111827); border: 1px solid var(--border, #263244); border-left: 4px solid #2dd4bf; border-radius: var(--radius, 16px); padding: 20px 22px; margin-bottom: 1.25rem; }}
header h1 {{ margin: 0 0 .35rem; font-size: 1.6rem; color: var(--foreground, #f8fafc); }}
header p {{ margin: 0; color: var(--muted-foreground, #94a3b8); line-height: 1.55; }}
.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; }}
.kpi {{ background: var(--card, #111827); border: 1px solid var(--border, #263244); border-top: 3px solid #2dd4bf; border-radius: var(--radius, 16px); padding: 16px; }}
.kpi .value {{ font-size: 2rem; font-weight: 750; letter-spacing: -.02em; color: var(--foreground, #f8fafc); }}
.kpi .label {{ color: var(--muted-foreground, #94a3b8); font-size: .9rem; line-height: 1.45; margin-top: .15rem; }}
figure {{ background: var(--card, #111827); border: 1px solid var(--border, #263244); border-radius: var(--radius, 16px); padding: 16px; margin: 1.25rem 0; }}
figure img {{ width: 100%; height: auto; display: block; border-radius: 8px; }}
h2 {{ color: var(--foreground, #f8fafc); margin: 1.75rem 0 .75rem; }}
table {{ width: 100%; border-collapse: collapse; background: var(--card, #111827); border: 1px solid var(--border, #263244); border-radius: var(--radius, 16px); overflow: hidden; }}
th, td {{ padding: .65rem .85rem; border-bottom: 1px solid var(--border, #263244); text-align: right; }}
th {{ color: var(--muted-foreground, #94a3b8); font-size: .82rem; text-transform: uppercase; letter-spacing: .05em; }}
tbody tr:last-child td {{ border-bottom: none; }}
th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) {{ text-align: left; }}
.caveats {{ background: var(--warning-surface, #3b2a0a); border: 1px solid var(--warning, #d97706); border-radius: var(--radius, 16px); padding: 6px 22px 16px; margin-top: 1.5rem; line-height: 1.55; }}
.caveats h2 {{ margin-top: 1rem; }}
code {{ background: var(--code-background, #1e293b); color: var(--foreground, #e2e8f0); padding: .1rem .35rem; border-radius: 6px; font-family: var(--font-mono, ui-monospace, monospace); font-size: .92em; }}
.meta {{ color: var(--muted-foreground, #94a3b8); line-height: 1.55; }}
</style></head><body>
<main><header class="panel"><h1>MAVLab downloads</h1>
<p>Every release, mirror, paper and traffic signal in one place. Snapshot: {html.escape(as_of)} (UTC). Generated by <code>scripts/plot_download_stats.py</code> from <code>docs/downloads/data/</code>.</p></header>
<section class="kpis">
<div class="kpi" style="border-top-color:#2dd4bf"><div class="value">{fmt(totals['total'])}</div><div class="label">GitHub release downloads, all versions (APK + AAB)</div></div>
<div class="kpi" style="border-top-color:#2dd4bf"><div class="value">{fmt(totals['apk'])}</div><div class="label">APK downloads — direct install</div></div>
<div class="kpi" style="border-top-color:#fbbf24"><div class="value">{fmt(totals['aab'])}</div><div class="label">AAB downloads — store bundle</div></div>
<div class="kpi" style="border-top-color:#60a5fa"><div class="value">{fmt(totals['zenodo_downloads'])}</div><div class="label">Zenodo paper downloads ({fmt(totals['zenodo_unique_downloads'])} unique)</div></div>
<div class="kpi" style="border-top-color:#fbbf24"><div class="value">{fmt(totals['clones_14d'])}</div><div class="label">Git clones, last 14 days ({fmt(totals['clones_uniques_14d'])} unique)</div></div>
<div class="kpi" style="border-top-color:#2dd4bf"><div class="value">{fmt(totals['views_14d'])}</div><div class="label">Repo page views, last 14 days ({fmt(totals['views_uniques_14d'])} unique)</div></div>
<div class="kpi" style="border-top-color:#60a5fa"><div class="value">{fmt(totals['stars'])}</div><div class="label">GitHub stars ({fmt(totals['forks'])} forks)</div></div>
<div class="kpi" style="border-top-color:#94a3b8"><div class="value">{mirror_count}</div><div class="label">Releases on the personal mirror repo</div></div>
</section>
{figures}
<h2>Downloads by release</h2>
<table><thead><tr><th>Version</th><th>Published</th><th>APK</th><th>AAB</th><th>Total</th></tr></thead>
<tbody>{release_table}</tbody></table>
<section class="caveats"><h2>How to read these numbers</h2>
<ul>
<li>GitHub <code>download_count</code> is cumulative per asset and counts every fetch — end users, CI, bots and re-downloads. There are no unique-user figures for release assets.</li>
<li>APK is the channel people install from; AAB is uploaded to a store, so most AAB fetches are maintainers/CI, not learners. Judge reach mainly by APK.</li>
<li>The cumulative chart attributes each release's <em>current</em> total to its publish date. The true historical curve is at or above it; daily snapshots from now on make it exact.</li>
<li>GitHub traffic (views/clones/referrers) is retained upstream for only 14 days. Daily snapshots preserve it; history before tracking began cannot be recovered.</li>
<li>Zenodo counts paper-PDF downloads/views of DOI 10.5281/zenodo.21319694 — a research audience, disjoint from app installs. Never add the two together.</li>
<li>The personal mirror currently carries branches/tags only, no releases, so it contributes zero today; it is collected so any future mirror release is counted, not double-counted with the org repo.</li>
</ul></section>
<p class="meta">Raw history: <code>data/snapshots.jsonl</code>, <code>data/releases.csv</code>, <code>data/traffic.csv</code>. Methodology: <code>README.md</code> alongside this page.</p>
</main></body></html>
"""
    out_path.write_text(doc)


STATS_THEMES = {
    "dark": {"card": "#161b22", "stroke": "#30363d", "title": "#e6edf3", "label": "#7d8590",
             "value": "#e6edf3", "track": "#30363d", "grad1": "#2dd4bf", "grad2": "#fbbf24",
             "spark": "#2dd4bf", "area_opacity": "0.16"},
    "light": {"card": "#ffffff", "stroke": "#d0d7de", "title": "#1f2328", "label": "#59636e",
              "value": "#1f2328", "track": "#d8dee4", "grad1": "#0f766e", "grad2": "#d97706",
              "spark": "#0f766e", "area_opacity": "0.12"},
}


def stats_card_svg(totals, rows, velocity_text, theme="dark"):
    """Animated SVG stats card (concept D) for the root README hero.

    Self-contained SVG: CSS keyframe animations (ring sweep, count-up,
    sparkline draw) run when GitHub renders it as an <img>; no JavaScript.
    Dark/light variants are selected in Markdown via <picture>. Respects
    prefers-reduced-motion by disabling animation to the settled state.
    """
    p = STATS_THEMES[theme]
    total = totals["total"]
    goal = 1000
    circumference = 2 * 3.14159 * 54
    dash = round(circumference * total / goal, 1)

    cumulative, running = [], 0
    for row in rows:
        running += row["total"]
        cumulative.append(running)
    x0, x1, y0, y1 = 520, 845, 72, 188
    span = max(1, len(cumulative) - 1)
    points = [(round(x0 + i * (x1 - x0) / span, 1),
               round(y1 - (v / cumulative[-1]) * (y1 - y0), 1) if cumulative else (x0, y1))
              for i, v in enumerate(cumulative)] or [(x0, y1)]
    line_pts = " ".join(f"{x},{y}" for x, y in points)
    area_pts = f"{points[0][0]},{y1} " + line_pts + f" {points[-1][0]},{y1}"

    steps = [round(total * fraction) for fraction in (0, 0.2, 0.4, 0.6, 0.8, 1.0)]
    count_texts, keyframes = "", ""
    for i, value in enumerate(steps):
        start, end = i * 16.6, 100 if i == len(steps) - 1 else (i + 1) * 16.6
        final = 1 if i == len(steps) - 1 else 0
        count_texts += (f'<text class="count c{i}" x="118" y="122" text-anchor="middle" '
                        f'font-size="34" font-weight="800" fill="{p["value"]}">{value:,}</text>\n')
        keyframes += (f"@keyframes show{i} {{ 0%{{opacity:0}} {start:.1f}%{{opacity:0}} "
                      f"{min(start + 0.1, 100):.1f}%{{opacity:1}} {end:.1f}%{{opacity:1}} "
                      f"{min(end + 0.1, 100):.1f}%{{opacity:{final}}} 100%{{opacity:{final}}} }}\n"
                      f".c{i} {{ animation: show{i} 0.7s linear forwards; }}\n")

    stat_rows = [
        ("APK installs", fmt(totals["apk"])),
        ("AAB bundles", fmt(totals["aab"])),
        ("Paper downloads (Zenodo)", fmt(totals["zenodo_downloads"])),
        ("Repo views · 14 days", fmt(totals["views_14d"])),
        ("Latest release velocity", velocity_text),
    ]
    row_svg = "".join(
        f'<text x="238" y="{84 + i * 28}" font-size="15" fill="{p["label"]}">{label}</text>'
        f'<text x="478" y="{84 + i * 28}" text-anchor="end" font-size="15" font-weight="700" fill="{p["value"]}">{value}</text>\n'
        for i, (label, value) in enumerate(stat_rows))

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="240" viewBox="0 0 880 240" role="img" aria-label="MAVLab downloads: {total:,} total">
<title>MAVLab downloads</title>
<style>
  text {{ font-family: "Segoe UI", system-ui, sans-serif; }}
  .ringfg {{ stroke-dasharray: {dash} {circumference:.1f}; animation: sweep 0.6s ease-out; }}
  @keyframes sweep {{ from {{ stroke-dasharray: 0 {circumference:.1f}; }} }}
  .sparkline {{ stroke-dasharray: 100; stroke-dashoffset: 100; animation: draw 0.75s ease-out .1s forwards; }}
  @keyframes draw {{ to {{ stroke-dashoffset: 0; }} }}
  .sparkarea {{ opacity: 0; animation: fadein .5s ease-out .55s forwards; }}
  @keyframes fadein {{ to {{ opacity: {p['area_opacity']}; }} }}
  .sparkdot {{ animation: fadein2 .15s ease-out .7s both; }}
  @keyframes fadein2 {{ from {{ opacity: 0; }} to {{ opacity: 1; }} }}
{keyframes}  @media (prefers-reduced-motion: reduce) {{ * {{ animation: none !important; }} .sparkline {{ stroke-dashoffset: 0; }} .sparkarea {{ opacity: {p['area_opacity']}; }} .count {{ opacity: 0; }} .c{len(steps) - 1} {{ opacity: 1; }} }}
</style>
<defs><linearGradient id="grad" x1="0" y1="0" x2="1" y2="1">
<stop offset="0%" stop-color="{p['grad1']}"/><stop offset="100%" stop-color="{p['grad2']}"/></linearGradient></defs>
<rect x="1" y="1" width="878" height="238" rx="8" fill="{p['card']}" stroke="{p['stroke']}"/>
<g transform="rotate(-90 118 118)">
<circle cx="118" cy="118" r="54" fill="none" stroke="{p['track']}" stroke-width="12"/>
<circle class="ringfg" cx="118" cy="118" r="54" fill="none" stroke="url(#grad)" stroke-width="12" stroke-linecap="round"/>
</g>
{count_texts}<text x="118" y="146" text-anchor="middle" font-size="13" fill="{p['label']}">of {goal:,} goal</text>
<line x1="205" y1="36" x2="205" y2="204" stroke="{p['stroke']}"/>
<text x="238" y="52" font-size="20" font-weight="700" fill="{p['title']}">MAVLab downloads</text>
{row_svg}<line x1="500" y1="36" x2="500" y2="204" stroke="{p['stroke']}"/>
<text x="522" y="52" font-size="13" font-weight="600" fill="{p['label']}">Cumulative by release</text>
<polygon class="sparkarea" points="{area_pts}" fill="{p['spark']}"/>
<polyline class="sparkline" pathLength="100" points="{line_pts}" fill="none" stroke="{p['spark']}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>
<circle class="sparkdot" cx="{points[-1][0]}" cy="{points[-1][1]}" r="4.5" fill="{p['spark']}"/>
<text x="{points[-1][0] - 4}" y="{points[-1][1] - 12}" text-anchor="end" font-size="14" font-weight="700" fill="{p['value']}">{cumulative[-1]:,}</text>
<text x="{x0}" y="212" font-size="12" fill="{p['label']}">{rows[0]['tag']}</text>
<text x="{x1}" y="212" text-anchor="end" font-size="12" fill="{p['label']}">{rows[-1]['tag']}</text>
</svg>
"""


def write_stats_cards(totals, rows, velocity_text, out_dir):
    for theme in ("dark", "light"):
        path = out_dir / f"stats-card-{theme}.svg"
        path.write_text(stats_card_svg(totals, rows, velocity_text, theme))
        print(f"wrote stats card {path}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=ROOT / "docs/downloads/data")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "docs/downloads")
    args = parser.parse_args(argv)

    latest, _snapshots, _releases, traffic_rows = load_inputs(args.data_dir)
    totals = channel_totals(latest)
    rows = per_release_rows(latest)
    plt = setup_matplotlib()
    charts_dir = args.out_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)

    chart_paths = []
    chart_paths += chart_by_release(plt, rows, charts_dir)
    chart_paths += chart_cumulative(plt, rows, charts_dir)
    chart_paths += chart_velocity(plt, rows, collected_date(latest), charts_dir)
    chart_paths += chart_share(plt, totals, charts_dir)
    chart_paths += chart_channels(plt, totals, charts_dir)
    chart_paths += chart_traffic(plt, traffic_rows, charts_dir)
    traffic = org_section(latest).get("traffic") or {}
    chart_paths += chart_referrers(plt, traffic, charts_dir)

    dashboard = args.out_dir / "index.html"
    render_dashboard(latest, totals, rows, chart_paths, dashboard)
    print(f"wrote {len([p for p in chart_paths if p.suffix == '.png'])} charts to {charts_dir}")
    print(f"wrote dashboard {dashboard} ({dashboard.stat().st_size:,} bytes)")

    # Shields.io endpoint badges for the repo README: shields.io fetches
    # these JSON files from raw.githubusercontent.com, so the daily Action
    # commit refreshes the badges with no README churn. Requires the files
    # to be pushed to Labs-Ascend/MAVLab `main` (see docs/downloads/README.md).
    for filename, label, message in (
        ("badge-downloads.json", "downloads", f"{totals['total']:,}"),
        ("badge-apk.json", "APK downloads", f"{totals['apk']:,}"),
    ):
        payload = {"schemaVersion": 1, "label": label, "message": message,
                   "color": "0f766e", "cacheSeconds": 3600}
        (args.out_dir / filename).write_text(json.dumps(payload, indent=2) + "\n")
    print(f"wrote badges to {args.out_dir}/badge-*.json")

    # Animated stats-card SVGs for the root README hero (<picture> dark/light).
    latest_row = rows[-1]
    days = max(1, (collected_date(latest) - published_date(latest_row)).days)
    velocity_text = f"{latest_row['total'] / days:.2f}/day"
    write_stats_cards(totals, rows, velocity_text, args.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
