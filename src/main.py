"""Apify Actor entrypoint with Pay-Per-Event (PPE) charging and local CLI support."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from .client import (
    fetch_health_canada_dpd_lookup,
    fetch_health_canada_recalls,
    fetch_pmda_feeds,
    fetch_uk_mhra_alerts,
)
from .parsers import filter_and_sort_records

PPE_EVENT_NAME = "record-extracted"


def parse_actor_input(raw_input: dict[str, Any] | None) -> dict[str, Any]:
    inp = raw_input or {}
    mode = str(inp.get("mode") or "safety_alerts_and_recalls").strip()
    jurisdictions = inp.get("jurisdictions") or ["CA", "UK", "JP"]
    if isinstance(jurisdictions, str):
        jurisdictions = [jurisdictions]
    pmda_langs = inp.get("pmdaLanguages") or ["en", "ja"]
    if isinstance(pmda_langs, str):
        pmda_langs = [pmda_langs]

    max_items_raw = inp.get("maxItems", 50)
    max_items = int(max_items_raw) if max_items_raw is not None else 50

    return {
        "mode": mode,
        "jurisdictions": [str(j).upper() for j in jurisdictions],
        "productScope": str(inp.get("productScope") or "all").strip(),
        "keywords": inp.get("keywords") or [],
        "recallClass": str(inp.get("recallClass") or "all").strip(),
        "sinceDate": inp.get("sinceDate"),
        "includeArchived": bool(inp.get("includeArchived", False)),
        "brandName": inp.get("brandName"),
        "din": inp.get("din"),
        "enrichDpdDetails": bool(inp.get("enrichDpdDetails", True)),
        "pmdaLanguages": [str(x).lower() for x in pmda_langs],
        "maxItems": max_items,
    }


async def run_pipeline(
    raw_input: dict[str, Any] | None,
    *,
    push_and_charge: Callable[[dict[str, Any], str], Awaitable[bool]],
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    cfg = parse_actor_input(raw_input)
    mode = cfg["mode"]
    warnings: list[dict[str, str]] = []
    sources_succeeded: list[str] = []
    raw_records: list[dict[str, Any]] = []

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30.0),
        follow_redirects=True,
        transport=transport,
    ) as client:
        if mode == "health_canada_drug_lookup":
            raw_records = await fetch_health_canada_dpd_lookup(
                client,
                brand_name=cfg["brandName"],
                din=cfg["din"],
                enrich=cfg["enrichDpdDetails"],
                max_products=cfg["maxItems"] if cfg["maxItems"] > 0 else 100,
            )
            sources_succeeded.append("CA_DPD")
        elif mode == "pmda_approvals_monitor":
            raw_records, pmda_warn = await fetch_pmda_feeds(
                client, languages=cfg["pmdaLanguages"]
            )
            warnings.extend(pmda_warn)
            if raw_records:
                sources_succeeded.append("JP_PMDA")
        elif mode == "safety_alerts_and_recalls":
            jur_set = set(cfg["jurisdictions"]) or {"CA", "UK", "JP"}
            task_labels: list[str] = []
            coros: list[Any] = []

            if "CA" in jur_set:
                task_labels.append("CA_RECALLS")
                coros.append(fetch_health_canada_recalls(client))
            if "UK" in jur_set:
                task_labels.append("UK_MHRA")
                uk_count = max(50, min(cfg["maxItems"] * 2, 200)) if cfg["maxItems"] > 0 else 150
                coros.append(
                    fetch_uk_mhra_alerts(client, keywords=cfg["keywords"], count=uk_count)
                )
            if "JP" in jur_set:
                task_labels.append("JP_PMDA")
                coros.append(fetch_pmda_feeds(client, languages=cfg["pmdaLanguages"]))

            settled = await asyncio.gather(*coros, return_exceptions=True)
            for label, outcome in zip(task_labels, settled):
                if isinstance(outcome, Exception):
                    warnings.append({"source": label, "error": str(outcome)})
                elif label == "JP_PMDA":
                    jp_recs, jp_warn = outcome
                    warnings.extend(jp_warn)
                    raw_records.extend(jp_recs)
                    if jp_recs:
                        sources_succeeded.append(label)
                else:
                    raw_records.extend(outcome)
                    sources_succeeded.append(label)

            if not sources_succeeded and warnings:
                raise RuntimeError(f"All requested regulatory sources failed: {warnings}")
        else:
            raise ValueError(f"Unsupported mode: {mode}")

    if mode == "health_canada_drug_lookup":
        final_records = filter_and_sort_records(
            raw_records,
            product_scope="all",
            keywords=cfg["keywords"],
            recall_class="all",
            since_date=None,
            include_archived=True,
            max_items=cfg["maxItems"],
        )
    else:
        final_records = filter_and_sort_records(
            raw_records,
            product_scope=cfg["productScope"],
            keywords=cfg["keywords"],
            recall_class=cfg["recallClass"],
            since_date=cfg["sinceDate"],
            include_archived=cfg["includeArchived"],
            max_items=cfg["maxItems"],
        )

    pushed_count = 0
    budget_limit_reached = False
    for record in final_records:
        limit_hit = await push_and_charge(record, PPE_EVENT_NAME)
        pushed_count += 1
        if limit_hit:
            budget_limit_reached = True
            break

    return {
        "mode": mode,
        "sourcesSucceeded": sources_succeeded,
        "warnings": warnings,
        "totalNormalizedCandidates": len(raw_records),
        "matchedRecords": len(final_records),
        "recordsReturned": pushed_count,
        "budgetLimitReached": budget_limit_reached,
        "ppeEventName": PPE_EVENT_NAME,
    }


async def run_apify_actor() -> None:
    """Production Apify Cloud Actor entrypoint."""
    from apify import Actor

    async with Actor:
        raw_input = await Actor.get_input() or {}
        Actor.log.info("Starting Pharma/MedTech Regulatory Actor with input: %s", raw_input)

        async def _push_and_charge(record: dict[str, Any], event_name: str) -> bool:
            charge_result = await Actor.push_data(record, charged_event_name=event_name)
            return bool(getattr(charge_result, "event_charge_limit_reached", False))

        summary = await run_pipeline(raw_input, push_and_charge=_push_and_charge)
        await Actor.set_value("OUTPUT", summary)
        Actor.log.info("Completed regulatory run: %s", summary)


async def cli_or_actor_main() -> None:
    parser = argparse.ArgumentParser(description="Health Canada, UK MHRA & Japan PMDA Actor")
    parser.add_argument("--local-input", type=str, default=None, help="Path to local input JSON")
    parser.add_argument("--local-output", type=str, default=None, help="Path to write output JSON")
    args, _ = parser.parse_known_args()

    if args.local_input is not None:
        raw_input = json.loads(Path(args.local_input).read_text(encoding="utf-8"))
        collected: list[dict[str, Any]] = []

        async def _local_push(record: dict[str, Any], _event: str) -> bool:
            collected.append(record)
            return False

        summary = await run_pipeline(raw_input, push_and_charge=_local_push)
        payload = {"summary": summary, "items": collected}
        if args.local_output:
            Path(args.local_output).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        else:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    await run_apify_actor()
