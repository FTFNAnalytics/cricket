import json
from pathlib import Path
import re
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_seed_players() -> list[dict]:
    script = "import { SEED_PLAYERS } from './src/lib/seed-players.ts'; console.log(JSON.stringify(SEED_PLAYERS));"
    out = subprocess.check_output(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=str(REPO_ROOT),
        text=True,
    )
    return json.loads(out)


class TestSeedPlayersIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.players = _load_seed_players()
        cls.by_slug = {p["slug"]: p for p in cls.players}

    def test_expected_count_and_unique_slugs(self) -> None:
        self.assertEqual(len(self.players), 42)
        self.assertEqual(len(self.by_slug), 42)

    def test_zero_duplicate_external_ids_and_valid_formats(self) -> None:
        cricsheet_seen: dict[str, str] = {}
        cricinfo_seen: dict[str, str] = {}
        wikidata_seen: dict[str, str] = {}

        for p in self.players:
            slug = p["slug"]
            ext = p.get("externalIds") or {}
            if slug == "unverified-stub-cricketer":
                self.assertEqual(ext, {})
                continue

            cs_id = ext.get("cricsheetId")
            ci_id = ext.get("cricinfoId")
            wd_id = ext.get("wikidataId")

            self.assertIsNotNone(cs_id, f"{slug} missing cricsheetId")
            self.assertRegex(cs_id, r"^[0-9a-f]{8}$", f"{slug} invalid cricsheetId {cs_id!r}")
            self.assertNotIn(cs_id, cricsheet_seen, f"Duplicate cricsheetId {cs_id} on {slug} and {cricsheet_seen.get(cs_id)}")
            cricsheet_seen[cs_id] = slug

            self.assertIsNotNone(ci_id, f"{slug} missing cricinfoId")
            self.assertRegex(str(ci_id), r"^[0-9]+$", f"{slug} invalid cricinfoId {ci_id!r}")
            self.assertNotIn(str(ci_id), cricinfo_seen, f"Duplicate cricinfoId {ci_id} on {slug} and {cricinfo_seen.get(str(ci_id))}")
            cricinfo_seen[str(ci_id)] = slug

            self.assertIsNotNone(wd_id, f"{slug} missing wikidataId")
            self.assertRegex(wd_id, r"^Q[0-9]+$", f"{slug} invalid wikidataId {wd_id!r}")
            self.assertNotIn(wd_id, wikidata_seen, f"Duplicate wikidataId {wd_id} on {slug} and {wikidata_seen.get(wd_id)}")
            wikidata_seen[wd_id] = slug

        self.assertEqual(len(cricsheet_seen), 41)
        self.assertEqual(len(cricinfo_seen), 41)
        self.assertEqual(len(wikidata_seen), 41)

    def test_zero_known_wrong_person_collisions(self) -> None:
        # 3 former wrong-person hex collisions + Steve Smith restored to real hex
        jaiswal = self.by_slug["yashasvi-jaiswal"]["externalIds"]
        self.assertEqual(jaiswal["cricsheetId"], "6c19c6e5")
        self.assertNotEqual(jaiswal["cricsheetId"], "30a45b23")
        self.assertEqual(jaiswal["cricinfoId"], "1151278")

        smith = self.by_slug["steve-smith"]["externalIds"]
        self.assertEqual(smith["cricsheetId"], "30a45b23")
        self.assertEqual(smith["cricinfoId"], "267192")

        maxwell = self.by_slug["glenn-maxwell"]["externalIds"]
        self.assertEqual(maxwell["cricsheetId"], "b681e71e")
        self.assertNotEqual(maxwell["cricsheetId"], "a089f93f")
        self.assertEqual(maxwell["cricinfoId"], "325026")

        lanning = self.by_slug["meg-lanning"]["externalIds"]
        self.assertEqual(lanning["cricsheetId"], "27e003ce")
        self.assertNotEqual(lanning["cricsheetId"], "5b8c830e")
        self.assertEqual(lanning["cricinfoId"], "329336")

        # 4 fixed wrong cricinfoIds
        self.assertEqual(self.by_slug["sophie-devine"]["externalIds"]["cricinfoId"], "231740")
        self.assertEqual(self.by_slug["hayley-matthews"]["externalIds"]["cricinfoId"], "474308")
        self.assertEqual(self.by_slug["ali-khan"]["externalIds"]["cricinfoId"], "927119")
        self.assertEqual(self.by_slug["dipendra-singh-airee"]["externalIds"]["cricinfoId"], "794707")

    def test_unverified_stub_cricketer_preserved(self) -> None:
        self.assertIn("unverified-stub-cricketer", self.by_slug)
        stub = self.by_slug["unverified-stub-cricketer"]
        self.assertEqual(stub.get("stints"), [])
        self.assertEqual(stub.get("honors"), [])
        self.assertEqual(stub.get("externalIds"), {})


def _load_seed_postgres_module():
    import importlib.util

    seed_script = REPO_ROOT / "scripts" / "seed-postgres.py"
    spec = importlib.util.spec_from_file_location("seed_postgres_mod", seed_script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeCursor:
    def __init__(self, ext_ids: dict[tuple[str, str], list[str]], has_zip: bool = False) -> None:
        self.ext_ids = ext_ids
        self.has_zip = has_zip
        self._last_rows: list[tuple] = []
        self.executed_sql: list[str] = []

    def execute(self, sql: str, params=None) -> None:
        self.executed_sql.append(sql)
        if "SELECT EXISTS" in sql and "source_url LIKE '%.zip'" in sql:
            self._last_rows = [(self.has_zip,)]
        elif "source_id = 'cricsheet'" in sql and params:
            pid = str(params[0])
            self._last_rows = [(eid,) for eid in self.ext_ids.get((pid, "cricsheet"), [])]
        elif "source_id = 'cricinfo_key'" in sql and params:
            pid = str(params[0])
            self._last_rows = [(eid,) for eid in self.ext_ids.get((pid, "cricinfo_key"), [])]
        else:
            self._last_rows = []

    def fetchone(self):
        return self._last_rows[0] if self._last_rows else None

    def fetchall(self):
        return list(self._last_rows)


class TestSeedPostgresGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed_mod = _load_seed_postgres_module()

    def test_slug_collision_guard_aborts_on_conflicting_cricsheet_id(self) -> None:
        cur = _FakeCursor(
            {
                ("pid-kohli", "cricsheet"): ["ba607b88"],
                ("pid-kohli", "cricinfo_key"): ["253802"],
            }
        )
        with self.assertRaises(RuntimeError) as ctx:
            self.seed_mod.verify_no_identity_collision(
                cur,
                person_id="pid-kohli",
                slug="virat-kohli",
                cricsheet_id="deadbeef",
                cricinfo_id="88888888",
                match_kind="slug",
            )
        self.assertIn("cricsheet", str(ctx.exception))
        self.assertIn("virat-kohli", str(ctx.exception))

    def test_slug_collision_guard_aborts_on_conflicting_cricinfo_key(self) -> None:
        cur = _FakeCursor(
            {
                ("pid-kohli", "cricsheet"): ["ba607b88"],
                ("pid-kohli", "cricinfo_key"): ["253802"],
            }
        )
        with self.assertRaises(RuntimeError) as ctx:
            self.seed_mod.verify_no_identity_collision(
                cur,
                person_id="pid-kohli",
                slug="virat-kohli",
                cricsheet_id=None,
                cricinfo_id="88888888",
                match_kind="slug",
            )
        self.assertIn("cricinfo_key", str(ctx.exception))
        self.assertIn("virat-kohli", str(ctx.exception))

    def test_cricsheet_branch_collision_guard_aborts_on_conflicting_cricinfo_key(self) -> None:
        cur = _FakeCursor(
            {
                ("pid-kohli", "cricsheet"): ["ba607b88"],
                ("pid-kohli", "cricinfo_key"): ["253802"],
            }
        )
        with self.assertRaises(RuntimeError) as ctx:
            self.seed_mod.verify_no_identity_collision(
                cur,
                person_id="pid-kohli",
                slug="virat-kohli",
                cricsheet_id="ba607b88",
                cricinfo_id="99999999",
                match_kind="cricsheet_id",
            )
        self.assertIn("cricinfo_key", str(ctx.exception))

    def test_collision_guard_allows_matching_ids_and_stub_without_ids(self) -> None:
        cur = _FakeCursor(
            {
                ("pid-kohli", "cricsheet"): ["ba607b88"],
                ("pid-kohli", "cricinfo_key"): ["253802"],
            }
        )
        # Exact match passes cleanly
        self.seed_mod.verify_no_identity_collision(
            cur,
            person_id="pid-kohli",
            slug="virat-kohli",
            cricsheet_id="ba607b88",
            cricinfo_id="253802",
            match_kind="cricsheet_id",
        )
        # Stub player with no IDs passes cleanly
        self.seed_mod.verify_no_identity_collision(
            cur,
            person_id="pid-stub",
            slug="unverified-stub-cricketer",
            cricsheet_id=None,
            cricinfo_id=None,
            match_kind="slug",
        )

    def test_detect_has_cricsheet_data_checks_zip_competition_seasons(self) -> None:
        pilot_cur = _FakeCursor({}, has_zip=False)
        self.assertFalse(self.seed_mod.detect_has_cricsheet_data(pilot_cur))
        self.assertTrue(any("source_url LIKE '%.zip'" in s for s in pilot_cur.executed_sql))

        live_cur = _FakeCursor({}, has_zip=True)
        self.assertTrue(self.seed_mod.detect_has_cricsheet_data(live_cur))


if __name__ == "__main__":
    unittest.main()
