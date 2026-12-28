"""Async HTTP client fetching Health Canada, UK MHRA, and Japan PMDA official endpoints."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from .constants import HC_DPD_BASE, HC_RECALLS_JSON_URL, PMDA_FEEDS, UK_MHRA_SEARCH_API
from .parsers import (
    normalize_hc_dpd_product,
    normalize_hc_recall,
    normalize_uk_mhra_alert,
    parse_pmda_rdf_xml,
)

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": "NorthstarRegulatoryIntel/1.0 (+https://apify.com)",
    "Accept": "application/json, application/xml, text/xml, */*",
}


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    retries: int = 3,
    backoff: float = 1.2,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = await client.get(url, params=params, headers=DEFAULT_HEADERS)
            resp.raise_for_status()
            return resp
        except httpx.HTTPError as exc:
            last_exc = exc
            logger.warning("Attempt %d/%d failed for %s: %s", attempt, retries, url, exc)
            if attempt < retries:
                await asyncio.sleep(backoff * attempt)
    raise RuntimeError(f"Failed to fetch {url} after {retries} attempts: {last_exc}") from last_exc


async def fetch_health_canada_recalls(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    resp = await _get_with_retry(client, HC_RECALLS_JSON_URL)
    raw_list = resp.json()
    if not isinstance(raw_list, list):
        raise ValueError("Health Canada recalls feed did not return a JSON list")
    out: list[dict[str, Any]] = []
    for row in raw_list:
        if isinstance(row, dict):
            norm = normalize_hc_recall(row)
            if norm is not None:
                out.append(norm)
    return out


async def fetch_uk_mhra_alerts(
    client: httpx.AsyncClient,
    *,
    keywords: list[str] | None = None,
    count: int = 100,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "filter_content_store_document_type": "medical_safety_alert",
        "count": min(max(count, 20), 250),
        "order": "-public_timestamp",
    }
    if keywords and len(keywords) == 1:
        params["q"] = keywords[0]
    resp = await _get_with_retry(client, UK_MHRA_SEARCH_API, params=params)
    payload = resp.json()
    results = payload.get("results", []) if isinstance(payload, dict) else []
    out: list[dict[str, Any]] = []
    for row in results:
        if isinstance(row, dict):
            norm = normalize_uk_mhra_alert(row)
            if norm is not None:
                out.append(norm)
    return out


async def fetch_pmda_feeds(
    client: httpx.AsyncClient,
    *,
    languages: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    lang_set = {str(x).lower() for x in (languages or ["en", "ja"]) if str(x).strip()}
    if not lang_set:
        lang_set = {"en", "ja"}
    selected = [f for f in PMDA_FEEDS if f["language"] in lang_set]

    async def _fetch_one(feed: dict[str, str]) -> list[dict[str, Any]]:
        resp = await _get_with_retry(client, feed["url"])
        return parse_pmda_rdf_xml(
            resp.content,
            feed_key=feed["key"],
            language=feed["language"],
            default_feed_type=feed["feedType"],
            feed_label=feed["label"],
        )

    settled = await asyncio.gather(*(_fetch_one(f) for f in selected), return_exceptions=True)
    records: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []
    for feed, outcome in zip(selected, settled):
        if isinstance(outcome, Exception):
            warnings.append({"source": feed["key"], "error": str(outcome)})
        else:
            records.extend(outcome)
    return records, warnings


async def fetch_health_canada_dpd_lookup(
    client: httpx.AsyncClient,
    *,
    brand_name: str | None = None,
    din: str | None = None,
    enrich: bool = True,
    max_products: int = 25,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"lang": "en", "type": "json"}
    if din and din.strip():
        params["din"] = din.strip()
    elif brand_name and brand_name.strip():
        params["brandname"] = brand_name.strip().upper()
    else:
        raise ValueError("health_canada_drug_lookup requires either 'din' or 'brandName'")

    resp = await _get_with_retry(client, f"{HC_DPD_BASE}/drugproduct/", params=params)
    products = resp.json()
    if isinstance(products, dict):
        products = [products]
    if not isinstance(products, list):
        return []

    capped = [p for p in products if isinstance(p, dict)]
    if max_products > 0:
        capped = capped[:max_products]

    if not enrich:
        return [
            rec
            for p in capped
            if (rec := normalize_hc_dpd_product(p)) is not None
        ]

    sem = asyncio.Semaphore(6)

    async def _safe_dpd_sub(endpoint: str, drug_code: Any) -> Any:
        try:
            async with sem:
                r = await _get_with_retry(
                    client,
                    f"{HC_DPD_BASE}/{endpoint}/",
                    params={"lang": "en", "type": "json", "id": drug_code},
                    retries=2,
                )
                return r.json()
        except Exception as exc:  # noqa: BLE001
            logger.debug("DPD sub-endpoint %s failed for %s: %s", endpoint, drug_code, exc)
            return None

    async def _enrich_one(prod: dict[str, Any]) -> dict[str, Any] | None:
        code = prod.get("drug_code")
        if code is None:
            return normalize_hc_dpd_product(prod)
        ai, status_obj, thera, forms, routes = await asyncio.gather(
            _safe_dpd_sub("activeingredient", code),
            _safe_dpd_sub("status", code),
            _safe_dpd_sub("therapeuticclass", code),
            _safe_dpd_sub("form", code),
            _safe_dpd_sub("route", code),
        )
        return normalize_hc_dpd_product(
            prod,
            active_ingredients=ai if isinstance(ai, list) else None,
            status_obj=status_obj,
            therapeutic_classes=thera if isinstance(thera, list) else None,
            forms=forms if isinstance(forms, list) else None,
            routes=routes if isinstance(routes, list) else None,
        )

    enriched = await asyncio.gather(*(_enrich_one(p) for p in capped))
    return [r for r in enriched if r is not None]
