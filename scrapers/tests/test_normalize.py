import unittest

from cricket_scrapers.normalize import is_valid_cricsheet_hex, normalize_name, slugify


class TestNormalize(unittest.TestCase):
    def test_south_asian_and_arabic_variants(self) -> None:
        self.assertEqual(normalize_name("Mohammad Ali"), "muhammad ali")
        self.assertEqual(normalize_name("Mohammed Ali"), "muhammad ali")
        self.assertEqual(normalize_name("Muhammad Ali"), "muhammad ali")
        self.assertEqual(normalize_name("Sayed Shah"), "syed shah")
        self.assertEqual(normalize_name("Syed Shah"), "syed shah")

    def test_dutch_and_afrikaans_particles_preserved(self) -> None:
        self.assertEqual(normalize_name("AB de Villiers"), "ab de villiers")
        self.assertEqual(normalize_name("Roelof van der Merwe"), "roelof van der merwe")

    def test_diacritics_and_slugify(self) -> None:
        self.assertEqual(normalize_name("José O'Connor"), "jose oconnor")
        self.assertEqual(slugify("St Stithians College"), "st-stithians-college")

    def test_cricsheet_hex_validation(self) -> None:
        self.assertTrue(is_valid_cricsheet_hex("ba607b88"))
        self.assertTrue(is_valid_cricsheet_hex("740742EF"))
        self.assertFalse(is_valid_cricsheet_hex("not-hex!"))
        self.assertFalse(is_valid_cricsheet_hex("1234"))
        self.assertFalse(is_valid_cricsheet_hex(None))


if __name__ == "__main__":
    unittest.main()
