"""Comprehensive tests for Health Canada, UK MHRA & Japan PMDA Regulatory Actor."""

from __future__ import annotations

import asyncio

import httpx

from src.main import run_pipeline
from src.parsers import (
    filter_and_sort_records,
    normalize_hc_dpd_product,
    normalize_hc_recall,
    normalize_uk_mhra_alert,
    parse_pmda_rdf_xml,
)


def test_health_canada_recall_filters_non_health_orgs() -> None:
    food_row = {"NID": "1", "Title": "Cheese recall", "Organization": "CFIA", "Last updated": "2026-12-23"}
    assert normalize_hc_recall(food_row) is None

    device_row = {
        "NID": "83173",
        "Title": "Instinct Plus Endoscopic Clipping Device",
        "URL": "https://recalls-rappels.canada.ca/en/alert-recall/instinct-clip",
        "Organization": "Medical devices",
        "Product": "Endoscopic Clipping Device",
        "Issue": "Performance",
        "Category": "Cardiovascular",
        "Recall class": "Type II",
        "Last updated": "2026-12-23",
        "Archived": "0",
    }
    rec = normalize_hc_recall(device_row)
    assert rec is not None
    assert rec["jurisdiction"] == "CA"
    assert rec["productCategory"] == "medical_device"
    assert rec["recallClass"] == "Type II"
    assert rec["publishedDateIso"] == "2026-12-23"
    assert rec["archived"] is False


def test_uk_mhra_and_pmda_rdf_parsers() -> None:
    uk_row = {
        "title": "Field Safety Notices: 14 to 18 December 2026",
        "description": "List of medical device Field Safety Notices.",
        "link": "/drug-device-alerts/field-safety-notices-14-to-18-december-2026",
        "public_timestamp": "2026-12-22T16:59:28Z",
        "_id": "/drug-device-alerts/field-safety-notices-14-to-18-december-2026",
    }
    uk = normalize_uk_mhra_alert(uk_row)
    assert uk is not None
    assert uk["jurisdiction"] == "UK"
    assert uk["productCategory"] == "medical_device"
    assert uk["alertType"] == "field_safety_notice"
    assert uk["url"].startswith("https://www.gov.uk/")

    pmda_xml = b"""<?xml version="1.0" encoding="UTF-8" ?>
<rdf:RDF xmlns="http://purl.org/rss/1.0/" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <item>
    <title>[SHINSA]Information on biosimilars is updated</title>
    <link>https://www.pmda.go.jp/english/review-services/reviews/0005.html</link>
    <dc:date>2026-12-24T10:00:00+09:00</dc:date>
  </item>
  <item>
    <title>[\xe5\xae\x89\xe5\x85\xa8]\xe5\x8c\xbb\xe7\x99\x82\xe6\xa9\x9f\xe5\x99\xa8\xe5\x9b\x9e\xe5\x8f\x8e\xe6\x83\x85\xe5\xa0\xb1</title>
    <link>https://www.pmda.go.jp/safety/001.html</link>
    <dc:date>2026-12-28T12:00:00+09:00</dc:date>
  </item>
</rdf:RDF>"""
    pmda_recs = parse_pmda_rdf_xml(
        pmda_xml, feed_key="pmda_en_all", language="en", default_feed_type="regulatory_update", feed_label="PMDA"
    )
    assert len(pmda_recs) == 2
    assert pmda_recs[0]["alertType"] == "approval"
    assert pmda_recs[0]["productCategory"] == "drug"
    assert pmda_recs[1]["alertType"] == "safety_alert"
    assert pmda_recs[1]["productCategory"] == "medical_device"


def test_hc_dpd_normalization() -> None:
    dossier = normalize_hc_dpd_product(
        {
            "drug_code": 96058,
            "class_name": "Human",
            "drug_identification_number": "02471469",
            "brand_name": "OZEMPIC",
            "company_name": "NOVO NORDISK CANADA INC",
            "last_update_date": "2026-08-13",
        },
        active_ingredients=[
            {"ingredient_name": "SEMAGLUTIDE", "strength": "1.34", "strength_unit": "MG", "dosage_unit": "ML"}
        ],
        status_obj={"status": "Marketed", "original_market_date": "2018-02-22"},
        therapeutic_classes=[{"tc_atc_number": "A10BJ06", "tc_atc": "SEMAGLUTIDE"}],
        forms=[{"pharmaceutical_form_name": "Solution"}],
        routes=[{"route_of_administration_name": "Subcutaneous"}],
    )
    assert dossier is not None
    assert dossier["din"] == "02471469"
    assert dossier["atcCode"] == "A10BJ06"
    assert dossier["marketStatus"] == "Marketed"
    assert "SEMAGLUTIDE" in (dossier["activeIngredientsText"] or "")
    assert dossier["dosageForms"] == ["Solution"]


def test_pipeline_multi_jurisdiction_partial_outage_and_budget_cap() -> None:
    hc_json = [
        {
            "NID": "83173",
            "Title": "Cardio Stent Device Recall",
            "URL": "https://recalls-rappels.canada.ca/en/alert-recall/stent",
            "Organization": "Medical devices",
            "Recall class": "Type I",
            "Last updated": "2026-12-23",
            "Archived": "0",
        }
    ]
    uk_json = {
        "results": [
            {
                "title": "Field Safety Notices: Dec 2026",
                "description": "Medical device safety notice",
                "link": "/drug-device-alerts/fsn-dec-2026",
                "public_timestamp": "2026-12-24T10:00:00Z",
                "_id": "/drug-device-alerts/fsn-dec-2026",
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "HCRSAMOpenData.json" in u:
            return httpx.Response(200, json=hc_json)
        if "gov.uk/api/search.json" in u:
            return httpx.Response(200, json=uk_json)
        return httpx.Response(503, text="PMDA temporary error")

    pushed: list[dict] = []

    async def fake_charge(record: dict, event_name: str) -> bool:
        assert event_name == "record-extracted"
        pushed.append(record)
        return len(pushed) >= 1

    summary = asyncio.run(
        run_pipeline(
            {
                "mode": "safety_alerts_and_recalls",
                "jurisdictions": ["CA", "UK", "JP"],
                "productScope": "medical_device",
                "sinceDate": "2026-12-01",
                "maxItems": 10,
            },
            push_and_charge=fake_charge,
            transport=httpx.MockTransport(handler),
        )
    )
    assert "CA_RECALLS" in summary["sourcesSucceeded"]
    assert "UK_MHRA" in summary["sourcesSucceeded"]
    assert len(summary["warnings"]) > 0
    assert summary["matchedRecords"] == 2
    assert summary["recordsReturned"] == 1
    assert summary["budgetLimitReached"] is True
    assert pushed[0]["jurisdiction"] == "UK"  # Newer date 2026-12-24 first


def test_filter_recall_class_and_since_date() -> None:
    recs = [
        {"url": "u1", "jurisdiction": "CA", "productCategory": "medical_device", "recallClass": "Type I", "publishedDateIso": "2026-12-20", "archived": False, "title": "A"},
        {"url": "u2", "jurisdiction": "CA", "productCategory": "medical_device", "recallClass": "Type II", "publishedDateIso": "2026-12-25", "archived": False, "title": "B"},
        {"url": "u3", "jurisdiction": "CA", "productCategory": "medical_device", "recallClass": "Type I", "publishedDateIso": "2024-01-01", "archived": False, "title": "Old"},
    ]
    out = filter_and_sort_records(recs, recall_class="Type I", since_date="2026-01-01")
    assert [r["title"] for r in out] == ["A"]
