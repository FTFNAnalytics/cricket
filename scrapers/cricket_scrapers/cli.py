"""CLI entry point for The Long Road: Cricket ingestion waves (Cricsheet, Wikidata CC0 Bulk Registry, U19, Associates)."""

from __future__ import annotations

import argparse
import os
import sys
import time

from .adapters import (
    associate_nations,
    cricsheet_domestic,
    cricsheet_franchises,
    cricsheet_honors,
    cricsheet_intl,
    cricsheet_people,
    internet_archive_pd,
    u19_world_cups,
    wikidata_bulk,
    wikipedia_caps,
    wikipedia_infobox,
    wikipedia_lists,
    wikipedia_multilingual,
    wikipedia_prose_teams,
    wikisource_pd,
)
from .cache import SnapshotCache
from .loader import PostgresLoader


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cricket-scrapers",
        description="The Long Road: Cricket — Open Cricsheet, Wikimedia U19, Associates, Wikidata CC0, Wikipedia Lists/Prose/Multilingual & Public Domain OCR CLI",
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
            "wikidata-delta",
            "venues-enrich",
            "wikipedia-infobox",
            "wikipedia-caps",
            "wikipedia-lists",
            "wikipedia-prose",
            "wikipedia-multilingual",
            "erq-audit",
            "public-domain-ocr",
            "wikisource-pd",
            "u19",
            "associates",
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
    parser.add_argument("--wikidata-limit", type=int, default=400, help="Max players per targeted Wikidata P2697 sweep (<=0 for unlimited)")
    parser.add_argument("--infobox-limit", type=int, default=0, help="Max enwiki sitelinks to harvest in wikipedia-infobox (<=0 for unlimited)")
    parser.add_argument("--prose-limit", type=int, default=0, help="Max target QIDs to harvest in wikipedia-prose (<=0 for unlimited)")
    parser.add_argument("--bio-enrich-limit", type=int, default=2500, help="Max gap QIDs for localized infobox fetch in wikipedia-multilingual")
    parser.add_argument("--caps-nations", nargs="*", help="Filter canonical nations for wikipedia-caps")
    parser.add_argument("--caps-limit", type=int, default=0, help="Max discovered cap list pages to parse in wikipedia-caps (<=0 for unlimited)")
    parser.add_argument("--lists-limit", type=int, default=0, help="Max team list pages to parse in wikipedia-lists (<=0 for unlimited)")
    parser.add_argument("--squads-limit", type=int, default=0, help="Max squad pages to parse in wikipedia-lists (<=0 for unlimited)")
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
        if args.wave == "associates":
            print(
                f"[associate_nations] configured_associates={len(associate_nations.ASSOCIATE_TEAM_CODES)} (dry-run)"
            )
        if args.wave == "wikipedia-infobox":
            ib_res = wikipedia_infobox.run(
                cache=cache,
                limit=args.infobox_limit,
                force=args.force,
            )
            print(
                f"[wikipedia_infobox] requested={ib_res.pages_requested} fetched={ib_res.pages_fetched} "
                f"infoboxes={ib_res.pages_with_infobox} career_totals={len(ib_res.career_totals)} "
                f"clubs={len(ib_res.club_stints)} (dry-run)"
            )
        if args.wave == "wikipedia-caps":
            cap_res = wikipedia_caps.run(
                cache=cache,
                nations=args.caps_nations,
                limit=args.caps_limit,
                force=args.force,
            )
            print(
                f"[wikipedia_caps] discovered={cap_res.pages_discovered} fetched={cap_res.pages_fetched} "
                f"parsed={cap_res.rows_parsed} matched={cap_res.rows_matched_db} (dry-run)"
            )
        if args.wave == "wikipedia-lists":
            wl_res = wikipedia_lists.run(
                cache=cache,
                list_limit=args.lists_limit,
                squad_limit=args.squads_limit,
                force=args.force,
            )
            print(
                f"[wikipedia_lists] lists={wl_res.track_a_lists_parsed} squads={wl_res.track_b_squads_parsed} "
                f"new_wd={wl_res.new_wikidata_cricketers} new_hist={wl_res.new_redlink_or_unlinked_cricketers} "
                f"stints={wl_res.roster_stints_emitted} (dry-run)"
            )
        if args.wave == "public-domain-ocr":
            pd_res = internet_archive_pd.run(cache=cache, force=args.force)
            print(
                f"[public_domain_ocr] volumes={pd_res.volumes_processed} failed={pd_res.volumes_failed} "
                f"unique={pd_res.unique_ocr_players} emitted={pd_res.new_players_emitted} (dry-run)"
            )
        if args.wave == "venues-enrich":
            venue_bindings = wikidata_bulk.fetch_bulk_venue_countries(cache=cache, force=args.force)
            print(f"[wikidata_venues] bindings={len(venue_bindings)} (dry-run)")
        if args.wave == "wikipedia-prose":
            sitelinks = wikidata_bulk.load_enwiki_sitelinks(cache.root)
            print(f"[wikipedia_prose] cached_sitelinks={len(sitelinks)} prose_limit={args.prose_limit} (dry-run)")
        if args.wave == "wikidata-delta":
            sitelinks = wikidata_bulk.load_enwiki_sitelinks(cache.root)
            print(f"[wikidata_delta] cached_sitelinks={len(sitelinks)} (dry-run)")
        if args.wave == "wikipedia-multilingual":
            print(
                f"[wikipedia_multilingual] bio_enrich_limit={args.bio_enrich_limit} "
                f"langs={len(wikipedia_multilingual.MULTILINGUAL_WIKIS)} "
                f"alias_only={len(wikipedia_multilingual.ALIAS_ONLY_WIKIS)} (dry-run)"
            )
        if args.wave == "wikisource-pd":
            ws_res = wikisource_pd.run(cache=cache, force=args.force)
            print(
                f"[wikisource_pd] scanned={ws_res.pages_scanned} emitted={ws_res.new_players_emitted} (dry-run)"
            )
        if args.wave == "erq-audit":
            print("[erq_audit] dry-run (no database writes)")
        print("Dry run complete (DATABASE_URL unset or --dry-run specified).")
        return 0

    loader = PostgresLoader(args.database_url)
    for res in results:
        if res.people:
            psummary = loader.upsert_people(res.people)
            if res.adapter_name == "cricsheet_people":
                print(
                    f"[cricsheet_people] persons_upserted={psummary.persons_upserted} "
                    f"external_ids_upserted={psummary.external_ids_upserted} "
                    f"queued={psummary.queued_for_review}"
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

    if results or args.wave == "enrich":
        loader.refresh_materialized_views()

    if args.wave == "wikidata":
        targets = loader.fetch_wikidata_cricinfo_targets(
            limit=args.wikidata_limit if args.wikidata_limit > 0 else None,
            only_without_qid=False,
        )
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
        existing_cids, db_ctx = loader.fetch_existing_db_context_for_wikidata()
        sweep = wikidata_bulk.fetch_bulk_cricketer_registry(
            cache=cache,
            existing_cricinfo_ids=existing_cids,
            existing_db_context=db_ctx,
            force=args.force,
        )
        existing_sitelinks = wikidata_bulk.load_enwiki_sitelinks(cache.root)
        merged_sitelinks = dict(existing_sitelinks)
        merged_sitelinks.update(sweep.enwiki_sitelinks)
        sitelinks_path = wikidata_bulk.write_enwiki_sitelinks(
            cache.root,
            merged_sitelinks,
            sweep.p2697_sitelink_count,
            sweep.p2698_only_sitelink_count,
            p106_only_count=sweep.p106_only_sitelink_count,
        )
        print(
            f"[wikidata_registry] fetched={len(sweep.people)} collisions={len(sweep.collisions)} "
            f"enwiki_sitelinks={len(merged_sitelinks)} (bulk={len(sweep.enwiki_sitelinks)}, p106_only={sweep.p106_only_sitelink_count}) ({sitelinks_path})",
            flush=True,
        )
        reg_summary = loader.upsert_people(sweep.people)
        print(
            f"[wikidata_registry_load] persons_upserted={reg_summary.persons_upserted} "
            f"external_ids_upserted={reg_summary.external_ids_upserted} "
            f"queued_for_review={reg_summary.queued_for_review}",
            flush=True,
        )

        schools = wikidata_bulk.fetch_bulk_schools(cache=cache, force=args.force)
        s_stats = loader.apply_school_links(schools)
        print(f"[wikidata_schools_P69] fetched={len(schools)} {s_stats}", flush=True)

        affs, metas, _ = wikidata_bulk.fetch_bulk_domestic_and_clubs(
            cache=cache,
            force=args.force,
            p54_by_qid=sweep.p54_by_qid,
            qid_to_cricinfo=sweep.qid_to_cricinfo,
        )
        c_stats = loader.apply_club_affiliations(affs, metas)
        print(f"[wikidata_clubs_domestic_P54] fetched={len(affs)} competitions={len(metas)} {c_stats}", flush=True)

        cid_map = loader.fetch_cricinfo_to_cricsheet_map()
        qid_cs_map = loader.fetch_qid_to_cricsheet_map()
        wd_honors = wikidata_bulk.fetch_bulk_honors(
            cache=cache,
            cricinfo_to_cricsheet=cid_map,
            qid_to_cricsheet=qid_cs_map,
            force=args.force,
        )
        h_inserted = loader.insert_honors(wd_honors)
        print(f"[wikidata_honors_P166] fetched={len(wd_honors)} inserted={h_inserted}", flush=True)

        enrichment = loader.enrich_persons_from_stints()
        print(f"[enrich_after_wikidata] {enrichment}", flush=True)
        loader.refresh_materialized_views()

    if args.wave in {"venues-enrich", "wikidata-bulk", "all"}:
        db_venues = loader.fetch_venues_for_enrichment()
        venue_bindings = wikidata_bulk.fetch_bulk_venue_countries(cache=cache, force=args.force)
        venue_updates = wikidata_bulk.match_venues_to_wikidata_countries(db_venues, venue_bindings)
        venues_updated = loader.apply_venue_countries(venue_updates)
        distinct_countries = len({country for country, _ in venue_updates.values()})
        print(
            f"[wikidata_venues] db_venues={len(db_venues)} bindings={len(venue_bindings)} "
            f"matched={len(venue_updates)} distinct_countries={distinct_countries} updated={venues_updated}",
            flush=True,
        )

    if args.wave == "wikidata-delta":
        sitelinks = wikidata_bulk.load_enwiki_sitelinks(cache.root)
        existing_qids = loader.fetch_all_wikidata_qids()
        existing_cids = loader.fetch_all_external_ids("cricinfo_key")
        existing_cas = loader.fetch_all_external_ids("cricketarchive_key")
        existing_norm_dobs = loader.fetch_existing_norm_dob_keys()
        delta = wikidata_bulk.fetch_targeted_wikidata_delta(
            cache=cache,
            existing_qids=existing_qids,
            existing_cricinfo_ids=existing_cids,
            existing_ca_ids=existing_cas,
            existing_norm_dobs=existing_norm_dobs,
            known_enwiki_sitelinks=sitelinks,
            force=args.force,
        )
        p_sum = loader.upsert_people(delta.people) if delta.people else None
        erq_ins = loader.queue_erq_candidates(delta.erq_candidates) if delta.erq_candidates else 0
        if delta.new_enwiki_sitelinks:
            sl_file = cache.root / "wikidata_enwiki_sitelinks.json"
            prior_p2697, prior_p2698, prior_p106 = 0, 0, 0
            if sl_file.is_file():
                try:
                    import json as _json
                    raw_sl = _json.loads(sl_file.read_text(encoding="utf-8"))
                    prior_p2697 = int(raw_sl.get("p2697_count") or 0)
                    prior_p2698 = int(raw_sl.get("p2698_only_count") or 0)
                    prior_p106 = int(raw_sl.get("p106_only_count") or 0)
                except Exception:  # noqa: BLE001
                    pass
            merged_sl = dict(sitelinks)
            merged_sl.update(delta.new_enwiki_sitelinks)
            truly_new_p106 = len(set(delta.new_enwiki_sitelinks) - set(sitelinks))
            wikidata_bulk.write_enwiki_sitelinks(
                cache.root,
                merged_sl,
                p2697_count=prior_p2697,
                p2698_only_count=prior_p2698,
                p106_only_count=prior_p106 + truly_new_p106,
            )
        recomp = loader.recompute_competition_season_players_tracked()
        print(
            f"[wikidata_delta] stats={delta.stats} people_emitted={len(delta.people)} "
            f"persons_upserted={p_sum.persons_upserted if p_sum else 0} "
            f"loader_erq={p_sum.queued_for_review if p_sum else 0} delta_erq_inserted={erq_ins} "
            f"new_sitelinks={len(delta.new_enwiki_sitelinks)} players_tracked_recomputed={recomp}",
            flush=True,
        )
        loader.refresh_materialized_views()

    if args.wave in {"u19", "all"}:
        qid_map = loader.fetch_qid_to_cricsheet_map()
        known_qids = loader.fetch_all_wikidata_qids()
        qid_birth_years = loader.fetch_qid_to_birth_year_map()
        u19_res, unmatched = u19_world_cups.run_wikimedia_u19(
            cache=cache,
            qid_to_cricsheet=qid_map,
            years=args.u19_years,
            force=args.force,
            known_qids=known_qids,
            qid_to_birth_year=qid_birth_years,
        )
        loader.upsert_competition_seasons(u19_res.competition_seasons)
        loader.upsert_player_seasons(u19_res.player_seasons)
        h_cnt = loader.insert_honors(u19_res.honors)
        recomp = loader.recompute_competition_season_players_tracked()
        print(
            f"[u19_world_cups] cohorts={len(u19_res.competition_seasons)} "
            f"matched_stints={len(u19_res.player_seasons)} honors_inserted={h_cnt} "
            f"unmatched_links={unmatched} players_tracked_recomputed={recomp}",
            flush=True,
        )
        u19_enrich = loader.enrich_persons_from_stints(skip_roles=True)
        print(f"[enrich_after_u19] {u19_enrich}", flush=True)
        loader.refresh_materialized_views()

    if args.wave in {"associates", "all"}:
        assoc_stats = associate_nations.sync_associate_nations(loader)
        print(f"[associate_nations] {assoc_stats}", flush=True)
        loader.refresh_materialized_views()

    if args.wave in {"wikipedia-infobox", "all"}:
        qid_ctx = loader.fetch_qid_enrichment_context()
        ib_res = wikipedia_infobox.run(
            cache=cache,
            qid_context=qid_ctx,
            limit=args.infobox_limit,
            force=args.force,
        )
        enr_stats = loader.apply_infobox_enrichment(ib_res.enrichments, qid_context=qid_ctx)
        ct_stats = loader.upsert_career_totals(ib_res.career_totals)
        club_stats = loader.apply_infobox_clubs(ib_res.club_stints, ib_res.competition_seasons)
        if args.infobox_limit > 0 or ib_res.batches_failed > 0:
            roles_v2_updated = 0
            print(
                f"[wikipedia_infobox] skipping global derive_roles_from_stats "
                f"(infobox_limit={args.infobox_limit}, failed_batches={ib_res.batches_failed})",
                flush=True,
            )
        else:
            roles_v2_updated = loader.derive_roles_from_stats(
                exclude_qids=ib_res.explicit_role_qids,
                skip_wikipedia_enriched=False,
            )
        post_ib_enrich = loader.enrich_persons_from_stints(skip_roles=True)
        recomp = loader.recompute_competition_season_players_tracked()
        print(
            f"[wikipedia_infobox] requested={ib_res.pages_requested} fetched={ib_res.pages_fetched} "
            f"infoboxes={ib_res.pages_with_infobox} missing={ib_res.pages_missing} "
            f"skipped_redir={ib_res.pages_skipped_redirect} failed_batches={ib_res.batches_failed} "
            f"enrichment={enr_stats} career_totals={ct_stats} clubs={club_stats} "
            f"roles_v2_updated={roles_v2_updated} post_enrich={post_ib_enrich} "
            f"players_tracked_recomputed={recomp}",
            flush=True,
        )
        loader.refresh_materialized_views()

    if args.wave in {"wikipedia-caps", "all"}:
        qid_gender = loader.fetch_qid_to_gender_map()
        cap_res = wikipedia_caps.run(
            cache=cache,
            qid_to_gender=qid_gender,
            nations=args.caps_nations,
            limit=args.caps_limit,
            force=args.force,
        )
        cap_stats = loader.upsert_cap_honors(cap_res.records)
        print(
            f"[wikipedia_caps] discovered={cap_res.pages_discovered} fetched={cap_res.pages_fetched} "
            f"parsed={cap_res.rows_parsed} matched={cap_res.rows_matched_db} "
            f"local_sl={cap_res.local_sitelink_hits} api_pp={cap_res.api_pageprops_hits} "
            f"disambig_rej={cap_res.disambiguation_rejected} gender_skip={cap_res.gender_mismatch_skipped} "
            f"dup_cap_skip={cap_res.duplicate_cap_skipped} unmatched={cap_res.unmatched_or_missing_qid} "
            f"db={cap_stats}",
            flush=True,
        )
        loader.refresh_materialized_views()

    if args.wave == "wikipedia-lists":
        existing_qids = loader.fetch_all_wikidata_qids()
        blocked_qids = loader.fetch_blocked_collision_qids()
        existing_norms = loader.fetch_existing_norm_names_with_years()
        qid_gender = loader.fetch_qid_to_gender_map()
        wl_res = wikipedia_lists.run(
            cache=cache,
            existing_qids=existing_qids,
            existing_norm_names=existing_norms,
            existing_qid_gender=qid_gender,
            blocked_collision_qids=blocked_qids,
            list_limit=args.lists_limit,
            squad_limit=args.squads_limit,
            force=args.force,
        )
        p_sum = loader.upsert_people(wl_res.people) if wl_res.people else None
        if wl_res.competition_seasons:
            loader.upsert_competition_seasons(wl_res.competition_seasons)
        ps_sum = loader.upsert_player_seasons(wl_res.player_seasons) if wl_res.player_seasons else None
        recomp = loader.recompute_competition_season_players_tracked()
        print(
            f"[wikipedia_lists] lists={wl_res.track_a_lists_parsed} squads={wl_res.track_b_squads_parsed} "
            f"blue_resolved={wl_res.blue_links_resolved} new_wd={wl_res.new_wikidata_cricketers} "
            f"new_hist={wl_res.new_redlink_or_unlinked_cricketers} new_sitelinks={len(wl_res.new_enwiki_sitelinks)} "
            f"persons_upserted={p_sum.persons_upserted if p_sum else 0} "
            f"stints_upserted={ps_sum.player_seasons_upserted if ps_sum else 0} "
            f"players_tracked_recomputed={recomp}",
            flush=True,
        )
        loader.refresh_materialized_views()

    if args.wave == "public-domain-ocr":
        existing_norms = loader.fetch_existing_norm_names_with_years()
        safe_places: set[str] = set()
        with loader._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                WITH known_surnames AS (
                  SELECT DISTINCT LOWER(REGEXP_REPLACE(full_name, '^.*\\s+', '')) AS sur
                  FROM persons
                  WHERE id IN (
                    SELECT person_id FROM person_external_ids WHERE source_id IN ('cricsheet', 'wikidata')
                  )
                ),
                all_cities AS (
                  SELECT DISTINCT LOWER(TRIM(birth_city)) AS city FROM persons WHERE birth_city ~ '^[A-Za-z]{4,20}$'
                  UNION
                  SELECT DISTINCT LOWER(TRIM(city)) FROM venues WHERE city ~ '^[A-Za-z]{4,20}$'
                )
                SELECT c.city
                FROM all_cities c
                LEFT JOIN known_surnames s ON s.sur = c.city
                WHERE s.sur IS NULL
                """
            )
            safe_places = {str(r[0]) for r in cur.fetchall() if r[0]}
            cur.execute(
                """
                WITH ps_yr AS (
                  SELECT
                    person_id,
                    MIN(season_start_year) FILTER (
                      WHERE season_start_year >= 1700 AND season_start_year <> 1800 AND source_id <> 'wikidata'
                    ) AS first_yr
                  FROM player_seasons
                  GROUP BY person_id
                )
                SELECT
                  p.normalized_name,
                  p.nationality,
                  COALESCE(
                    CASE WHEN p.birth_date IS NOT NULL THEN EXTRACT(YEAR FROM p.birth_date)::int + 22 ELSE NULL END,
                    py.first_yr
                  ) AS est_yr
                FROM persons p
                LEFT JOIN ps_yr py ON py.person_id = p.id
                WHERE (p.birth_date IS NOT NULL AND EXTRACT(YEAR FROM p.birth_date) <= 1910)
                   OR (py.first_yr IS NOT NULL AND py.first_yr <= 1928)
                UNION
                SELECT
                  pa.normalized_alias,
                  p.nationality,
                  COALESCE(
                    CASE WHEN p.birth_date IS NOT NULL THEN EXTRACT(YEAR FROM p.birth_date)::int + 22 ELSE NULL END,
                    py.first_yr
                  ) AS est_yr
                FROM person_aliases pa
                JOIN persons p ON p.id = pa.person_id
                LEFT JOIN ps_yr py ON py.person_id = p.id
                WHERE pa.normalized_alias ~ '^[a-z][a-z ''-]+$'
                  AND (
                    (p.birth_date IS NOT NULL AND EXTRACT(YEAR FROM p.birth_date) <= 1910)
                    OR (py.first_yr IS NOT NULL AND py.first_yr <= 1928)
                  )
                """
            )
            existing_ia_players = [
                (str(r[0]), str(r[1]), int(r[2]) if r[2] is not None else None)
                for r in cur.fetchall()
                if r[0] and r[1]
            ]
        pd_res = internet_archive_pd.run(
            cache=cache,
            existing_norm_names=existing_norms,
            force=args.force,
            use_hocr=True,
            place_stopwords=frozenset(safe_places),
            existing_ia_players=existing_ia_players,
        )
        p_sum = loader.upsert_people(pd_res.people) if pd_res.people else None
        if pd_res.competition_seasons:
            loader.upsert_competition_seasons(pd_res.competition_seasons)
        ps_sum = loader.upsert_player_seasons(pd_res.player_seasons) if pd_res.player_seasons else None
        recomp = loader.recompute_competition_season_players_tracked()
        print(
            f"[public_domain_ocr] volumes={pd_res.volumes_processed} failed={pd_res.volumes_failed} "
            f"hocr={pd_res.volumes_hocr} djvu_fallback={pd_res.volumes_djvu_fallback} "
            f"goog_skipped={pd_res.volumes_goog_skipped} "
            f"unique_ocr={pd_res.unique_ocr_players} emitted={pd_res.new_players_emitted} "
            f"persons_upserted={p_sum.persons_upserted if p_sum else 0} "
            f"stints_upserted={ps_sum.player_seasons_upserted if ps_sum else 0} "
            f"players_tracked_recomputed={recomp}",
            flush=True,
        )
        loader.refresh_materialized_views()

    if args.wave == "wikipedia-prose":
        sitelinks = wikidata_bulk.load_enwiki_sitelinks(cache.root)
        title_to_owner_qid = {v: k for k, v in sitelinks.items()}
        raw_targets = loader.fetch_prose_targets()
        targets = [
            {**t, "title": sitelinks[t["qid"]]}
            for t in raw_targets
            if t["qid"] in sitelinks
        ]
        schools_map = loader.fetch_school_name_map()
        pr_res = wikipedia_prose_teams.run(
            cache=cache,
            targets=targets,
            known_school_slug_by_name=schools_map,
            title_to_owner_qid=title_to_owner_qid,
            limit=args.prose_limit,
            force=args.force,
        )
        bio_stats = loader.apply_prose_bio_updates(pr_res.bio_updates) if pr_res.bio_updates else {}
        if pr_res.competition_seasons:
            loader.upsert_competition_seasons(pr_res.competition_seasons)
        ps_sum = loader.upsert_player_seasons(pr_res.player_seasons) if pr_res.player_seasons else None
        post_stats = loader.enrich_persons_from_stints(skip_roles=True)
        recomp = loader.recompute_competition_season_players_tracked()
        print(
            f"[wikipedia_prose] targets={pr_res.targets_requested} fetched={pr_res.pages_fetched} "
            f"redir_lists_skip={pr_res.redirects_to_lists_skipped} failed={pr_res.failed_batches} "
            f"stints_emitted={pr_res.stints_emitted} stints_upserted={ps_sum.player_seasons_upserted if ps_sum else 0} "
            f"bio={bio_stats} post_enrich={post_stats} players_tracked_recomputed={recomp}",
            flush=True,
        )
        loader.refresh_materialized_views()

    if args.wave == "wikipedia-multilingual":
        existing_qids = loader.fetch_all_wikidata_qids()
        gap_qids = loader.fetch_bio_gap_qids()
        ml_res = wikipedia_multilingual.run(
            cache=cache,
            existing_qids=existing_qids,
            bio_gap_qids=gap_qids,
            langs=(),
            alias_only_langs=(
                *wikipedia_multilingual.MULTILINGUAL_WIKIS,
                *wikipedia_multilingual.ALIAS_ONLY_WIKIS,
            ),
            bio_enrich_limit=args.bio_enrich_limit,
            force=args.force,
        )
        p_sum = loader.upsert_people(ml_res.new_people) if ml_res.new_people else None
        alias_ins = loader.upsert_unicode_aliases_by_qid(ml_res.aliases) if ml_res.aliases else 0
        bio_stats = loader.apply_multilingual_bio_updates(ml_res.bio_updates) if ml_res.bio_updates else {}
        recomp = loader.recompute_competition_season_players_tracked()
        print(
            f"[wikipedia_multilingual] sitelinks={ml_res.sitelinks_by_lang} "
            f"new_qids={ml_res.new_qids_discovered} verified_new={ml_res.new_qids_verified} "
            f"persons_upserted={p_sum.persons_upserted if p_sum else 0} "
            f"aliases_emitted={ml_res.aliases_emitted} aliases_inserted={alias_ins} "
            f"bio_pages={ml_res.bio_pages_fetched} bio={bio_stats} players_tracked_recomputed={recomp}",
            flush=True,
        )
        loader.refresh_materialized_views()

    if args.wave == "erq-audit":
        erq_stats = loader.audit_and_annotate_erq()
        print(f"[erq_audit] {erq_stats}", flush=True)

    if args.wave == "wikisource-pd":
        existing_norms = loader.fetch_existing_norm_names_with_years()
        dob_surnames: set[tuple[str, str]] = set()
        ctry_init_surs: dict[tuple[str, str], list[tuple[str, int, str]]] = {}
        with loader._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, normalized_name, nationality, birth_date
                FROM persons
                WHERE birth_date IS NOT NULL
                  AND EXTRACT(YEAR FROM birth_date) <= 1928
                """
            )
            for pid, norm_nm, nat, bdate in cur.fetchall():
                if not norm_nm or not bdate:
                    continue
                toks = [t for t in str(norm_nm).split() if t]
                if len(toks) < 2:
                    continue
                sur = toks[-1]
                dob_surnames.add((sur, bdate.isoformat()))
                if nat:
                    ctry_init_surs.setdefault((str(nat), toks[0][0]), []).append((sur, int(bdate.year), str(pid)))
        ws_res = wikisource_pd.run(
            cache=cache,
            existing_norm_names=existing_norms,
            force=args.force,
            existing_dob_surnames=frozenset(dob_surnames),
            existing_country_init_surs=ctry_init_surs,
        )
        p_sum = loader.upsert_people(ws_res.people) if ws_res.people else None
        if ws_res.competition_seasons:
            loader.upsert_competition_seasons(ws_res.competition_seasons)
        ps_sum = loader.upsert_player_seasons(ws_res.player_seasons) if ws_res.player_seasons else None
        erq_queued = loader.queue_erq_candidates(ws_res.erq_candidates) if ws_res.erq_candidates else 0
        recomp = loader.recompute_competition_season_players_tracked()
        print(
            f"[wikisource_pd] scanned={ws_res.pages_scanned} emitted={ws_res.new_players_emitted} "
            f"erq_queued={erq_queued} by_work={ws_res.by_work} "
            f"persons_upserted={p_sum.persons_upserted if p_sum else 0} "
            f"stints_upserted={ps_sum.player_seasons_upserted if ps_sum else 0} "
            f"players_tracked_recomputed={recomp}",
            flush=True,
        )
        loader.refresh_materialized_views()

    print("PostgreSQL load & refresh_cricket_materialized_views() complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
