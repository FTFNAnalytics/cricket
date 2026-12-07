import unittest
from datetime import date

from cricket_scrapers.models import PersonRecord
from cricket_scrapers.resolver import ExistingPerson, ResolverIndex, resolve_person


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

    def test_cascade_priority_cricsheet_wikidata_cricinfo_cricketarchive(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-p1",
                full_name="Player One",
                normalized_name="player one",
                external_ids={("wikidata", "Q101"), ("cricinfo_key", "501")},
                wikidata_qid="Q101",
            ),
            ExistingPerson(
                person_id="uuid-p2",
                full_name="Player Two",
                normalized_name="player two",
                external_ids={("cricinfo", "502")},
            ),
            ExistingPerson(
                person_id="uuid-p3",
                full_name="Player Three",
                normalized_name="player three",
                external_ids={("cricketarchive_key", "9003")},
            ),
        ]
        idx = ResolverIndex(pool)
        d1 = idx.resolve_one(PersonRecord("Player One", "wikidata", external_ids={"wikidata": "q101"}))
        self.assertEqual((d1.action, d1.matched_person_id, d1.reason), ("matched", "uuid-p1", "exact_wikidata_id"))

        d2 = idx.resolve_one(PersonRecord("Player Two", "wikidata", external_ids={"cricinfo_key": "502", "wikidata": "Q202"}))
        self.assertEqual((d2.action, d2.matched_person_id, d2.reason), ("matched", "uuid-p2", "exact_cricinfo_key_id"))

        d3 = idx.resolve_one(PersonRecord("Player Three", "wikidata", external_ids={"cricketarchive": "9003", "wikidata": "Q303"}))
        self.assertEqual((d3.action, d3.matched_person_id, d3.reason), ("matched", "uuid-p3", "exact_cricketarchive_key_id"))

    def test_split_external_ids_match_two_persons_queues_review(self) -> None:
        """Single Wikidata QID claiming two cricinfo_keys on two different DB persons (e.g. Q107110582) MUST queue."""
        pool = [
            ExistingPerson(
                person_id="uuid-ngoche",
                full_name="Margaret Ngoche",
                normalized_name="margaret ngoche",
                cricsheet_id="f91abcd6",
                wikidata_qid="Q107110582",
                external_ids={("cricsheet", "f91abcd6"), ("wikidata", "Q107110582"), ("cricinfo_key", "1119426")},
            ),
            ExistingPerson(
                person_id="uuid-banja",
                full_name="M Banja",
                normalized_name="m banja",
                cricsheet_id="a5ff11c2",
                external_ids={("cricsheet", "a5ff11c2"), ("cricinfo_key", "271882")},
            ),
        ]
        incoming = PersonRecord(
            full_name="Margaret Ngoche",
            source_id="wikidata",
            external_ids={"wikidata": "Q107110582", "cricinfo_key": "1119426"},
            extra_external_ids=[("cricinfo_key", "271882")],
        )
        decision = resolve_person(incoming, pool)
        self.assertEqual(decision.action, "queue_review")
        self.assertEqual(decision.reason, "external_ids_match_multiple_persons")
        self.assertEqual(decision.candidate_ids, ["uuid-banja", "uuid-ngoche"])

    def test_conflicting_wikidata_qid_on_cricinfo_match_queues_review(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-p1",
                full_name="Test Player",
                normalized_name="test player",
                wikidata_qid="Q1001",
                external_ids={("wikidata", "Q1001"), ("cricinfo_key", "88888")},
            )
        ]
        incoming = PersonRecord(
            full_name="Test Player",
            source_id="wikidata",
            external_ids={"wikidata": "Q2002", "cricinfo_key": "88888"},
        )
        decision = resolve_person(incoming, pool)
        self.assertEqual(decision.action, "queue_review")
        self.assertEqual(decision.reason, "conflicting_wikidata_qid")
        self.assertEqual(decision.candidate_ids, ["uuid-p1"])

    def test_intra_batch_multi_qid_collision_p2697_1059030(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-abdul-malik",
                slug="abdul-malik-b3218c80",
                full_name="Abdul Malik",
                normalized_name="abdul malik",
                cricsheet_id="b3218c80",
                external_ids={("cricsheet", "b3218c80"), ("cricinfo_key", "1059030")},
            )
        ]
        idx = ResolverIndex(pool)
        batch = [
            PersonRecord("Abdul Malik", "wikidata", external_ids={"wikidata": "Q42324541", "cricinfo_key": "1059030"}),
            PersonRecord("Abdul Malik", "wikidata", external_ids={"wikidata": "Q139746893", "cricinfo_key": "1059030"}),
        ]
        res = idx.resolve_batch(batch)
        self.assertEqual(res.updates, [])
        self.assertEqual(res.inserts, [])
        self.assertEqual(len(res.queue_items), 2)
        self.assertEqual({q.external_id for q in res.queue_items}, {"Q42324541", "Q139746893"})
        for q in res.queue_items:
            self.assertEqual(q.reason, "multi_qid_external_id_collision")
            self.assertEqual(q.candidate_person_ids, ["uuid-abdul-malik"])

    def test_intra_batch_multi_qid_collision_p2698(self) -> None:
        idx = ResolverIndex([])
        batch = [
            PersonRecord("Player A", "wikidata", external_ids={"wikidata": "Q8010149", "cricketarchive_key": "36903"}),
            PersonRecord("Player B", "wikidata", external_ids={"wikidata": "Q8017073", "cricketarchive_key": "36903"}),
        ]
        res = idx.resolve_batch(batch)
        self.assertEqual(res.updates, [])
        self.assertEqual(res.inserts, [])
        self.assertEqual(len(res.queue_items), 2)
        self.assertTrue(all(q.reason == "multi_qid_external_id_collision" for q in res.queue_items))

    def test_intra_batch_convergent_collision_multi_cricinfo_person(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-multi-ci",
                full_name="Dual Key Player",
                normalized_name="dual key player",
                external_ids={("cricinfo_key", "111"), ("cricinfo_key", "222")},
            )
        ]
        idx = ResolverIndex(pool)
        batch = [
            PersonRecord("Dual Key Player", "wikidata", external_ids={"wikidata": "Q5001", "cricinfo_key": "111"}),
            PersonRecord("Dual Key Player", "wikidata", external_ids={"wikidata": "Q5002", "cricinfo_key": "222"}),
        ]
        res = idx.resolve_batch(batch)
        self.assertEqual(res.updates, [])
        self.assertEqual(res.inserts, [])
        self.assertEqual(len(res.queue_items), 2)
        self.assertTrue(all(q.reason == "batch_convergent_collision" for q in res.queue_items))
        self.assertTrue(all(q.candidate_person_ids == ["uuid-multi-ci"] for q in res.queue_items))

    def test_cross_gender_conflict_active_vs_zero_match_player(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-n-sharma",
                slug="n-sharma-764f35d8",
                full_name="Neha Sharma",
                normalized_name="neha sharma",
                gender="men",
                has_active_matches=True,
                wikidata_qid="Q55624931",
                external_ids={("wikidata", "Q55624931")},
            ),
            ExistingPerson(
                person_id="uuid-zero-match",
                slug="hist-woman-12345678",
                full_name="Historical Woman",
                normalized_name="historical woman",
                gender="men",
                has_active_matches=False,
                external_ids={("cricinfo_key", "77777")},
            ),
        ]
        idx = ResolverIndex(pool)
        # Active match player conflicting with Wikidata P21 -> queue_review
        d_active = idx.resolve_one(
            PersonRecord(
                "Neha Sharma",
                "wikidata",
                gender="women",
                gender_verified=True,
                external_ids={"wikidata": "Q55624931"},
            )
        )
        self.assertEqual(d_active.action, "queue_review")
        self.assertEqual(d_active.reason, "cross_gender_conflict")

        # 0-match historical player -> matched (allowed to upgrade gender from P21)
        d_zero = idx.resolve_one(
            PersonRecord(
                "Historical Woman",
                "wikidata",
                gender="women",
                gender_verified=True,
                external_ids={"wikidata": "Q999111", "cricinfo_key": "77777"},
            )
        )
        self.assertEqual(d_zero.action, "matched")
        self.assertEqual(d_zero.matched_person_id, "uuid-zero-match")

    def test_non_cricsheet_wikidata_slug_and_homonym_separation(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-rohit-flagship",
                slug="rohit-sharma",
                full_name="Rohit Sharma",
                normalized_name="rohit sharma",
                wikidata_qid="Q213854",
                external_ids={("wikidata", "Q213854"), ("cricsheet", "740742ef")},
            )
        ]
        idx = ResolverIndex(pool)
        batch = [
            PersonRecord("Don Bradman", "wikidata", birth_date=date(1908, 8, 27), external_ids={"wikidata": "Q313591", "cricinfo_key": "4188"}),
            PersonRecord("John Smith", "wikidata", birth_date=date(1890, 1, 1), external_ids={"wikidata": "Q1001", "cricketarchive_key": "11"}),
            PersonRecord("John Smith", "wikidata", birth_date=date(1920, 1, 1), external_ids={"wikidata": "Q1002", "cricketarchive_key": "22"}),
            PersonRecord("Rohit Sharma", "wikidata", birth_date=date(1993, 6, 28), external_ids={"wikidata": "Q99999", "cricinfo_key": "999999"}),
        ]
        res = idx.resolve_batch(batch)
        self.assertEqual(len(res.inserts), 4)
        slugs = [s for _, s, _ in res.inserts]
        self.assertEqual(
            slugs,
            ["don-bradman-q313591", "john-smith-q1001", "john-smith-q1002", "rohit-sharma-q99999"],
        )

    def test_era_guard_separates_historical_p2698_from_modern_cricsheet(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-modern-smith",
                slug="j-smith-aaaaaaaa",
                full_name="John Smith",
                normalized_name="john smith",
                cricsheet_id="aaaaaaaa",
                birth_date=None,
                first_season_year=2023,
                has_active_matches=True,
                external_ids={("cricsheet", "aaaaaaaa")},
            )
        ]
        idx = ResolverIndex(pool)
        # 1888-born historical P2698 player -> 135 years old in 2023 -> provably distinct!
        d_old = idx.resolve_one(
            PersonRecord(
                "John Smith",
                "wikidata",
                birth_date=date(1888, 5, 1),
                external_ids={"wikidata": "Q777001", "cricketarchive_key": "101"},
            )
        )
        self.assertEqual(d_old.action, "create_new")
        self.assertEqual(d_old.reason, "distinct_wikidata_qid_homonym")

        # 1998-born modern same-name player with no shared IDs against DOB-less 2023 player -> queue_review!
        d_mod = idx.resolve_one(
            PersonRecord(
                "John Smith",
                "wikidata",
                birth_date=date(1998, 5, 1),
                external_ids={"wikidata": "Q777002", "cricketarchive_key": "202"},
            )
        )
        self.assertEqual(d_mod.action, "queue_review")
        self.assertEqual(d_mod.reason, "ambiguous_homonym_collision")

    def test_newly_inserted_person_multi_key_convergent_collision_never_merges_two_qids(self) -> None:
        """Two distinct Wikidata QIDs converging on a newly-inserted multi-key person MUST queue, never attach 2 QIDs."""
        batch = [
            PersonRecord(
                full_name="New Multi Key",
                source_id="cricsheet",
                cricsheet_id="11223344",
                external_ids={"cricinfo_key": "111"},
                extra_external_ids=[("cricinfo_key", "222")],
            ),
            PersonRecord(
                full_name="New Multi Key",
                source_id="wikidata",
                external_ids={"wikidata": "Q10001", "cricinfo_key": "111"},
            ),
            PersonRecord(
                full_name="New Multi Key",
                source_id="wikidata",
                external_ids={"wikidata": "Q10002", "cricinfo_key": "222"},
            ),
        ]
        res = ResolverIndex([]).resolve_batch(batch)
        self.assertEqual(len(res.inserts), 1)
        ins_pid, _, ins_rec = res.inserts[0]
        attached_qids = [v for s, v in ins_rec.iter_external_ids() if s == "wikidata"]
        self.assertEqual(attached_qids, [])
        self.assertEqual(len(res.queue_items), 2)
        self.assertEqual({q.external_id for q in res.queue_items}, {"Q10001", "Q10002"})
        self.assertTrue(all(q.reason == "batch_convergent_collision" for q in res.queue_items))
        self.assertTrue(all(q.candidate_person_ids == [ins_pid] for q in res.queue_items))

    def test_newly_inserted_person_exact_name_dob_convergent_collision_never_merges_two_qids(self) -> None:
        """Two distinct Wikidata QIDs matching a newly-inserted person via exact_name_and_dob MUST queue."""
        batch = [
            PersonRecord(
                full_name="Same Dob Player",
                source_id="cricsheet",
                cricsheet_id="aabbccdd",
                birth_date=date(1990, 5, 5),
            ),
            PersonRecord(
                full_name="Same Dob Player",
                source_id="wikidata",
                external_ids={"wikidata": "Q20001"},
                birth_date=date(1990, 5, 5),
            ),
            PersonRecord(
                full_name="Same Dob Player",
                source_id="wikidata",
                external_ids={"wikidata": "Q20002"},
                birth_date=date(1990, 5, 5),
            ),
        ]
        res = ResolverIndex([]).resolve_batch(batch)
        self.assertEqual(len(res.inserts), 1)
        ins_pid, _, ins_rec = res.inserts[0]
        attached_qids = [v for s, v in ins_rec.iter_external_ids() if s == "wikidata"]
        self.assertEqual(attached_qids, [])
        self.assertEqual(len(res.queue_items), 2)
        self.assertEqual({q.external_id for q in res.queue_items}, {"Q20001", "Q20002"})
        self.assertTrue(all(q.reason == "batch_convergent_collision" for q in res.queue_items))
        self.assertTrue(all(q.candidate_person_ids == [ins_pid] for q in res.queue_items))

    def test_two_pass_order_independence_run1_equals_run2(self) -> None:
        """[P2698-only Q15983366, P2697 Q21642236] produces identical results regardless of QID order & across runs."""
        def _make_pool() -> list[ExistingPerson]:
            return [
                ExistingPerson(
                    person_id="uuid-imran-db",
                    slug="imran-ali-dba4f593",
                    full_name="Imran Ali",
                    normalized_name="imran ali",
                    cricsheet_id="dba4f593",
                    wikidata_qid=None,
                    external_ids={("cricsheet", "dba4f593"), ("cricinfo_key", "40560")},
                )
            ]

        rec_p2698 = PersonRecord(
            full_name="Imran Ali",
            source_id="wikidata",
            external_ids={"wikidata": "Q15983366", "cricketarchive_key": "99999"},
        )
        rec_p2697 = PersonRecord(
            full_name="Imran Ali",
            source_id="wikidata",
            external_ids={"wikidata": "Q21642236", "cricinfo_key": "40560"},
        )

        # Forward order (P2698-only Q15983366 appears BEFORE P2697 Q21642236)
        res_fwd = ResolverIndex(_make_pool()).resolve_batch([rec_p2698, rec_p2697])
        # Reverse order (P2697 appears first)
        res_rev = ResolverIndex(_make_pool()).resolve_batch([rec_p2697, rec_p2698])

        for res in (res_fwd, res_rev):
            self.assertEqual(res.queue_items, [])
            self.assertEqual([pid for pid, _ in res.updates], ["uuid-imran-db"])
            self.assertEqual(res.updates[0][1].external_ids["wikidata"], "Q21642236")
            self.assertEqual(len(res.inserts), 1)
            self.assertEqual(res.inserts[0][1], "imran-ali-q15983366")

        # Simulated Run 2 after committing Run 1 to DB -> 0 inserts, 0 queue_items, 2 clean updates
        run2_pool = [
            ExistingPerson(
                person_id="uuid-imran-db",
                slug="imran-ali-dba4f593",
                full_name="Imran Ali",
                normalized_name="imran ali",
                cricsheet_id="dba4f593",
                wikidata_qid="Q21642236",
                external_ids={("cricsheet", "dba4f593"), ("cricinfo_key", "40560"), ("wikidata", "Q21642236")},
            ),
            ExistingPerson(
                person_id=res_fwd.inserts[0][0],
                slug="imran-ali-q15983366",
                full_name="Imran Ali",
                normalized_name="imran ali",
                wikidata_qid="Q15983366",
                external_ids={("wikidata", "Q15983366"), ("cricketarchive_key", "99999")},
            ),
        ]
        res_run2 = ResolverIndex(run2_pool).resolve_batch([rec_p2698, rec_p2697])
        self.assertEqual(res_run2.inserts, [])
        self.assertEqual(res_run2.queue_items, [])
        self.assertEqual(len(res_run2.updates), 2)

    def test_single_record_with_two_distinct_qids_queues_conflicting_self_anchors(self) -> None:
        pool = [
            ExistingPerson(
                person_id="uuid-p1",
                full_name="Test Player",
                normalized_name="test player",
                wikidata_qid="Q111",
                external_ids={("wikidata", "Q111")},
            )
        ]
        bad_rec = PersonRecord(
            full_name="Test Player",
            source_id="wikidata",
            external_ids={"wikidata": "Q111"},
            extra_external_ids=[("wikidata", "Q222")],
        )
        decision = ResolverIndex(pool).resolve_one(bad_rec)
        self.assertEqual(decision.action, "queue_review")
        self.assertEqual(decision.reason, "conflicting_self_anchors")
        self.assertEqual(decision.candidate_ids, ["uuid-p1"])

        batch_res = ResolverIndex(pool).resolve_batch([bad_rec])
        self.assertEqual(batch_res.updates, [])
        self.assertEqual(batch_res.inserts, [])
        self.assertEqual(len(batch_res.queue_items), 1)
        self.assertEqual(batch_res.queue_items[0].reason, "conflicting_self_anchors")


if __name__ == "__main__":
    unittest.main()
