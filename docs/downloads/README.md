# MAVLab download tracking

One durable record of every MAVLab download signal, across every live
channel, with charts regenerated from that record. The daily GitHub Action
`.github/workflows/download-stats.yml` collects a snapshot, this directory
keeps the history, and `index.html` is the human-readable dashboard.

## What is tracked

| Channel | Source | What one count is | Window |
|---|---|---|---|
| Org releases | `Labs-Ascend/MAVLab`, `GET /repos/{repo}/releases` | One fetch of an APK or AAB asset. **No unique users.** Counts end users, CI, bots, and re-downloads alike. | Cumulative since each release |
| Personal mirror | `Ambrosemweu/MAVLab` releases | Same counter, if the mirror ever carries releases. Today it mirrors branches/tags only (0 releases), so it adds 0 — collected so a future mirror release is counted deliberately, never double-counted with the org repo. | Cumulative |
| Zenodo paper | Record `21319694` (DOI 10.5281/zenodo.21319694), `GET zenodo.org/api/records/21319694` | One download / view of the technical-paper PDF, with a separate unique figure. A research audience, disjoint from app installs. | Cumulative |
| Repo traffic | `Labs-Ascend/MAVLab/traffic/*` (views, clones, referrers, paths) | Page views and git clones per day. **GitHub deletes anything older than 14 days**; the daily snapshot below is the only durable copy. Requires admin access. | 14 days upstream; preserved here from 2026-12-13 |
| Repo meta | `GET /repos/Labs-Ascend/MAVLab` | Stars, forks, watchers at snapshot time. | Point in time |

Not tracked: Kaggle/Play Store/F-Droid (MAVLab is not listed there), and
release assets on the mirror (none exist). If a store listing ever ships,
add its source here and in `scripts/download_stats.py` before citing totals.

## Files

- `data/snapshots.jsonl` — append-only history, one JSON line per daily run.
- `data/latest.json` — most recent snapshot.
- `data/releases.csv` — one row per release asset (latest counts).
- `data/traffic.csv` — deduplicated daily views/clones merged across all
  snapshots; later snapshots win when GitHub revises a recent day.
- `charts/*.png` / `*.svg` — generated charts; never edit by hand.
- `index.html` — standalone dashboard with charts embedded (base64 PNG).
- `stats-card-dark.svg` / `stats-card-light.svg` — animated stats card SVGs
  (ring to the 1,000-download goal, key numbers, cumulative sparkline;
  CSS-animation only, reduced-motion aware). Generator retained; not
  currently placed in the root README.

## Run it manually

```bash
GH_TOKEN="$(gh auth token)" python3 scripts/download_stats.py
python3 scripts/plot_download_stats.py
python3 scripts/test_download_stats.py
```

Collection is standard-library only. Plotting needs `matplotlib`
(developed against 3.6 local / `>=3.8` in CI). The Action runs the same
commands daily at 06:17 UTC and commits `docs/downloads/` with `[skip ci]`.
Traffic needs a token with administration (read) on the org repo: the
workflow token is tried first, and an optional `MAVLAB_STATS_TOKEN` secret
(fine-grained token for an org member) overrides it. If traffic is
unavailable the run still records releases and Zenodo, with
`"available": false` and the error captured — it never fabricates zeros.

## First snapshot — 2026-12-13

- Org releases (7 tags, v1.5.0–v1.6.2): **258 downloads = 222 APK + 36 AAB**.
  v1.6.2 (16 days old) already leads at 70 (62 APK + 8 AAB); velocity rises
  with each release, though newer releases have had less time to decay.
- Zenodo paper: **32 downloads (30 unique), 214 views (204 unique)**.
- Traffic, trailing 14 days: **150 views (30 unique), 122 clones
  (57 unique)**. Top referrer is `discuss.px4.io` (35 views), then
  `github.com` (11), Google (2), `discuss.ardupilot.org` (1). Most views
  arrive with no recorded referrer.
- **Clone spike, 2026-11-29: 94 clones (36 unique) against a baseline of
  0–7/day.** Cause is not established — it coincides with the PX4-discuss
  attention period (v1.6.2 shipped 2026-11-27) but could equally be
  mirroring/CI behaviour. It is plotted, not smoothed away.

## Charts (as rendered on GitHub)

GitHub renders these repo-relative images wherever this README is viewed.
They are regenerated daily by the Action; numbers in prose above are the
2026-12-13 snapshot.

![Downloads by release, stacked APK and AAB](charts/downloads_by_release.png)

![Cumulative release downloads over time](charts/cumulative_downloads.png)

![Download velocity per release](charts/download_velocity.png)

![Repository traffic per day, views and clones](charts/traffic_daily.png)

![Top referrers, 14-day window](charts/traffic_referrers.png)

![All channels at a glance](charts/channels_at_a_glance.png)

## Badges for the repo README

Shields.io endpoint badges read `badge-downloads.json` / `badge-apk.json`
from `main` via raw.githubusercontent.com and refresh when the daily
Action commits — the root README never needs editing for new numbers:

```markdown
[![Downloads](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Labs-Ascend/MAVLab/main/docs/downloads/badge-downloads.json)](docs/downloads/README.md)
[![APK downloads](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Labs-Ascend/MAVLab/main/docs/downloads/badge-apk.json)](docs/downloads/README.md)
```

These render only once the files are pushed to `Labs-Ascend/MAVLab` `main`.
Note GitHub's own release page never shows per-asset download counts (API
only), which is why the README, this folder, and the dashboard carry them.

## How to read the numbers honestly

- Judge reach by **APK** downloads. The AAB is uploaded to a store, so most
  AAB fetches are maintainers and CI, not learners.
- The cumulative chart attributes each release's *current* total to its
  publish date. The true historical curve lies at or above that step line;
  from the first daily snapshot onward it is exact.
- Never sum channels into one "downloads" headline: app fetches, clones,
  and paper-PDF downloads count different acts by different audiences, over
  different windows (the "channels at a glance" chart labels each window).
- `download_count` can only grow. A falling chart always means a windowed
  metric (traffic) or a new release outselling an old one — never lost
  downloads.

## Adding a channel

1. Add a normalizer + collector in `scripts/download_stats.py`, keeping raw
   headline figures verbatim under `sources.<name>`.
2. Record *unavailable* with the error instead of failing the run (Zenodo
   already demonstrates the pattern); release collection for the org repo
   is the only fatal path.
3. Add a unit test with a fixture payload in `scripts/test_download_stats.py`.
4. Extend `scripts/plot_download_stats.py` and this table together — a
   number without its window and unit does not go on the dashboard.
