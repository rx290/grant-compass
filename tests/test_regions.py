import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from grantcompass.professors_openalex import country_codes  # noqa: E402
from grantcompass.regions import (  # noqa: E402
    REGION_CODES, codes_from_config, region_of, resolve_countries, unknown_places,
)


class TestResolveCountries(unittest.TestCase):
    def test_default_is_europe(self):
        self.assertEqual(resolve_countries(None), REGION_CODES["Europe"])
        self.assertEqual(resolve_countries([]), REGION_CODES["Europe"])

    def test_each_region_resolves(self):
        for region, expected in [("Middle East", "SA"), ("Oceania", "NZ"), ("North America", "CA"),
                                 ("South America", "BR"), ("Asia", "JP")]:
            with self.subTest(region=region):
                self.assertIn(expected, resolve_countries([region]))

    def test_region_names_are_case_insensitive(self):
        self.assertEqual(resolve_countries(["middle east"]), resolve_countries(["Middle East"]))

    def test_names_codes_and_aliases_mix(self):
        self.assertEqual(resolve_countries(["Saudi Arabia", "ae", "UK", "Qatar"]), {"SA", "AE", "GB", "QA"})

    def test_asia_and_africa_country_names(self):
        self.assertEqual(resolve_countries(["Brunei", "Republic of Korea", "South Africa", "Egypt"]),
                         {"BN", "KR", "ZA", "EG"})
        self.assertIn("ZA", resolve_countries(["Africa"]))

    def test_asia_keeps_china_unless_excluded(self):
        self.assertIn("CN", resolve_countries(["Asia"]))
        codes = resolve_countries(["Asia"], exclude=["China"])
        self.assertNotIn("CN", codes)
        self.assertIn("JP", codes)

    def test_exclude_accepts_codes_and_regions(self):
        codes = resolve_countries(["Europe", "Middle East"], exclude=["GB", "Middle East"])
        self.assertNotIn("GB", codes)
        self.assertNotIn("SA", codes)
        self.assertIn("DE", codes)

    def test_unknown_names_resolve_to_nothing_and_are_reported(self):
        self.assertEqual(resolve_countries(["Atlantis"]), set())
        self.assertEqual(unknown_places(["Atlantis", "Germany", "Oceania"]), ["Atlantis"])

    def test_codes_from_config(self):
        cfg = {"applicant": {"countries": ["Asia", "Oceania"], "exclude_countries": ["CN"]}}
        codes = codes_from_config(cfg)
        self.assertIn("AU", codes)
        self.assertNotIn("CN", codes)
        self.assertEqual(codes_from_config({}), REGION_CODES["Europe"])

    def test_region_of(self):
        self.assertEqual(region_of("sa"), "Middle East")
        self.assertEqual(region_of("UK"), "Europe")
        self.assertIsNone(region_of("ZZ"))

    def test_old_openalex_helper_still_works(self):
        self.assertEqual(country_codes(["Sweden", "usa"]), {"SE", "US"})


if __name__ == "__main__":
    unittest.main()
