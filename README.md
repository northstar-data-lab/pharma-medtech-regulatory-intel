# Health Canada, UK MHRA & Japan PMDA Pharma/MedTech Regulatory API

Unified, **MCP-ready** regulatory intelligence extractor covering **three major ICH pharmaceutical & medical device jurisdictions** that are routinely missed by FDA-only or EMA-only scrapers:

1. **Health Canada (CA)**:
   - **11,900+ official Medical Device & Drug Recalls / Safety Alerts** (including Recall Class `Type I` / `Type II` / `Type III`, therapeutic category, issue type, and direct notice URL).
   - **Health Canada Drug Product Database (DPD) Enriched Lookup**: Search by Brand Name or DIN and automatically merge 6 official DPD endpoints (`drugproduct`, `activeingredient`, `therapeuticclass` WHO ATC code, `status`, `form`, and `route`) into a single JSON dossier.
2. **UK MHRA (UK)**:
   - Official GOV.UK Search API feed for **MHRA Drug Alerts, Medical Device Safety Information, and Field Safety Notices (FSNs)** with server-side keyword filtering and ISO timestamps.
3. **Japan PMDA (JP)**:
   - Official **English** (`rss_008.xml`, `rss_009.xml`) and **Japanese** (`rss_021.xml` Approval Reviews & `rss_015.xml` Safety/Recalls) regulatory feeds with automated English category classification (`drug_approval`, `device_approval`, `safety_alert`, `regulatory_update`).

---

## Who Uses This Actor?

- **Regulatory Affairs (RA) & Pharmacovigilance Teams**: Automated cross-border surveillance of medical device Field Safety Notices, Type I/II recalls, and drug safety updates across Canada, UK, and Japan.
- **Biotech / MedTech Analysts & Consultants**: Rapid Health Canada DIN / ATC / marketing status lookup and Japan PMDA new-drug approval tracking.
- **AI Agents via Apify MCP**: Plug a single MCP endpoint into Claude, ChatGPT, or Cursor for multi-country regulatory due diligence.

---

## Modes & Example Inputs

### 1. Multi-Country Recalls & Safety Alerts (`safety_alerts_and_recalls`)
```json
{
  "mode": "safety_alerts_and_recalls",
  "jurisdictions": ["CA", "UK", "JP"],
  "productScope": "medical_device",
  "sinceDate": "2026-11-01",
  "maxItems": 30
}
```

### 2. Health Canada DPD Drug Dossier Lookup (`health_canada_drug_lookup`)
```json
{
  "mode": "health_canada_drug_lookup",
  "brandName": "OZEMPIC",
  "enrichDpdDetails": true,
  "maxItems": 10
}
```

### 3. Japan PMDA Approvals & Safety Monitor (`pmda_approvals_monitor`)
```json
{
  "mode": "pmda_approvals_monitor",
  "pmdaLanguages": ["en", "ja"],
  "maxItems": 30
}
```

---

## Using with AI Agents via Apify MCP

```text
https://mcp.apify.com/?tools=northstar-data-lab/pharma-medtech-regulatory-intel
```

Example prompt:
> *"Check recent medical device safety alerts and Type I/II recalls across Health Canada, UK MHRA, and Japan PMDA since November 2026, and also pull the Health Canada DPD active ingredient & ATC dossier for OZEMPIC."*

---

## Fair Pay-Per-Event (PPE) Pricing & Compliance

- Charged strictly per normalized record returned (`record-extracted`), honoring `maxTotalChargeUsd`. Zero charge on empty or failed runs.
- 100% official public government open-data endpoints (`health-products.canada.ca`, `recalls-rappels.canada.ca`, `www.gov.uk/api/search.json`, `www.pmda.go.jp`) — zero proxies, zero login walls, zero personal data.
