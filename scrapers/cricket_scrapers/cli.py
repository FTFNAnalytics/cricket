"""CLI entry point for The Long Road: Cricket ingestion waves (Wave A, Wave B, Wave C, Honors, U19, Bulk Wikidata)."""

from __future__ import annotations

import argparse
import os
import sys
import time

from .adapters import (
    cricsheet_domestic,
    cricsheet_franchises,
    cricsheet_honors,
    cricsheet_intl,
    cricsheet_people,
    u19_world_cups,
    wikidata_bulk,
)
from .cache import SnapshotCache
from .loader import PostgresLoader


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cricket-scrapers",
        description="The Long Road: Cricket — Open Cricsheet, Wikimedia U19 & Wikidata ingestion CLI",
    )
    parser.add_argument(
        "wave",
        choices=[
            "people",
            "intl",
            "franchises",
            "domestic",
            "honors",
            "wikidata",
            "wikidata-bulk",
            "u19",
            "enrich",
            "all",
        ],
        help="Ingestion wave to execute",
    )
    parser.add_argument("--cache-dir", default=".raw_cache", help="Path to SHA-256 snapshot cache directory")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""), help="PostgreSQL connection string")
    parser.add_argument("--bundles", nargs="*", help="Filter international bundle keys")
    parser.add_argument("--leagues", nargs="*", help="Filter franchise league keys")
    parser.add_argument("--circuits", nargs="*", help="Filter domestic circuit keys")
    parser.add_argument("--u19-years", nargs="*", type=int, help="Filter U19 World Cup years")
    parser.add_argument("--wikidata-limit", type=int, default=400, help="Max indexable players per Wikidata P2697 sweep")
    parser.add_argument("--force", action="store_true", help="Force re-download ignoring snapshot cache")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Conditionally refresh Cricsheet snapshots via If-Modified-Since / ETag (sequential)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Parse & aggregate without writing to PostgreSQL")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cache = SnapshotCache(args.cache_dir)
    results = []

    if args.wave in {"people", "all"}:
        results.append(cricsheet_people.run(cache=cache, force=args.force, refresh=args.refresh))
    if args.wave in {"intl", "all"}:
        results.append(cricsheet_intl.run(cache=cache, bundles=args.bundles, force=args.force, refresh=args.refresh))
    if args.wave in {"franchises", "all"}:
        results.append(cricsheet_franchises.run(cache=cache, leagues=args.leagues, force=args.force, refresh=args.refresh))
    if args.wave in {"domestic", "all"}:
        results.append(cricsheet_domestic.run(cache=cache, circuits=args.circuits, force=args.force, refresh=args.refresh))
    if args.wave in {"honors", "all"}:
        results.append(cricsheet_honors.run(cache=cache, force=args.force, refresh=args.refresh))

    for res in results:
        aliases = getattr(res, "aliases", None) or []
        venues = getattr(res, "venues", None) or []
        extra_str = f" aliases={len(aliases)} venues={len(venues)}" if (aliases or venues) else ""
        print(
            f"[{res.adapter_name}] people={len(res.people)} seasons={len(res.competition_seasons)} "
            f"player_seasons={len(res.player_seasons)} honors={len(res.honors)}{extra_str}"
        )

    if args.dry_run or not args.database_url:
        print("Dry run complete (DATABASE_URL unset or --dry-run specified).")
        return 0

    loader = PostgresLoader(args.database_url)
    for res in results:
        if res.people:
            psummary = loader.upsert_people(res.people)
            if res.adapter_name == "cricsheet_people":
                print(
                    f"[cricsheet_people] persons_upserted={psummary.persons_upserted} "
                    f"external_ids_upserted={psummary.external_ids_upserted}"
                )
        aliases = getattr(res, "aliases", None) or []
        if aliases:
            a_cnt = loader.upsert_person_aliases(aliases)
            print(f"[{res.adapter_name}] aliases_inserted={a_cnt}")
        venues = getattr(res, "venues", None) or []
        if venues:
            v_cnt = loader.upsert_venues(venues)
            print(f"[{res.adapter_name}] venues_upserted={v_cnt}")
        if res.competition_seasons:
            loader.upsert_competition_seasons(res.competition_seasons)
        if res.player_seasons:
            loader.upsert_player_seasons(res.player_seasons)
        if res.honors:
            inserted = loader.insert_honors(res.honors)
            if res.adapter_name == "cricsheet_honors":
                print(f"[cricsheet_honors] inserted={inserted}")

    if args.wave in {"intl", "franchises", "domestic", "enrich", "all"}:
        enrichment = loader.enrich_persons_from_stints()
        print(f"[enrich_persons_from_stints] {enrichment}")

    loader.refresh_materialized_views()

    if args.wave in {"wikidata", "all"}:
        targets = loader.fetch_wikidata_cricinfo_targets(limit=args.wikidata_limit, only_without_qid=True)
        if targets:
            items = list(targets.items())
            total_enriched = 0
            failed_batches = 0
            for idx in range(0, len(items), 200):
                batch = dict(items[idx : idx + 200])
                try:
                    people = wikidata_bulk.fetch_bio_batch_with_handedness(batch, cache=cache, force=args.force)
                    if people:
                        loader.upsert_people(people)
                        total_enriched += len(people)
                except Exception as exc:  # noqa: BLE001
                    failed_batches += 1
                    print(f"[wikidata_bio_sweep] batch {idx} warning: {exc}", flush=True)
                if (idx // 200 + 1) % 10 == 0:
                    print(
                        f"[wikidata_bio_sweep] progress={min(idx + 200, len(items))}/{len(items)} enriched={total_enriched}",
                        flush=True,
                    )
                time.sleep(0.15)
            print(
                f"[wikidata_bio_sweep] DONE enriched={total_enriched} via P2697 (targets={len(targets)}, failed_batches={failed_batches})",
                flush=True,
            )
            loader.refresh_materialized_views()

    if args.wave in {"wikidata-bulk", "all"}:
        cid_map = loader.fetch_cricinfo_to_cricsheet_map()
        schools = wikidata_bulk.fetch_bulk_schools(cache=cache, force=args.force)
        s_stats = loader.apply_school_links(schools)
        print(f"[wikidata_schools_P69] fetched={len(schools)} {s_stats}")

        affs, metas, _ = wikidata_bulk.fetch_bulk_domestic_and_clubs(cache=cache, force=args.force)
        c_stats = loader.apply_club_affiliations(affs, metas)
        print(f"[wikidata_clubs_ranji_P54] fetched={len(affs)} {c_stats}")

        wd_honors = wikidata_bulk.fetch_bulk_honors(cache=cache, cricinfo_to_cricsheet=cid_map, force=args.force)
        h_inserted = loader.insert_honors(wd_honors)
        print(f"[wikidata_honors_P166] fetched={len(wd_honors)} inserted={h_inserted}")
        loader.refresh_materialized_views()

    if args.wave in {"u19", "all"}:
        qid_map = loader.fetch_qid_to_cricsheet_map()
        u19_res, unmatched = u19_world_cups.run_wikimedia_u19(
            cache=cache,
            qid_to_cricsheet=qid_map,
            years=args.u19_years,
            force=args.force,
        )
        loader.upsert_competition_seasons(u19_res.competition_seasons)
        loader.upsert_player_seasons(u19_res.player_seasons)
        h_cnt = loader.insert_honors(u19_res.honors)
        print(
            f"[u19_world_cups] cohorts={len(u19_res.competition_seasons)} "
            f"matched_stints={len(u19_res.player_seasons)} honors_inserted={h_cnt} unmatched_links={unmatched}"
        )
        loader.refresh_materialized_views()

    print("PostgreSQL load & refresh_cricket_materialized_views() complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
