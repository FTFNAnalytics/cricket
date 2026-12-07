import unittest

from cricket_scrapers.normalize import (
    build_person_slug,
    is_abbreviated_initials_name,
    is_curated_slug,
    is_valid_cricsheet_hex,
    is_valid_wikidata_qid,
    normalize_cricket_nationality,
    normalize_name,
    should_expand_full_name,
    slugify,
)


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

    def test_wikidata_qid_and_slug_builders(self) -> None:
        self.assertTrue(is_valid_wikidata_qid("Q313591"))
        self.assertTrue(is_valid_wikidata_qid("q9488"))
        self.assertFalse(is_valid_wikidata_qid("Q0"))
        self.assertFalse(is_valid_wikidata_qid("genid123"))
        self.assertFalse(is_valid_wikidata_qid(None))

        self.assertTrue(is_curated_slug("virat-kohli"))
        self.assertTrue(is_curated_slug("unverified-stub-cricketer"))
        self.assertFalse(is_curated_slug("sr-tendulkar-d2c2b2d5"))
        self.assertFalse(is_curated_slug("don-bradman-q313591"))

        self.assertEqual(build_person_slug("Don Bradman", wikidata_qid="Q313591"), "don-bradman-q313591")
        self.assertEqual(build_person_slug("Virat Kohli", cricsheet_id="BA607B88"), "virat-kohli-ba607b88")
        self.assertEqual(build_person_slug("Player X", cricinfo_id="12345"), "player-x-ci12345")
        self.assertEqual(build_person_slug("Player Y", cricketarchive_id="999"), "player-y-ca999")

    def test_abbreviated_name_expansion_rules(self) -> None:
        self.assertTrue(is_abbreviated_initials_name("SR Tendulkar"))
        self.assertTrue(is_abbreviated_initials_name("DPMD Jayawardene"))
        self.assertTrue(is_abbreviated_initials_name("WRWMP Weerasooriya"))
        self.assertFalse(is_abbreviated_initials_name("Sachin Tendulkar"))

        # Standard, equal-length, shorter, and ALL-CAPS expansions
        self.assertTrue(should_expand_full_name("sr-tendulkar-d2c2b2d5", "SR Tendulkar", "Sachin Tendulkar", "wikidata"))
        self.assertTrue(should_expand_full_name("bcj-cutting-12345678", "BCJ Cutting", "Ben Cutting", "wikidata"))
        self.assertTrue(should_expand_full_name("twm-latham-12345678", "TWM Latham", "Tom Latham", "wikidata"))
        self.assertTrue(should_expand_full_name("dpmd-jayawardene-12345678", "DPMD Jayawardene", "Mahela Jayawardene", "wikidata"))
        self.assertTrue(should_expand_full_name("ejm-cowan-12345678", "EJM Cowan", "Ed Cowan", "wikidata"))
        self.assertTrue(should_expand_full_name("a-ashish-reddy-12345678", "A Ashish Reddy", "Ashish Reddy", "wikidata"))
        self.assertTrue(should_expand_full_name("luvnith-sisodia-12345678", "LUVNITH SISODIA", "Luvnith Sisodia", "wikidata"))

        # Preserves initialed legends when Wikidata label is also initialed
        self.assertFalse(should_expand_full_name("kl-rahul-12345678", "KL Rahul", "KL Rahul", "wikidata"))
        self.assertFalse(should_expand_full_name("ms-dhoni-12345678", "MS Dhoni", "MS Dhoni", "wikidata"))
        self.assertFalse(should_expand_full_name("ab-de-villiers-12345678", "AB de Villiers", "AB de Villiers", "wikidata"))

        # Protects curated slugs & rejects non-Wikidata or placeholder labels
        self.assertFalse(should_expand_full_name("virat-kohli", "Virat Kohli", "Virat Prem Kohli", "wikidata"))
        self.assertFalse(should_expand_full_name("unverified-stub-cricketer", "Unverified Stub", "Expanded Stub Name", "wikidata"))
        self.assertFalse(should_expand_full_name("sr-tendulkar-d2c2b2d5", "SR Tendulkar", "Q9488", "wikidata"))
        self.assertFalse(should_expand_full_name("sr-tendulkar-d2c2b2d5", "SR Tendulkar", "Player 35320", "wikidata"))
        self.assertFalse(should_expand_full_name("sr-tendulkar-d2c2b2d5", "SR Tendulkar", "Sachin Tendulkar", "cricsheet"))

    def test_cricket_nationality_normalization_zero_fabrication(self) -> None:
        # Viv Richards: P27=Australia quirk overridden by P54=West Indies cricket team
        self.assertEqual(
            normalize_cricket_nationality(p27_values=["Australia"], p54_team_labels=["West Indies cricket team"]),
            "West Indies",
        )
        # Garfield Sobers: Barbados + West Indies cricket team -> West Indies
        self.assertEqual(
            normalize_cricket_nationality(p27_values=["Barbados"], p54_team_labels=["West Indies cricket team"]),
            "West Indies",
        )
        # CWG 2022 Barbados Women: existing_national_team_codes=['BAR'] preserved as Barbados
        self.assertEqual(
            normalize_cricket_nationality(existing_national_team_codes=["BAR"], p27_values=["Barbados"]),
            "Barbados",
        )
        # Independent ICC Associates NEVER mapped to West Indies
        for assoc in ("Bermuda", "Cayman Islands", "Bahamas", "Suriname", "Belize"):
            self.assertEqual(normalize_cricket_nationality(p27_values=[assoc]), assoc)

        # Rachael Heyhoe Flint: UK + England women's cricket team -> England
        self.assertEqual(
            normalize_cricket_nationality(p27_values=["United Kingdom"], p54_team_labels=["England women's cricket team"]),
            "England",
        )
        # English county player: UK + Yorkshire CCC -> England
        self.assertEqual(
            normalize_cricket_nationality(p27_values=["United Kingdom"], p54_team_labels=["Yorkshire County Cricket Club"]),
            "England",
        )
        # Glamorgan player respects Wales vs England birthplace
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["Glamorgan County Cricket Club"],
                birthplace_uk_nation="Wales",
            ),
            "Wales",
        )
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["Glamorgan County Cricket Club"],
                birthplace_uk_nation="England",
            ),
            "England",
        )
        # UK birthplace P131* resolution (Northern Ireland -> Ireland)
        self.assertEqual(normalize_cricket_nationality(p27_values=["United Kingdom"], birthplace_uk_nation="Scotland"), "Scotland")
        self.assertEqual(normalize_cricket_nationality(p27_values=["United Kingdom"], birthplace_uk_nation="Wales"), "Wales")
        self.assertEqual(normalize_cricket_nationality(p27_values=["United Kingdom"], birthplace_uk_nation="Northern Ireland"), "Ireland")
        # UK with ZERO sub-nation evidence -> honest 'Unknown' (NEVER fabricate 'England'!)
        self.assertEqual(normalize_cricket_nationality(p27_values=["United Kingdom"]), "Unknown")
        self.assertNotEqual(normalize_cricket_nationality(p27_values=["United Kingdom"]), "England")
        self.assertEqual(normalize_cricket_nationality(p27_values=["United Kingdom of Great Britain and Ireland"]), "Unknown")
        # Multi-sport rugby/football P54 MUST be ignored (never fabricates 'England')
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["England national rugby union team", "Scotland national football team"],
            ),
            "Unknown",
        )
        # British Raj disambiguation
        self.assertEqual(normalize_cricket_nationality(p27_values=["British Raj", "Pakistan"]), "Pakistan")
        self.assertEqual(normalize_cricket_nationality(p27_values=["British Raj", "India"]), "India")
        self.assertEqual(normalize_cricket_nationality(p27_values=["British Raj"], birthplace_country="Pakistan"), "Pakistan")
        self.assertEqual(normalize_cricket_nationality(p27_values=["British Raj"]), "British India")
        # Political aliases
        self.assertEqual(normalize_cricket_nationality(p27_values=["Kingdom of the Netherlands"]), "Netherlands")
        self.assertEqual(normalize_cricket_nationality(p27_values=["Kingdom of Denmark"]), "Denmark")
        self.assertEqual(normalize_cricket_nationality(p27_values=["People's Republic of China"]), "China")
        self.assertEqual(normalize_cricket_nationality(p27_values=["United States of America"]), "United States")
        self.assertEqual(normalize_cricket_nationality(p27_values=["Swaziland"]), "Eswatini")

    def test_dotted_multi_initials_all_caps_and_lowercase_qid_guards(self) -> None:
        for dotted in ("K.L. Rahul", "M.S. Dhoni", "A.B. de Villiers", "E.J.M. Cowan", "S. R. Tendulkar"):
            self.assertTrue(is_abbreviated_initials_name(dotted), f"Expected True for {dotted!r}")
        self.assertFalse(is_abbreviated_initials_name("Ed Cowan"))
        self.assertFalse(is_abbreviated_initials_name("Alastair Cook"))

        # Must NEVER degrade clean non-dotted initials to dotted initials
        self.assertFalse(should_expand_full_name("kl-rahul-12345678", "KL Rahul", "K.L. Rahul", "wikidata"))
        self.assertFalse(should_expand_full_name("ms-dhoni-12345678", "MS Dhoni", "M.S. Dhoni", "wikidata"))
        self.assertFalse(should_expand_full_name("ab-de-villiers-12345678", "AB de Villiers", "A.B. de Villiers", "wikidata"))
        # Must expand dotted initials into full first name
        self.assertTrue(should_expand_full_name("ejm-cowan-12345678", "E.J.M. Cowan", "Ed Cowan", "wikidata"))
        # Must reject ALL-CAPS and lowercase Q-ID placeholders
        self.assertFalse(should_expand_full_name("v-sehwag-12345678", "V Sehwag", "VIRENDER SEHWAG", "wikidata"))
        self.assertFalse(should_expand_full_name("sr-tendulkar-d2c2b2d5", "SR Tendulkar", "q12345", "wikidata"))

    def test_nationality_edge_cases_iteration_2(self) -> None:
        # 1. Glamorgan + Wales birthplace MUST NOT be overridden by DB 'England'
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["Glamorgan County Cricket Club"],
                db_domestic_team_countries=["England"],
                birthplace_uk_nation="Wales",
            ),
            "Wales",
        )
        # Glamorgan via db_domestic_team_slugs + Wales birthplace -> Wales (Sam Pearce case)
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                db_domestic_team_slugs=["glamorgan"],
                birthplace_uk_nation="Wales",
            ),
            "Wales",
        )
        # 2. Dual United Kingdom + British Raj evaluates partition state before UK fallback
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom", "British Raj"],
                birthplace_country="Pakistan",
            ),
            "Pakistan",
        )
        # 3. Narrowed cricket board patterns: Wales Cricket Board -> Wales; Pakistan Cricket Board != England
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["Wales Cricket Board"],
            ),
            "Wales",
        )
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["Pakistan Cricket Board XI"],
            ),
            "Unknown",
        )
        # 4. Leading 'The' capitalization in P54 national team label
        self.assertEqual(
            normalize_cricket_nationality(p54_team_labels=["The Bahamas national cricket team"]),
            "Bahamas",
        )
        # 5. MCC yields to explicit Scottish/Welsh/NI birthplace, falls back to England when no UK birthplace
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["Marylebone Cricket Club"],
                db_domestic_team_countries=["England"],
                birthplace_uk_nation="Scotland",
            ),
            "Scotland",
        )
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["Marylebone Cricket Club"],
            ),
            "England",
        )
        # 6. P1532 Olympics delegation filtered & West Indies Federation -> West Indies
        self.assertEqual(
            normalize_cricket_nationality(
                p1532_values=["Australasia at the Olympics"],
                p27_values=["Australia"],
            ),
            "Australia",
        )
        self.assertEqual(
            normalize_cricket_nationality(p27_values=["West Indies Federation"]),
            "West Indies",
        )
        # 7. Pakistani domestic patterns take precedence over Indian substrings in British Raj resolution
        for pak_team in (
            "Pakistan Railways cricket team",
            "Central Punjab cricket team",
            "Southern Punjab cricket team",
            "Hyderabad (Pakistan) cricket team",
        ):
            self.assertEqual(
                normalize_cricket_nationality(
                    p27_values=["British Raj"],
                    p54_team_labels=[pak_team],
                ),
                "Pakistan",
                f"Expected Pakistan for {pak_team!r}",
            )
        # 8. All 5 newly added Associate codes map cleanly
        for code, expected in (
            ("CIV", "Ivory Coast"),
            ("FLK", "Falkland Islands"),
            ("SVN", "Slovenia"),
            ("TCA", "Turks and Caicos Islands"),
            ("TIM", "Timor-Leste"),
            ("UZB", "Uzbekistan"),
            ("ZAM", "Zambia"),
        ):
            self.assertEqual(normalize_cricket_nationality(existing_national_team_codes=[code]), expected)

    def test_iteration_3_ecb_mcc_numeric_and_south_asian_hardening(self) -> None:
        # 1. "England and Wales Cricket Board" MUST resolve to England, while "Wales Cricket Board" stays Wales
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["England and Wales Cricket Board XI"],
            ),
            "England",
        )
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=["Wales Cricket Board"],
            ),
            "Wales",
        )
        # 2. MCC + DB-only English county + Scotland birthplace MUST resolve to England (not Scotland)
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=[],
                db_domestic_team_slugs=["marylebone-cricket-club", "middlesex"],
                db_domestic_team_countries=["England"],
                birthplace_uk_nation="Scotland",
            ),
            "England",
        )
        # MCC alone with Scotland birthplace still yields to Scotland
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["United Kingdom"],
                p54_team_labels=[],
                db_domestic_team_slugs=["marylebone-cricket-club"],
                db_domestic_team_countries=[],
                birthplace_uk_nation="Scotland",
            ),
            "Scotland",
        )
        # 3. Non-alphabetic incoming names (e.g. "12345") MUST NOT expand existing names
        self.assertFalse(should_expand_full_name("sr-tendulkar-d2c2b2d5", "SR Tendulkar", "12345", "wikidata"))
        self.assertFalse(should_expand_full_name("sr-tendulkar-d2c2b2d5", "SR Tendulkar", "987-654", "wikidata"))
        # 4. Pattern-only South Asian disambiguators with (India)/(Pakistan)
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["British Raj"],
                p54_team_labels=["Southern Punjab cricket team (India)"],
            ),
            "India",
        )
        self.assertEqual(
            normalize_cricket_nationality(
                p27_values=["British Raj"],
                p54_team_labels=["Railways cricket team (Pakistan)"],
            ),
            "Pakistan",
        )
        # 5. Cricsheet singular/abbreviated nation aliases normalize cleanly
        self.assertEqual(normalize_cricket_nationality(p27_values=["Turks and Caicos Island"]), "Turks and Caicos Islands")
        self.assertEqual(normalize_cricket_nationality(p27_values=["St Helena"]), "Saint Helena")


if __name__ == "__main__":
    unittest.main()
