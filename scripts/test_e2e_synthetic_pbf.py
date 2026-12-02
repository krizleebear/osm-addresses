#!/usr/bin/env python3
"""
End-to-end test using a programmatically generated synthetic OSM XML -> PBF fixture.

Generates a small, deterministic OSM dataset covering:
- Address point & building polygon (osm_way_id preservation)
- Roads with alt_names, localized names, and wikidata (e.g. Kurfürstendamm / Q160272)
- Roads without alt_names (NULL fast-path)
- Entrance nodes
- Waterway ways + waterway relations

Runs the exact osmium tags-filter + convert.sh + validate_parquet.py pipeline.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONVERT_SH = os.path.join(REPO_ROOT, "scripts", "convert.sh")
VALIDATE_PY = os.path.join(REPO_ROOT, "scripts", "validate_parquet.py")


def build_synthetic_osm_xml() -> str:
    """Return a minimal, valid OSM XML document with representative features."""
    return """<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6" generator="osm-addresses-test">
  <!-- Building polygon nodes (around Berlin Kurfürstendamm) -->
  <node id="1" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5030" lon="13.3280"/>
  <node id="2" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5030" lon="13.3282"/>
  <node id="3" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5032" lon="13.3282"/>
  <node id="4" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5032" lon="13.3280"/>

  <!-- Road nodes: Kurfürstendamm -->
  <node id="10" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5025" lon="13.3270"/>
  <node id="11" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5028" lon="13.3300"/>

  <!-- Road nodes: Nebenstraße -->
  <node id="12" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5035" lon="13.3275"/>
  <node id="13" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5040" lon="13.3275"/>

  <!-- Waterway nodes: Spree -->
  <node id="20" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5180" lon="13.3700"/>
  <node id="21" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5190" lon="13.3750"/>

  <!-- Address point -->
  <node id="1001" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5029" lon="13.3285">
    <tag k="addr:housenumber" v="10"/>
    <tag k="addr:street" v="Kurfürstendamm"/>
    <tag k="addr:postcode" v="10719"/>
    <tag k="addr:city" v="Berlin"/>
  </node>

  <!-- Entrance node -->
  <node id="1002" version="1" timestamp="2026-01-01T00:00:00Z" lat="52.5030" lon="13.3281">
    <tag k="entrance" v="yes"/>
    <tag k="ref" v="A"/>
  </node>

  <!-- Building polygon with address -->
  <way id="2001" version="1" timestamp="2026-01-01T00:00:00Z">
    <nd ref="1"/>
    <nd ref="2"/>
    <nd ref="3"/>
    <nd ref="4"/>
    <nd ref="1"/>
    <tag k="building" v="yes"/>
    <tag k="addr:housenumber" v="12"/>
    <tag k="addr:street" v="Kurfürstendamm"/>
    <tag k="addr:postcode" v="10719"/>
    <tag k="addr:city" v="Berlin"/>
  </way>

  <!-- Road with alt_names and wikidata -->
  <way id="2002" version="1" timestamp="2026-01-01T00:00:00Z">
    <nd ref="10"/>
    <nd ref="11"/>
    <tag k="highway" v="primary"/>
    <tag k="name" v="Kurfürstendamm"/>
    <tag k="alt_name" v="Kudamm"/>
    <tag k="short_name" v="Ku'damm"/>
    <tag k="name:en" v="Kurfuerstendamm"/>
    <tag k="wikidata" v="Q160272"/>
    <tag k="oneway" v="no"/>
  </way>

  <!-- Road without alt_names or wikidata -->
  <way id="2003" version="1" timestamp="2026-01-01T00:00:00Z">
    <nd ref="12"/>
    <nd ref="13"/>
    <tag k="highway" v="residential"/>
    <tag k="name" v="Nebenstraße"/>
    <tag k="lanes" v="2"/>
  </way>

  <!-- Waterway -->
  <way id="2004" version="1" timestamp="2026-01-01T00:00:00Z">
    <nd ref="20"/>
    <nd ref="21"/>
    <tag k="waterway" v="river"/>
    <tag k="name" v="Spree"/>
  </way>

  <!-- Waterway relation -->
  <relation id="3001" version="1" timestamp="2026-01-01T00:00:00Z">
    <member type="way" ref="2004" role="main_stream"/>
    <tag k="type" v="waterway"/>
    <tag k="waterway" v="river"/>
    <tag k="name" v="Spree"/>
    <tag k="name:en" v="Spree"/>
    <tag k="alt_name" v="Sprewa"/>
  </relation>
</osm>
"""


def has_duckdb_spatial() -> bool:
    if not shutil.which("duckdb"):
        return False
    proc = subprocess.run(
        ["duckdb", "-dark-mode", "-no-stdin", "-c", "LOAD spatial;"],
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0


class TestSyntheticPbfEndToEnd(unittest.TestCase):
    @unittest.skipUnless(
        shutil.which("osmium") and has_duckdb_spatial(),
        "osmium and duckdb with spatial extension required for E2E PBF test",
    )
    def test_synthetic_osm_pbf_end_to_end(self):
        with tempfile.TemporaryDirectory(prefix="osm_addr_e2e_") as tmpdir:
            osm_xml = os.path.join(tmpdir, "synthetic.osm")
            raw_pbf = os.path.join(tmpdir, "synthetic.osm.pbf")
            with open(osm_xml, "w", encoding="utf-8") as fh:
                fh.write(build_synthetic_osm_xml())

            subprocess.run(
                ["osmium", "cat", osm_xml, "-o", raw_pbf, "--overwrite"],
                check=True,
                capture_output=True,
                text=True,
            )

            addr_pbf = os.path.join(tmpdir, "DE_synthetic.addresses.pbf")
            roads_pbf = os.path.join(tmpdir, "DE_synthetic.roads.pbf")
            entr_pbf = os.path.join(tmpdir, "DE_synthetic.entrances.pbf")
            water_pbf = os.path.join(tmpdir, "DE_synthetic.waterways.pbf")

            filters = [
                (["n/addr:housenumber", "wr/addr:housenumber"], addr_pbf),
                (
                    [
                        "w/highway=residential,unclassified,tertiary,tertiary_link,"
                        "secondary,secondary_link,primary,primary_link,trunk,trunk_link,"
                        "living_street,service,pedestrian,track,path,footway,cycleway"
                    ],
                    roads_pbf,
                ),
                (["n/entrance", "n/barrier=gate,lift_gate"], entr_pbf),
                (["wr/waterway=river,canal,stream", "r/type=waterway"], water_pbf),
            ]
            for exprs, out_pbf in filters:
                subprocess.run(
                    ["osmium", "tags-filter", raw_pbf, *exprs, "-o", out_pbf, "--overwrite"],
                    check=True,
                    capture_output=True,
                    text=True,
                )

            addr_pq = os.path.join(tmpdir, "DE_synthetic.addresses.parquet")
            roads_pq = os.path.join(tmpdir, "DE_synthetic.roads.parquet")
            entr_pq = os.path.join(tmpdir, "DE_synthetic.entrances.parquet")
            water_pq = os.path.join(tmpdir, "DE_synthetic.waterways.parquet")

            env = os.environ.copy()
            env["WORK_TMP_DIR"] = os.path.join(tmpdir, "work_tmp")
            env["COMPILER_VERSION"] = "deadbeef"
            subprocess.run(
                [CONVERT_SH, addr_pbf, roads_pbf, entr_pbf, water_pbf, addr_pq, "DE"],
                check=True,
                env=env,
                capture_output=True,
                text=True,
            )

            # Validate all 4 Parquet files strictly
            val_proc = subprocess.run(
                ["python3", VALIDATE_PY, addr_pq, roads_pq, entr_pq, water_pq, "--fail-on-error"],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("4 file(s) checked, 0 error(s)", val_proc.stdout)

            # Verify compiler_version is embedded in Parquet KV_METADATA
            meta_rows = json.loads(
                subprocess.check_output(
                    [
                        "duckdb",
                        "-dark-mode",
                        "-no-stdin",
                        "-json",
                        "-c",
                        f"SELECT decode(value)::VARCHAR AS val FROM parquet_kv_metadata('{roads_pq}') WHERE decode(key)::VARCHAR = 'compiler_version';",
                    ],
                    text=True,
                )
            )
            self.assertEqual(len(meta_rows), 1)
            self.assertEqual(meta_rows[0]["val"], "deadbeef")

            # Verify roads alt_names & wikidata
            roads_rows = json.loads(
                subprocess.check_output(
                    [
                        "duckdb",
                        "-dark-mode",
                        "-no-stdin",
                        "-json",
                        "-c",
                        f"SELECT osm_id, name, wikidata, alt_names FROM read_parquet('{roads_pq}') ORDER BY osm_id;",
                    ],
                    text=True,
                )
            )
            by_id = {r["osm_id"]: r for r in roads_rows}
            self.assertIn(2002, by_id)
            self.assertEqual(by_id[2002]["name"], "Kurfürstendamm")
            self.assertEqual(by_id[2002]["wikidata"], "Q160272")
            self.assertEqual(by_id[2002]["alt_names"]["alt_name"], "Kudamm")
            self.assertEqual(by_id[2002]["alt_names"]["short_name"], "Ku'damm")
            self.assertEqual(by_id[2002]["alt_names"]["en"], "Kurfuerstendamm")

            self.assertIn(2003, by_id)
            self.assertIsNone(by_id[2003]["wikidata"])
            self.assertIsNone(by_id[2003]["alt_names"])

            # Verify addresses (point + building polygon)
            addr_rows = json.loads(
                subprocess.check_output(
                    [
                        "duckdb",
                        "-dark-mode",
                        "-no-stdin",
                        "-json",
                        "-c",
                        f"SELECT osm_id, osm_type, number, street FROM read_parquet('{addr_pq}') ORDER BY osm_id;",
                    ],
                    text=True,
                )
            )
            self.assertEqual(len(addr_rows), 2)
            self.assertEqual({r["osm_type"] for r in addr_rows}, {"node", "way"})

            # Verify waterway relation membership
            water_rows = json.loads(
                subprocess.check_output(
                    [
                        "duckdb",
                        "-dark-mode",
                        "-no-stdin",
                        "-json",
                        "-c",
                        f"SELECT osm_id, relation_id, member_role, alt_names FROM read_parquet('{water_pq}');",
                    ],
                    text=True,
                )
            )
            self.assertEqual(len(water_rows), 1)
            self.assertEqual(water_rows[0]["relation_id"], 3001)
            self.assertEqual(water_rows[0]["member_role"], "main_stream")
            self.assertEqual(water_rows[0]["alt_names"]["alt_name"], "Sprewa")


if __name__ == "__main__":
    unittest.main()
