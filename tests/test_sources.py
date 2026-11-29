import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from grantcompass.regions import REGION_CODES  # noqa: E402
from grantcompass.sources import load_sources, select  # noqa: E402

FAKE = [
    {"name": "EU aggregator", "region": "Europe", "levels": ["MS", "PhD"]},
    {"name": "German board", "region": "Europe", "countries": ["DE"], "levels": ["PhD"]},
    {"name": "Saudi uni", "region": "Middle East", "countries": ["SA"], "levels": ["MS", "PhD"]},
    {"name": "China board", "region": "Asia", "countries": ["CN"], "levels": ["PhD"]},
    {"name": "Asia aggregator", "region": "Asia", "levels": ["PhD"]},
    {"name": "Global API", "region": "Global", "levels": ["PhD"], "has_api": True},
    {"name": "Global list", "region": "Global", "levels": ["Bachelors"]},
]


def names(cfg, **kw):
    return [s["name"] for s in select(cfg, FAKE, **kw)]


class TestSelect(unittest.TestCase):
    def test_default_config_is_europe(self):
        self.assertEqual(names({}), ["EU aggregator", "German board", "Global list"])

    def test_country_specific_entry_needs_its_country(self):
        cfg = {"applicant": {"countries": ["Netherlands"]}}
        self.assertNotIn("German board", names(cfg))
        self.assertIn("EU aggregator", names(cfg))

    def test_middle_east_region(self):
        cfg = {"applicant": {"countries": ["Middle East"], "degree_target": ["PhD"]}}
        self.assertEqual(names(cfg), ["Saudi uni"])

    def test_exclusion_drops_single_country_source_only(self):
        cfg = {"applicant": {"countries": ["Asia"], "exclude_countries": ["China"], "degree_target": ["PhD"]}}
        self.assertEqual(names(cfg), ["Asia aggregator"])

    def test_level_filter(self):
        cfg = {"applicant": {"countries": ["Germany"], "degree_target": ["Bachelors"]}}
        self.assertEqual(names(cfg), ["Global list"])

    def test_unquoted_norway_code_still_matches(self):
        entry = [{"name": "NO board", "region": "Europe", "countries": [False], "levels": ["PhD"]}]
        self.assertEqual(len(select({"applicant": {"countries": ["Norway"]}}, entry)), 1)

    def test_api_entries_hidden_unless_asked(self):
        cfg = {"applicant": {"degree_target": ["PhD"]}}
        self.assertNotIn("Global API", names(cfg))
        self.assertIn("Global API", names(cfg, include_api=True))


class TestRegistry(unittest.TestCase):
    """Sanity checks on the real sources.yaml so a bad edit fails fast."""

    def setUp(self):
        self.sources = load_sources()

    def test_required_fields_and_known_regions(self):
        allowed = set(REGION_CODES) | {"Global"}
        for s in self.sources:
            with self.subTest(source=s.get("name")):
                for key in ("name", "url_template", "levels", "region"):
                    self.assertIn(key, s)
                self.assertIn(s["region"], allowed)
                self.assertTrue(s["url_template"].startswith("https://"))

    def test_countries_sit_inside_their_region(self):
        for s in self.sources:
            for code in s.get("countries", []):
                with self.subTest(source=s["name"], code=code):
                    self.assertIn(code, REGION_CODES[s["region"]])

    def test_asia_without_china_on_the_real_registry(self):
        cfg = {"applicant": {"countries": ["Asia"], "exclude_countries": ["China"], "degree_target": ["PhD"]}}
        picked = {s.get("countries", [None])[0] for s in select(cfg, self.sources)}
        self.assertNotIn("CN", picked)
        self.assertTrue({"JP", "KR", "SG", "HK"} <= picked)

    def test_money_fields_carry_a_source(self):
        for s in self.sources:
            if any(k in s for k in ("stipend_info", "housing", "english_test", "residency_path")):
                with self.subTest(source=s["name"]):
                    self.assertIn("source", s)

    def test_every_region_the_readme_promises_has_sources(self):
        regions = {s["region"] for s in self.sources}
        for region in ("Europe", "Middle East", "Asia", "Oceania", "North America", "South America", "Africa"):
            self.assertIn(region, regions)


if __name__ == "__main__":
    unittest.main()
