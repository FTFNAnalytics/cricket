import unittest
from datetime import date

from cricket_scrapers.models import PersonRecord
from cricket_scrapers.resolver import ExistingPerson, resolve_person


class TestDeterministicResolver(unittest.TestCase):
    def test_step1_exact_cricsheet_hex_match(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-rohit-ind",
                full_name="Rohit Sharma",
                normalized_name="rohit sharma",
                birth_date=date(1987, 4, 30),
                cricsheet_id="740742ef",
                external_ids={("cricsheet", "740742ef"), ("cricinfo", "34102")},
            )
        ]
        incoming = PersonRecord(
            full_name="R. G. Sharma",
            source_id="cricsheet",
            cricsheet_id="740742ef",
        )
        decision = resolve_person(incoming, pool)
        self.assertEqual(decision.action, "matched")
        self.assertEqual(decision.matched_person_id, "uuid-rohit-ind")
        self.assertEqual(decision.reason, "exact_cricsheet_hex_id")
        self.assertEqual(decision.confidence, 1.0)

    def test_homonym_different_cricsheet_hex_never_merges(self) -> None:
        """Two distinct Rohit Sharmas with different Cricsheet hex IDs must create separate identities."""
        pool = [
            ExistingPerson(
                person_id="uuid-rohit-1",
                full_name="Rohit Sharma",
                normalized_name="rohit sharma",
                birth_date=date(1987, 4, 30),
                cricsheet_id="740742ef",
            )
        ]
        incoming = PersonRecord(
            full_name="Rohit Sharma",
            source_id="cricsheet",
            cricsheet_id="99aa11bb",
        )
        decision = resolve_person(incoming, pool)
        self.assertEqual(decision.action, "create_new")
        self.assertEqual(decision.reason, "distinct_cricsheet_hex_homonym")

    def test_homonym_without_dob_or_hex_goes_to_hold_queue(self) -> None:
        """Homonymous Muhammad Ali / Amit Mishra without disambiguating ID or DOB must never silently merge."""
        pool = [
            ExistingPerson(
                person_id="uuid-m-ali-1",
                full_name="Muhammad Ali",
                normalized_name="muhammad ali",
                birth_date=date(1992, 11, 1),
                cricsheet_id="1111aaaa",
            ),
            ExistingPerson(
                person_id="uuid-m-ali-2",
                full_name="Mohammad Ali",
                normalized_name="muhammad ali",
                birth_date=date(1998, 4, 10),
                cricsheet_id="2222bbbb",
            ),
        ]
        incoming = PersonRecord(full_name="Mohammed Ali", source_id="pcb_domestic")
        decision = resolve_person(incoming, pool)
        self.assertEqual(decision.action, "queue_review")
        self.assertEqual(decision.reason, "ambiguous_homonym_collision")
        self.assertEqual(len(decision.candidate_ids), 2)

    def test_step2_exact_name_and_dob_match(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-amit-1",
                full_name="Amit Mishra",
                normalized_name="amit mishra",
                birth_date=date(1982, 11, 24),
            ),
            ExistingPerson(
                person_id="uuid-amit-2",
                full_name="Amit Mishra",
                normalized_name="amit mishra",
                birth_date=date(1991, 11, 11),
            ),
        ]
        incoming = PersonRecord(
            full_name="Amit Mishra",
            source_id="bcci_domestic",
            birth_date=date(1982, 11, 24),
        )
        decision = resolve_person(incoming, pool)
        self.assertEqual(decision.action, "matched")
        self.assertEqual(decision.matched_person_id, "uuid-amit-1")
        self.assertEqual(decision.reason, "exact_name_and_dob")

    def test_step3_team_season_overlap_match(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-saurabh",
                full_name="Saurabh Netravalkar",
                normalized_name="saurabh netravalkar",
                birth_year=1991,
                team_seasons={("washington-freedom", 2024)},
            )
        ]
        incoming = PersonRecord(
            full_name="Saurabh Netravalkar",
            source_id="icc_official",
            birth_year=1991,
        )
        decision = resolve_person(incoming, pool, incoming_team_seasons={("washington-freedom", 2024)})
        self.assertEqual(decision.action, "matched")
        self.assertEqual(decision.matched_person_id, "uuid-saurabh")
        self.assertEqual(decision.reason, "name_and_team_season_overlap")


if __name__ == "__main__":
    unittest.main()
