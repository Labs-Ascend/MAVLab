#!/usr/bin/env python3
"""Collect MAVLab download statistics from every live channel.

Sources (see docs/downloads/README.md):
  * GitHub Releases of the organisation repo (Labs-Ascend/MAVLab) — APK/AAB
    assets per version. This is the user-install channel.
  * GitHub Releases of the personal mirror (Ambrosemweu/MAVLab) — currently
    no releases are mirrored; tracked so a future mirror release is counted
    instead of silently missed.
  * Zenodo technical-paper record (10.5281/zenodo.21319694) — PDF downloads
    and views, which GitHub counts cannot see.
  * GitHub traffic for the organisation repo (views, clones, referrers,
    paths). GitHub only retains 14 days, so daily snapshots are the only
    durable record. Requires admin access; failures are recorded as
    unavailable instead of failing the whole collection.

GitHub release `download_count` is a cumulative counter per asset: it counts
every fetch (end users, CI, bots, re-downloads) and has no unique users.
Zenodo likewise reports unique and total figures separately. Both are kept
verbatim; interpretation lives in docs/downloads/README.md.

Output (under docs/downloads/data/ by default):
  * snapshots.jsonl — one JSON line per collection run (append-only history)
  * latest.json     — the most recent snapshot, pretty-printed
  * releases.csv    — one row per release asset from the latest snapshot
  * traffic.csv     — deduplicated daily views/clones merged across snapshots

Standard library only, so the daily GitHub Action needs no dependencies
for collection. Charts live in scripts/plot_download_stats.py.
"""
import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORG_REPO = "Labs-Ascend/MAVLab"
MIRROR_REPO = "Ambrosemweu/MAVLab"
ZENODO_RECORD_ID = "21319694"  # version record; concept DOI 10.5281/zenodo.21319693
API_ROOT = "https://api.github.com"
ZENODO_ROOT = "https://zenodo.org/api/records"
USER_AGENT = "mavlab-download-stats/1.0"


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_link_header(value):
    """Parse an RFC 5988 Link header into {rel: url}."""
    links = {}
    if not value:
        return links
    for part in value.split(","):
        bits = [bit.strip() for bit in part.split(";")]
        if len(bits) == 2 and bits[0].startswith("<") and bits[1].startswith("rel="):
            links[bits[1][4:].strip('"')] = bits[0][1:-1]
    return links


def fetch_json(url, token=None, accept="application/vnd.github+json"):
    """GET JSON. Returns (data, headers). Zenodo rejects the GitHub media type."""
    headers = {"Accept": accept, "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8")), response.headers


def fetch_paginated(url, token=None):
    items = []
    while url:
        page, headers = fetch_json(url, token)
        items.extend(page)
        url = parse_link_header(headers.get("Link", "")).get("next")
    return items


def asset_kind(name):
    lower = name.lower()
    if lower.endswith(".apk"):
        return "APK"
    if lower.endswith(".aab"):
        return "AAB"
    return "other"


def normalize_release(raw):
    return {
        "tag": raw.get("tag_name"),
        "name": raw.get("name"),
        "published_at": raw.get("published_at"),
        "draft": bool(raw.get("draft")),
        "prerelease": bool(raw.get("prerelease")),
        "html_url": raw.get("html_url"),
        "assets": [
            {
                "name": asset.get("name"),
                "kind": asset_kind(asset.get("name", "")),
                "size_bytes": asset.get("size"),
                "download_count": asset.get("download_count", 0),
                "content_type": asset.get("content_type"),
            }
            for asset in raw.get("assets", [])
        ],
    }


def normalize_repo_meta(raw):
    return {
        "full_name": raw.get("full_name"),
        "created_at": raw.get("created_at"),
        "pushed_at": raw.get("pushed_at"),
        "stars": raw.get("stargazers_count"),
        "forks": raw.get("forks_count"),
        "watchers": raw.get("watchers_count"),
        "open_issues": raw.get("open_issues_count"),
        "size_kb": raw.get("size"),
        "html_url": raw.get("html_url"),
    }


def normalize_traffic(views=None, clones=None, referrers=None, paths=None, error=None):
    traffic = {"available": error is None, "error": error}
    if views is not None:
        traffic["views_total_14d"] = views.get("count")
        traffic["views_uniques_14d"] = views.get("uniques")
        traffic["views_daily"] = [
            {"date": day["timestamp"][:10], "count": day["count"], "uniques": day["uniques"]}
            for day in views.get("views", [])
        ]
    if clones is not None:
        traffic["clones_total_14d"] = clones.get("count")
        traffic["clones_uniques_14d"] = clones.get("uniques")
        traffic["clones_daily"] = [
            {"date": day["timestamp"][:10], "count": day["count"], "uniques": day["uniques"]}
            for day in clones.get("clones", [])
        ]
    if referrers is not None:
        traffic["referrers"] = [
            {"referrer": item.get("referrer"), "count": item.get("count"), "uniques": item.get("uniques")}
            for item in referrers
        ]
    if paths is not None:
        traffic["paths"] = [
            {"path": item.get("path"), "title": item.get("title"),
             "count": item.get("count"), "uniques": item.get("uniques")}
            for item in paths
        ]
    return traffic


def normalize_zenodo(raw):
    stats = raw.get("stats") or {}
    return {
        "record_id": raw.get("id"),
        "doi": raw.get("doi"),
        "concept_doi": raw.get("conceptdoi"),
        "created": raw.get("created"),
        "updated": raw.get("updated"),
        "publication_date": (raw.get("metadata") or {}).get("publication_date"),
        "downloads": stats.get("downloads"),
        "unique_downloads": stats.get("unique_downloads"),
        "views": stats.get("views"),
        "unique_views": stats.get("unique_views"),
        "files": [
            {"key": item.get("key"), "size_bytes": item.get("size")}
            for item in raw.get("files", [])
        ],
    }


def summarize_releases(releases):
    """Per-release and overall APK/AAB download totals from normalized releases."""
    per_release = []
    totals = {"APK": 0, "AAB": 0, "other": 0}
    for release in releases:
        row = {"tag": release["tag"], "published_at": release["published_at"],
               "APK": 0, "AAB": 0, "other": 0}
        for asset in release["assets"]:
            row[asset["kind"]] += asset["download_count"]
            totals[asset["kind"]] += asset["download_count"]
        row["total"] = row["APK"] + row["AAB"] + row["other"]
        per_release.append(row)
    totals["total"] = totals["APK"] + totals["AAB"] + totals["other"]
    return {"per_release": per_release, "totals": totals}


def collect_github_repo(repo, token, traffic_token=None):
    """Collect one GitHub repo. Releases are essential; meta/traffic degrade."""
    releases = [normalize_release(raw) for raw in
                fetch_paginated(f"{API_ROOT}/repos/{repo}/releases?per_page=100", token)]
    section = {"repo": repo, "releases": releases, "summary": summarize_releases(releases)}
    try:
        meta, _ = fetch_json(f"{API_ROOT}/repos/{repo}", token)
        section["meta"] = normalize_repo_meta(meta)
    except Exception as exc:  # recorded, not fatal
        section["meta_error"] = f"{type(exc).__name__}: {exc}"
    if traffic_token is not None:
        section["traffic"] = collect_traffic(repo, traffic_token)
    return section


def collect_traffic(repo, token):
    """GitHub traffic needs admin push access; failure returns available=false."""
    try:
        views, _ = fetch_json(f"{API_ROOT}/repos/{repo}/traffic/views?per=day", token)
        clones, _ = fetch_json(f"{API_ROOT}/repos/{repo}/traffic/clones?per=day", token)
    except Exception as exc:
        return normalize_traffic(error=f"{type(exc).__name__}: {exc}")
    referrers = paths = None
    try:
        referrers, _ = fetch_json(f"{API_ROOT}/repos/{repo}/traffic/popular/referrers", token)
        paths, _ = fetch_json(f"{API_ROOT}/repos/{repo}/traffic/popular/paths", token)
    except Exception:
        pass  # daily series already captured; popular lists are a bonus
    return normalize_traffic(views=views, clones=clones, referrers=referrers, paths=paths)


def collect_zenodo(record_id=ZENODO_RECORD_ID):
    raw, _ = fetch_json(f"{ZENODO_ROOT}/{record_id}", accept="application/json")
    return normalize_zenodo(raw)


def build_snapshot(token, traffic_token, collected_at=None):
    snapshot = {
        "collected_at": collected_at or utc_now(),
        "sources": {
            "github_org": collect_github_repo(ORG_REPO, token, traffic_token),
            "github_mirror": collect_github_repo(MIRROR_REPO, token),
            "zenodo": None,
        },
    }
    try:
        snapshot["sources"]["zenodo"] = collect_zenodo()
    except Exception as exc:
        snapshot["sources"]["zenodo_error"] = f"{type(exc).__name__}: {exc}"
    return snapshot


def read_snapshots(path):
    snapshots = []
    if path.is_file():
        for line in path.read_text().splitlines():
            if line.strip():
                snapshots.append(json.loads(line))
    return snapshots


def merge_traffic_rows(snapshots, existing_rows=()):
    """Union daily view/clone counts across snapshots, keyed by date.

    Later snapshots win for a date (GitHub occasionally revises recent days).
    Existing CSV rows are kept as a floor so history survives even if a
    snapshot line is ever removed.
    """
    rows = {row["date"]: dict(row) for row in existing_rows}
    for snapshot in snapshots:
        traffic = (snapshot.get("sources", {}).get("github_org", {}) or {}).get("traffic") or {}
        views = {day["date"]: day for day in traffic.get("views_daily", [])}
        clones = {day["date"]: day for day in traffic.get("clones_daily", [])}
        for date in sorted(set(views) | set(clones)):
            row = rows.setdefault(date, {"date": date, "views": "", "views_uniques": "",
                                         "clones": "", "clones_uniques": ""})
            if date in views:
                row["views"] = views[date]["count"]
                row["views_uniques"] = views[date]["uniques"]
            if date in clones:
                row["clones"] = clones[date]["count"]
                row["clones_uniques"] = clones[date]["uniques"]
    return [rows[date] for date in sorted(rows)]


def write_outputs(snapshot, data_dir):
    data_dir.mkdir(parents=True, exist_ok=True)
    snapshots_path = data_dir / "snapshots.jsonl"
    existing = read_snapshots(snapshots_path)
    if snapshot["collected_at"] not in {item["collected_at"] for item in existing}:
        with snapshots_path.open("a") as handle:
            handle.write(json.dumps(snapshot, sort_keys=True) + "\n")

    (data_dir / "latest.json").write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n")

    release_rows = []
    for source_name in ("github_org", "github_mirror"):
        section = snapshot["sources"].get(source_name) or {}
        for release in section.get("releases", []):
            for asset in release["assets"]:
                release_rows.append({
                    "repository": section["repo"],
                    "tag": release["tag"],
                    "published_at": release["published_at"],
                    "asset": asset["name"],
                    "kind": asset["kind"],
                    "size_bytes": asset["size_bytes"],
                    "download_count": asset["download_count"],
                    "collected_at": snapshot["collected_at"],
                })
    release_rows.sort(key=lambda row: (row["published_at"] or "", row["repository"], row["asset"]))
    with (data_dir / "releases.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, lineterminator="\n", fieldnames=list(release_rows[0]) if release_rows else
                                ["repository", "tag", "published_at", "asset", "kind",
                                 "size_bytes", "download_count", "collected_at"])
        writer.writeheader()
        writer.writerows(release_rows)

    traffic_path = data_dir / "traffic.csv"
    existing_rows = []
    if traffic_path.is_file():
        with traffic_path.open(newline="") as handle:
            existing_rows = list(csv.DictReader(handle))
    merged = merge_traffic_rows(read_snapshots(snapshots_path), existing_rows)
    with traffic_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, lineterminator="\n",
                                fieldnames=["date", "views", "views_uniques",
                                            "clones", "clones_uniques"])
        writer.writeheader()
        writer.writerows(merged)
    return snapshots_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=ROOT / "docs/downloads/data")
    parser.add_argument("--traffic-token-env", default="MAVLAB_STATS_TOKEN",
                        help="env var holding a token with admin access to the org repo "
                             "(falls back to GH_TOKEN/GITHUB_TOKEN)")
    args = parser.parse_args(argv)

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    traffic_token = os.environ.get(args.traffic_token_env) or token
    if not token:
        print("warning: no GH_TOKEN/GITHUB_TOKEN; using unauthenticated API "
              "(releases readable, traffic will be unavailable)", file=sys.stderr)

    try:
        snapshot = build_snapshot(token, traffic_token)
    except Exception as exc:
        print(f"error: organisation release collection failed: {exc}", file=sys.stderr)
        return 1

    snapshots_path = write_outputs(snapshot, args.data_dir)
    totals = snapshot["sources"]["github_org"]["summary"]["totals"]
    print(f"collected {snapshot['collected_at']}: org downloads "
          f"total={totals['total']} apk={totals['APK']} aab={totals['AAB']}; "
          f"mirror releases={len(snapshot['sources']['github_mirror']['releases'])}; "
          f"zenodo={'yes' if snapshot['sources'].get('zenodo') else 'unavailable'}; "
          f"traffic={'yes' if snapshot['sources']['github_org']['traffic']['available'] else 'unavailable'}")
    print(f"history: {snapshots_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
