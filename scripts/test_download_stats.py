#!/usr/bin/env python3
"""Unit tests for scripts/download_stats.py pure transforms (no network)."""
import importlib.util
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPT = Path(__file__).with_name("download_stats.py")
spec = importlib.util.spec_from_file_location("download_stats", SCRIPT)
download_stats = importlib.util.module_from_spec(spec)
spec.loader.exec_module(download_stats)

PLOT_SCRIPT = Path(__file__).with_name("plot_download_stats.py")
plot_spec = importlib.util.spec_from_file_location("plot_download_stats", PLOT_SCRIPT)
plot_download_stats = importlib.util.module_from_spec(plot_spec)
plot_spec.loader.exec_module(plot_download_stats)


def raw_release(tag, published, apk, aab):
    return {
        "tag_name": tag, "name": f"MAVLab {tag}", "published_at": published,
        "draft": False, "prerelease": False, "html_url": "https://example.invalid/r",
        "assets": [
            {"name": f"MAVLab-{tag}.apk", "size": 100, "download_count": apk,
             "content_type": "application/vnd.android.package-archive"},
            {"name": f"MAVLab-{tag}.aab", "size": 50, "download_count": aab,
             "content_type": "application/octet-stream"},
        ],
    }


class DownloadStatsTests(unittest.TestCase):
    def test_asset_kind(self):
        self.assertEqual(download_stats.asset_kind("MAVLab-v1.apk"), "APK")
        self.assertEqual(download_stats.asset_kind("MAVLab-v1.AAB"), "AAB")
        self.assertEqual(download_stats.asset_kind("SHA256SUMS.txt"), "other")

    def test_parse_link_header(self):
        header = '<https://api.example/next>; rel="next", <https://api.example/last>; rel="last"'
        links = download_stats.parse_link_header(header)
        self.assertEqual(links["next"], "https://api.example/next")
        self.assertEqual(links["last"], "https://api.example/last")
        self.assertEqual(download_stats.parse_link_header(""), {})

    def test_summarize_releases(self):
        releases = [download_stats.normalize_release(raw_release("v1", "2026-01-01T00:00:00Z", 10, 2)),
                    download_stats.normalize_release(raw_release("v2", "2026-02-01T00:00:00Z", 5, 0))]
        summary = download_stats.summarize_releases(releases)
        self.assertEqual(summary["totals"], {"APK": 15, "AAB": 2, "other": 0, "total": 17})
        self.assertEqual(summary["per_release"][0]["total"], 12)
        self.assertEqual(summary["per_release"][1]["APK"], 5)

    def test_normalize_zenodo(self):
        raw = {"id": 42, "doi": "10.5281/zenodo.42", "conceptdoi": "10.5281/zenodo.41",
               "created": "2026-01-01", "updated": "2026-01-02",
               "metadata": {"publication_date": "2026-01-01"},
               "stats": {"downloads": 7, "unique_downloads": 6, "views": 70, "unique_views": 60},
               "files": [{"key": "paper.pdf", "size": 123}]}
        zenodo = download_stats.normalize_zenodo(raw)
        self.assertEqual(zenodo["downloads"], 7)
        self.assertEqual(zenodo["unique_views"], 60)
        self.assertEqual(zenodo["concept_doi"], "10.5281/zenodo.41")

    def test_merge_traffic_rows_latest_wins_and_keeps_existing(self):
        def snapshot(day, views, views_uniques, clones, clones_uniques):
            return {"sources": {"github_org": {"traffic": {
                "views_daily": [{"date": day, "count": views, "uniques": views_uniques}],
                "clones_daily": [{"date": day, "count": clones, "uniques": clones_uniques}],
            }}}}
        existing = [{"date": "2026-01-01", "views": "9", "views_uniques": "1",
                     "clones": "9", "clones_uniques": "1"}]
        rows = download_stats.merge_traffic_rows(
            [snapshot("2026-01-02", 5, 2, 3, 1), snapshot("2026-01-01", 6, 3, 4, 2)],
            existing)
        self.assertEqual([row["date"] for row in rows], ["2026-01-01", "2026-01-02"])
        # Later snapshot revises 2026-01-01 views (6) over the CSV floor (9 is older than both).
        self.assertEqual(rows[0]["views"], 6)
        self.assertEqual(rows[1]["clones"], 3)

    def _stats_card_fixtures(self, total=258):
        totals = {"total": total, "apk": 222, "aab": 36,
                  "zenodo_downloads": 32, "views_14d": 150}
        rows = [{"tag": "v1", "published_at": "2026-01-01T00:00:00Z", "APK": 10, "AAB": 2, "other": 0, "total": 12},
                {"tag": "v2", "published_at": "2026-02-01T00:00:00Z", "APK": total - 12, "AAB": 0, "other": 0,
                 "total": total - 12}]
        return totals, rows

    def test_stats_card_svg_dark_and_light(self):
        totals, rows = self._stats_card_fixtures()
        dark = plot_download_stats.stats_card_svg(totals, rows, "4.38/day", "dark")
        light = plot_download_stats.stats_card_svg(totals, rows, "4.38/day", "light")
        for svg, card_fill in ((dark, "#161b22"), (light, "#ffffff")):
            ET.fromstring(svg)  # must be well-formed XML
            self.assertIn(card_fill, svg)
            self.assertIn(">258</text>", svg)  # settled count-up frame
            self.assertIn("@keyframes sweep", svg)  # ring animation present
            self.assertIn("prefers-reduced-motion", svg)
            self.assertIn("4.38/day", svg)
        self.assertNotEqual(dark, light)

    def test_stats_card_svg_small_total(self):
        totals, _rows = self._stats_card_fixtures(total=3)
        rows = [{"tag": "v1", "published_at": "2026-01-01T00:00:00Z", "APK": 2, "AAB": 0, "other": 0, "total": 2},
                {"tag": "v2", "published_at": "2026-02-01T00:00:00Z", "APK": 1, "AAB": 0, "other": 0, "total": 1}]
        svg = plot_download_stats.stats_card_svg(totals, rows, "0.10/day", "dark")
        ET.fromstring(svg)
        self.assertIn(">3</text>", svg)

    def test_normalize_traffic_unavailable(self):
        traffic = download_stats.normalize_traffic(error="HTTPError: 403")
        self.assertFalse(traffic["available"])
        self.assertNotIn("views_daily", traffic)


if __name__ == "__main__":
    unittest.main()
