"""Pure parsers, normalizers, classifiers, deduplication, and filtering logic."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from .constants import HC_HEALTH_ORGANIZATIONS, UK_GOV_BASE

_DEVICE_KEYWORDS = (
    "device",
    "field safety notice",
    "fsn",
    "implant",
    "catheter",
    "stent",
    "pacemaker",
    "ventilator",
    "diagnostic",
    "ivd",
    "syringe",
    "pump",
    "surgical",
    "医療機器",
    "機器",
)
_DRUG_KEYWORDS = (
    "drug",
    "medicine",
    "pharmaceutical",
    "tablet",
    "capsule",
    "injection",
    "vaccine",
    "biosimilar",
    "biologic",
    "batch",
    "医薬",
    "新医薬",
    "薬",
)


def clean_str(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def extract_iso_date(value: Any) -> str | None:
    """Extract leading YYYY-MM-DD from an ISO date or timestamp."""
    text = clean_str(value)
    if not text:
        return None
    match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    return match.group(1) if match else None


def normalize_hc_recall(row: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a Health Canada open-data recall record (health/pharma/device only)."""
    org = clean_str(row.get("Organization"))
    if not org or org not in HC_HEALTH_ORGANIZATIONS:
        return None

    nid = clean_str(row.get("NID"))
    title = clean_str(row.get("Title"))
    url = clean_str(row.get("URL"))
    if not title:
        return None

    product_category = HC_HEALTH_ORGANIZATIONS[org]
    last_updated = extract_iso_date(row.get("Last updated"))
    archived_raw = str(row.get("Archived") or "0").strip()
    is_archived = archived_raw in {"1", "true", "True"}
    recall_class = clean_str(row.get("Recall class"))
    issue = clean_str(row.get("Issue"))
    product = clean_str(row.get("Product"))
    category_detail = clean_str(row.get("Category"))
    action_text = clean_str(row.get("What you should do"))

    summary_parts = [p for p in (product, issue, category_detail) if p]
    summary = " | ".join(summary_parts) if summary_parts else action_text

    return {
        "recordType": "safety_alert_or_recall",
        "jurisdiction": "CA",
        "agency": "Health Canada",
        "agencyDivision": org,
        "alertType": "recall",
        "productCategory": product_category,
        "recallClass": recall_class,
        "alertId": f"HC-{nid}" if nid else None,
        "title": title,
        "product": product,
        "therapeuticOrDeviceArea": category_detail,
        "issue": issue,
        "summary": summary,
        "recommendedAction": action_text[:600] if action_text else None,
        "publishedDateIso": last_updated,
        "publishedAtIso": last_updated,
        "archived": is_archived,
        "language": "en",
        "url": url,
        "source": "Health Canada Recalls Open Data (HCRSAMOpenData.json)",
    }


def classify_product_category(text: str, default: str = "drug_or_device") -> str:
    low = (text or "").lower()
    is_dev = any(k in low for k in _DEVICE_KEYWORDS)
    is_drug = any(k in low for k in _DRUG_KEYWORDS)
    if is_dev and not is_drug:
        return "medical_device"
    if is_drug and not is_dev:
        return "drug"
    if is_dev and is_drug:
        return "drug_and_device"
    return default


def normalize_uk_mhra_alert(row: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a UK MHRA medical_safety_alert result from GOV.UK Search API."""
    title = clean_str(row.get("title"))
    if not title:
        return None
    description = clean_str(row.get("description"))
    link = clean_str(row.get("link")) or ""
    full_url = link if link.startswith("http") else f"{UK_GOV_BASE}{link}"
    pub_ts = clean_str(row.get("public_timestamp"))
    pub_date = extract_iso_date(pub_ts)
    doc_id = clean_str(row.get("_id")) or link

    combined = f"{title} {description or ''}"
    prod_cat = classify_product_category(combined, default="drug_and_device")
    alert_type = "field_safety_notice" if "field safety notice" in combined.lower() else "safety_alert"

    return {
        "recordType": "safety_alert_or_recall",
        "jurisdiction": "UK",
        "agency": "UK MHRA",
        "agencyDivision": "Medicines and Healthcare products Regulatory Agency",
        "alertType": alert_type,
        "productCategory": prod_cat,
        "recallClass": None,
        "alertId": f"MHRA-{doc_id.strip('/').split('/')[-1]}" if doc_id else None,
        "title": title,
        "product": None,
        "therapeuticOrDeviceArea": None,
        "issue": None,
        "summary": description,
        "recommendedAction": None,
        "publishedDateIso": pub_date,
        "publishedAtIso": pub_ts or pub_date,
        "archived": False,
        "language": "en",
        "url": full_url,
        "source": "UK GOV.UK MHRA Search API (medical_safety_alert)",
    }


def _find_child_text(elem: ET.Element, local_name: str) -> str | None:
    for child in elem:
        tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        if tag == local_name and child.text:
            return clean_str(child.text)
    return None


def parse_pmda_rdf_xml(
    xml_bytes: bytes,
    *,
    feed_key: str,
    language: str,
    default_feed_type: str,
    feed_label: str,
) -> list[dict[str, Any]]:
    """Parse Japan PMDA RDF/RSS 1.0 XML feed into normalized regulatory records."""
    if not xml_bytes or not xml_bytes.strip():
        return []
    root = ET.fromstring(xml_bytes)
    items: list[ET.Element] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
        if tag == "item":
            items.append(elem)

    records: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        title = _find_child_text(item, "title")
        link = _find_child_text(item, "link")
        if not title:
            continue
        raw_date = _find_child_text(item, "date") or _find_child_text(item, "pubDate")
        pub_date = extract_iso_date(raw_date)
        desc = _find_child_text(item, "description")

        low_t = title.lower()
        if any(k in title for k in ("[医薬]", "承認", "新医薬")) or "[shinsa]" in low_t or "approval" in low_t:
            alert_type = "approval"
        elif any(k in title for k in ("[安全]", "回収", "安全性")) or any(
            k in low_t for k in ("safety", "recall", "alert")
        ):
            alert_type = "safety_alert"
        else:
            alert_type = default_feed_type

        prod_cat = classify_product_category(f"{title} {desc or ''}", default="drug_or_device")
        # Extract prefix tag like [SHINSA], [安全], [医薬]
        tag_match = re.match(r"^\[([^\]]+)\]", title)
        division_tag = tag_match.group(1) if tag_match else feed_label

        records.append(
            {
                "recordType": "pmda_regulatory_update" if alert_type == "approval" else "safety_alert_or_recall",
                "jurisdiction": "JP",
                "agency": "Japan PMDA",
                "agencyDivision": division_tag,
                "alertType": alert_type,
                "productCategory": prod_cat,
                "recallClass": None,
                "alertId": f"PMDA-{feed_key}-{pub_date or idx}",
                "title": title,
                "product": None,
                "therapeuticOrDeviceArea": division_tag,
                "issue": None,
                "summary": desc or title,
                "recommendedAction": None,
                "publishedDateIso": pub_date,
                "publishedAtIso": raw_date or pub_date,
                "archived": False,
                "language": language,
                "url": link,
                "source": f"Japan PMDA Official RSS ({feed_key})",
            }
        )
    return records


def normalize_hc_dpd_product(
    product: dict[str, Any],
    *,
    active_ingredients: list[dict[str, Any]] | None = None,
    status_obj: dict[str, Any] | list[dict[str, Any]] | None = None,
    therapeutic_classes: list[dict[str, Any]] | None = None,
    forms: list[dict[str, Any]] | None = None,
    routes: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Merge Health Canada DPD core product + 5 companion endpoints into one clean dossier."""
    drug_code = product.get("drug_code")
    brand_name = clean_str(product.get("brand_name"))
    din = clean_str(product.get("drug_identification_number"))
    if drug_code is None and not brand_name:
        return None

    ai_list: list[dict[str, Any]] = []
    ai_strings: list[str] = []
    for ai in active_ingredients or []:
        if not isinstance(ai, dict):
            continue
        name = clean_str(ai.get("ingredient_name"))
        strength = clean_str(ai.get("strength"))
        s_unit = clean_str(ai.get("strength_unit"))
        d_val = clean_str(ai.get("dosage_value"))
        d_unit = clean_str(ai.get("dosage_unit"))
        ai_list.append(
            {
                "name": name,
                "strength": strength,
                "strengthUnit": s_unit,
                "dosageValue": d_val,
                "dosageUnit": d_unit,
            }
        )
        if name:
            dose_part = f" {strength} {s_unit}".strip() if strength else ""
            per_part = f"/{d_val or ''}{d_unit}" if d_unit else ""
            ai_strings.append(f"{name} {dose_part}{per_part}".strip())

    # Status endpoint may return a single dict or a list of dicts
    status_rec: dict[str, Any] = {}
    if isinstance(status_obj, dict):
        status_rec = status_obj
    elif isinstance(status_obj, list) and status_obj and isinstance(status_obj[0], dict):
        status_rec = status_obj[0]

    atc_code = None
    atc_name = None
    for tc in therapeutic_classes or []:
        if isinstance(tc, dict) and tc.get("tc_atc_number"):
            atc_code = clean_str(tc.get("tc_atc_number"))
            atc_name = clean_str(tc.get("tc_atc"))
            break

    form_names = sorted(
        {
            clean_str(f.get("pharmaceutical_form_name"))
            for f in (forms or [])
            if isinstance(f, dict) and clean_str(f.get("pharmaceutical_form_name"))
        }
    )
    route_names = sorted(
        {
            clean_str(r.get("route_of_administration_name"))
            for r in (routes or [])
            if isinstance(r, dict) and clean_str(r.get("route_of_administration_name"))
        }
    )

    dpd_web_url = (
        f"https://health-products.canada.ca/dpd-bdpp/info?lang=eng&code={drug_code}"
        if drug_code is not None
        else None
    )

    return {
        "recordType": "health_canada_dpd_product",
        "jurisdiction": "CA",
        "agency": "Health Canada DPD",
        "productCategory": "drug",
        "drugCode": drug_code,
        "din": din,
        "brandName": brand_name,
        "title": brand_name,
        "drugClass": clean_str(product.get("class_name")),
        "companyName": clean_str(product.get("company_name")),
        "descriptor": clean_str(product.get("descriptor")),
        "marketStatus": clean_str(status_rec.get("status")),
        "originalMarketDateIso": extract_iso_date(status_rec.get("original_market_date")),
        "statusHistoryDateIso": extract_iso_date(status_rec.get("history_date")),
        "publishedDateIso": extract_iso_date(product.get("last_update_date")),
        "atcCode": atc_code,
        "atcName": atc_name,
        "activeIngredients": ai_list,
        "activeIngredientsText": "; ".join(ai_strings) if ai_strings else None,
        "dosageForms": form_names,
        "routesOfAdministration": route_names,
        "url": dpd_web_url,
        "source": "Health Canada Drug Product Database (DPD REST API)",
    }


def filter_and_sort_records(
    records: list[dict[str, Any]],
    *,
    product_scope: str = "all",
    keywords: list[str] | None = None,
    recall_class: str = "all",
    since_date: str | None = None,
    include_archived: bool = False,
    max_items: int = 50,
) -> list[dict[str, Any]]:
    """Deduplicate, filter, sort newest-first, and cap records."""
    kw_terms = [str(k).strip().lower() for k in (keywords or []) if str(k).strip()]
    since_clean = extract_iso_date(since_date) if since_date else None
    rc_filter = (recall_class or "all").strip().lower()
    scope_clean = (product_scope or "all").strip().lower()

    dedup: dict[str, dict[str, Any]] = {}
    for rec in records:
        if not include_archived and rec.get("archived") is True:
            continue

        if scope_clean in {"medical_device", "drug"}:
            cat = str(rec.get("productCategory") or "").lower()
            if scope_clean == "medical_device" and "device" not in cat:
                continue
            if scope_clean == "drug" and "drug" not in cat:
                continue

        if rc_filter != "all":
            rec_rc = str(rec.get("recallClass") or "").strip().lower()
            if rec_rc != rc_filter:
                continue

        if since_clean:
            pub = rec.get("publishedDateIso")
            if not pub or pub < since_clean:
                continue

        if kw_terms:
            haystack = " ".join(
                str(rec.get(f) or "")
                for f in (
                    "title",
                    "product",
                    "brandName",
                    "companyName",
                    "activeIngredientsText",
                    "therapeuticOrDeviceArea",
                    "issue",
                    "summary",
                    "recallClass",
                    "agency",
                    "din",
                    "atcCode",
                )
            ).lower()
            if not any(term in haystack for term in kw_terms):
                continue

        dedup_key = str(rec.get("url") or rec.get("alertId") or rec.get("din") or id(rec))
        if dedup_key not in dedup:
            dedup[dedup_key] = rec

    ordered = sorted(
        dedup.values(),
        key=lambda r: (
            str(r.get("publishedAtIso") or r.get("publishedDateIso") or ""),
            str(r.get("jurisdiction") or ""),
            str(r.get("title") or ""),
        ),
        reverse=True,
    )
    if max_items and max_items > 0:
        return ordered[:max_items]
    return ordered
