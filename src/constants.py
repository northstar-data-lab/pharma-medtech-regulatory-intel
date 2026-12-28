"""Official no-key public endpoints for Health Canada, UK MHRA, and Japan PMDA."""

from __future__ import annotations

# Health Canada Drug Product Database (DPD) REST JSON API
HC_DPD_BASE = "https://health-products.canada.ca/api/drug"

# Health Canada Recalls & Safety Alerts Open Data JSON (daily updated)
HC_RECALLS_JSON_URL = (
    "https://recalls-rappels.canada.ca/sites/default/files/opendata-donneesouvertes/HCRSAMOpenData.json"
)

# Health Canada organizations representing pharma & medical device notices (excludes food/vehicles/toys)
HC_HEALTH_ORGANIZATIONS: dict[str, str] = {
    "Medical devices": "medical_device",
    "Drugs and health products": "drug",
    "Marketed health products": "drug",
    "HC": "drug",
}

# UK GOV.UK Official Search API for MHRA Drug & Medical Device Safety Alerts
UK_MHRA_SEARCH_API = "https://www.gov.uk/api/search.json"
UK_GOV_BASE = "https://www.gov.uk"

# Japan PMDA Official RDF/RSS 1.0 Feeds (English + Japanese)
PMDA_FEEDS: list[dict[str, str]] = [
    {
        "key": "pmda_en_all",
        "url": "https://www.pmda.go.jp/rss_008.xml",
        "language": "en",
        "feedType": "regulatory_update",
        "label": "PMDA English Top All",
    },
    {
        "key": "pmda_en_safety",
        "url": "https://www.pmda.go.jp/rss_009.xml",
        "language": "en",
        "feedType": "safety_alert",
        "label": "PMDA English Safety/Reviews",
    },
    {
        "key": "pmda_ja_approvals",
        "url": "https://www.pmda.go.jp/rss_021.xml",
        "language": "ja",
        "feedType": "approval",
        "label": "PMDA Approval Reviews (承認審査)",
    },
    {
        "key": "pmda_ja_all",
        "url": "https://www.pmda.go.jp/rss_015.xml",
        "language": "ja",
        "feedType": "safety_alert",
        "label": "PMDA Japanese Safety & Recalls",
    },
]
