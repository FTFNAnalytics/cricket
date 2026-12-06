"""CLI entry point for The Long Road: Cricket ingestion waves (Wave A, Wave B, Wave C)."""

from __future__ import annotations

import argparse
import os
import sys

from .adapters import (
    cricsheet_domestic,
    cricsheet_franchises,
    cricsheet_intl,
    cricsheet_people,
    wikidata_origins,
)
from .cache import SnapshotCache
from .loader import PostgresLoader


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cricket-scrapers",
        description="The Long Road: Cricket — Open Cricsheet & Wikidata ingestion CLI",
    )
    parser.add_argument(
        "wave",
        choices=["people", "intl", "franchises", "domestic", "wikidata", "enrich", "all"],
        help="Ingestion wave to execute",
    )
    parser.add_argument(
        "--cache-dir",
        default=".raw_cache",
        help="Path to SHA-256 snapshot cache directory",
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        help="PostgreSQL connection string (omit for dry-run)",
    )
    parser.add_argument("--bundles", nargs="*", help="Filter international bundle keys (e.g. tests_male odis_female)")
    parser.add_argument("--leagues", nargs="*", help="Filter franchise league keys (e.g. ipl wpl bbl mlc)")
    parser.add_argument("--circuits", nargs="*", help="Filter domestic circuit keys (e.g. sheffield_shield county_championship)")
    parser.add_argument("--wikidata-limit", type=int, default=150, help="Max indexable players per Wikidata SPARQL batch")
    parser.add_argument("--force", action="store_true", help="Force re-download ignoring snapshot cache")
    parser.add_argument("--dry-run", action="store_true", help="Parse & aggregate without writing to PostgreSQL")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cache = SnapshotCache(args.cache_dir)
    results = []

    if args.wave in {"people", "all"}:
        results.append(cricsheet_people.run(cache=cache, force=args.force))
    if args.wave in {"intl", "all"}:
        results.append(cricsheet_intl.run(cache=cache, bundles=args.bundles, force=args.force))
    if args.wave in {"franchises", "all"}:
        results.append(cricsheet_franchises.run(cache=cache, leagues=args.leagues, force=args.force))
    if args.wave in {"domestic", "all"}:
        results.append(cricsheet_domestic.run(cache=cache, circuits=args.circuits, force=args.force))

    for res in results:
        print(
            f"[{res.adapter_name}] people={len(res.people)} seasons={len(res.competition_seasons)} "
            f"player_seasons={len(res.player_seasons)} honors={len(res.honors)}"
        )

    if args.dry_run or not args.database_url:
        print("Dry run complete (DATABASE_URL unset or --dry-run specified).")
        return 0

    loader = PostgresLoader(args.database_url)
    for res in results:
        if res.people:
            loader.upsert_people(res.people)
        if res.competition_seasons:
            loader.upsert_competition_seasons(res.competition_seasons)
        if res.player_seasons:
            loader.upsert_player_seasons(res.player_seasons)
        if res.honors:
            loader.insert_honors(res.honors)

    if args.wave in {"intl", "franchises", "domestic", "enrich", "all"}:
        enrichment = loader.enrich_persons_from_stints()
        print(f"[enrich_persons_from_stints] {enrichment}")

    loader.refresh_materialized_views()

    if args.wave in {"wikidata", "all"}:
        targets = loader.fetch_wikidata_cricinfo_targets(limit=args.wikidata_limit)
        if targets:
            items = list(targets.items())
            total_enriched = 0
            for idx in range(0, len(items), 80):
                batch = dict(items[idx : idx + 80])
                wres = wikidata_origins.run_by_cricinfo(cache=cache, cricinfo_to_cricsheet=batch, force=args.force)
                if wres.people:
                    loader.upsert_people(wres.people)
                    total_enriched += len(wres.people)
            print(f"[wikidata_origins] enriched={total_enriched} via P2697 (targets={len(targets)})")
            loader.refresh_materialized_views()

    print("PostgreSQL load & refresh_cricket_materialized_views() complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
