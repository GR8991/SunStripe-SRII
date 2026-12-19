# SunStripe Renewable Integration Intelligence — V0.7.0

Internal engineering prototype • USA • Zero AI / LLM integration

## Start locally (Windows / PyCharm)

Use Python 3.12. Extract the ZIP, open this folder (the one containing app.py) in PyCharm and run in its PowerShell terminal:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m streamlit run app.py
```

If the `py -3.12` command is not found, install Python 3.12 from python.org or select an existing supported Python interpreter in PyCharm. No AI credentials, GPU, database server, PSCAD license or paid APIs are needed for the core. SQLite database is included and read-only in the app. Python creates/rebuilds it using `python -m srii.knowledge` when controlled rules change.

## Deploy on GitHub + Streamlit Community Cloud

1. Create a **private** GitHub repository, e.g. `SunStripe-SRII`. Upload the CONTENTS of this folder at repository root. Include hidden `.github` and `.streamlit` directories (Git CLI or GitHub Desktop recommended). Do not upload the ZIP itself, `.venv`, confidential files or keys.
2. Commit to the `main` branch. Open https://share.streamlit.io/ and authorize GitHub. Select Create app, choose repository / `main` / `app.py` and use Python 3.12 in advanced settings. Deploy. Configure app access as private, confirm it is not publicly accessible and share only with authorized users. Free hosting resource/access limitations apply.
3. The scanner workflow is included but its job is disabled by default. Review each source’s access and redistribution terms. All 15 source entries have scheduled_enabled: false. Set the boolean to true only for specifically approved entries in data/sources.json (and rebuild SQLite to synchronize the registry). Only after review, create a repository Actions variable named SRII_ENABLE_SCANNER with value true (Settings → Secrets and variables → Actions → Variables). Permit the workflow contents: write permission and ensure branch protection permits its commit, or use a separately reviewed branch workflow. Open Actions → SRII Market Scanner → Run workflow. Inspect results; empty dashboard is expected until the first successful fetch. If all fetches fail, do not infer no changes.
4. Schedule is 01:17 and 13:17 UTC daily (06:47 and 18:47 IST), subject to GitHub delays and usage quotas. Monitor monthly Actions usage. Set SRII_ENABLE_SCANNER to false or disable the workflow to stop scanning. No laptop or running Streamlit session is required. This is not a guaranteed real-time service.
5. Optional: obtain a free EIA data API key at https://www.eia.gov/opendata/. Add repository Settings → Secrets and variables → Actions → New repository secret named `EIA_API_KEY`. This is a public energy data credential, **not an AI credential**. Without it the scanner and all engineering functions work, but numerical EIA ingestion is skipped. Do not commit the key.

## Release V0.7.0 — BESS lifecycle sizing and augmentation

The new standalone BESS lifecycle workspace evaluates 1–40 service years using a user-declared, age-indexed absolute DC capacity retention curve and explicit net POI MW/duration, SOC window, discharge and downstream efficiency, auxiliary demand, PCS active-power rating and export cap. It reports the effective DC requirement, initial nominal DC threshold without augmentation, original and added cohort capacity at each annual boundary, and the minimum single-augmentation nominal MWh for each permitted installation year. It chooses the minimum added nameplate at fixed initial rating, with optional entered nominal block increments and a cap; it does not minimize cost or optimize both initial and future additions jointly. It tests the pre-installation boundary before adding capacity, so an earlier shortfall cannot be repaired retroactively. Includes a user-proposed one-augmentation case, annual traces, explicit synthetic demonstration and downloadable evidence ZIP with hashes. No OEM curve inferred, no live API, no change to data archives, workflows, or V0.6.0 dispatch mathematics. See [docs/V0.7.0_UPGRADE.md](docs/V0.7.0_UPGRADE.md).

## Release V0.6.0 — technical BESS sizing and dispatch optimization

A new deterministic SciPy/HiGHS optimization workspace uses a contiguous user-authorized or explicitly synthetic project AC profile. Grid/large-load mode applies hard POI limits and optional hard adjacent-hour (or shorter interval) ramp limits with no load shedding or generation curtailment. Renewable mode captures generation above the entered export limit only and discharges into unused export headroom. Both enforce cyclic initial/terminal SOC, efficiencies, SOH, non-overlapping charge/discharge and entered minimum nominal duration. The continuous normalized MW/MWh sizing objective and fixed-rating optimized comparisons are preliminary technical screens, not equipment selection, economic optimization or a real-time controller. See [docs/V0.6.0_UPGRADE.md](docs/V0.6.0_UPGRADE.md).

## Release V0.5.1 — operational grid quality and reliability

Collection availability now distinguishes a complete archive (PASS), bounded gaps without ingestion errors (WARNING) and genuine ingestion/integrity or significant coverage failures (FAILED). Provisional operational minimum is 98% per archived and freshly fetched core series and matched archived core hours; this is not a study acceptance threshold. Strict 100% verification remains available. A verify-only workflow option checks the last saved ingestion window without requesting EIA data. The selected-region grid workspace can export exact missing core hour keys. See [docs/V0.5.1_UPGRADE.md](docs/V0.5.1_UPGRADE.md).

## Release V0.5.0 — grid & renewable intelligence

An independent EIA-930 archive adds public hourly net generation, total interchange, reported generation by fuel, demand and wind/solar-adjusted demand across seven balancing authorities. The workspace reports coverage, adjacent-hour ramps, balance residuals and common-window comparisons. Use the existing EIA API key; MISO price API access remains separate and unconfigured. See [docs/V0.5.0_UPGRADE.md](docs/V0.5.0_UPGRADE.md) before deployment. No real observations are bundled; a separately labeled synthetic demonstration is available.

## Release V0.4.0 — integrated project screening (MVP candidate)

Follow [docs/V0.4.0_UPGRADE.md](docs/V0.4.0_UPGRADE.md) for a browser-only GitHub upgrade. New Integrated project screening compares a no-BESS baseline, the configured project and up to four user-entered BESS alternatives against the same validated chronology. Two modes use the existing deterministic grid-support or renewable-surplus controllers. The independent QA recalculates AC/DC interval and cumulative energy balance, SOC and power limits. The readiness register explicitly separates modeled flags, user assumptions, published candidate rules and unverified project evidence. Download a ZIP with every candidate's interval trace, assumptions, rule references, contextual EIA metrics and SHA-256 manifest. No automatic optimization, forecast, utility approval or cyclic terminal SOC. No additional API keys, new dependencies, workflow changes or data replacements. MISO live pricing remains pending permission and connector validation. This is an engineering MVP candidate, not a production-ready commercial or compliance system.

## Release V0.3.0 — price & congestion intelligence (offline screening)

Use [docs/V0.3.0_UPGRADE.md](docs/V0.3.0_UPGRADE.md) for the controlled upgrade. The new workspace accepts permitted normalized hourly price CSVs or a supported MISO-style single-day wide report, with source hashes and explicit time convention. An explicitly synthetic example demonstrates price summary, negative price analysis, reported MEC/MCC/MLC, matched DA ex-post/final RT comparison and chronological, terminal-SOC-constrained threshold replay. Imported prices are not written to the repository. The EIA demand pipeline, approved source flags and engineering engine are unchanged. No automatic MISO access, subscription or redistribution approval is implied; see [docs/V0.3.0_PRICE_SOURCE_REGISTER.md](docs/V0.3.0_PRICE_SOURCE_REGISTER.md). The module is not an investment recommendation, trading model or live price service.

## Release V0.2.2 — historical backfill and seasonal demand

See [docs/V0.2.2_UPGRADE.md](docs/V0.2.2_UPGRADE.md) for the GitHub-only upgrade. A new manually triggered EIA workflow fills missing hours over a rolling 30-, 90- or 365-day common region window. It uses the existing EIA key and versioned monthly archive; it never overwrites previously archived observations or the current market snapshot. The historical workspace adds calendar, seasonal and UTC hourly profiles, P95 demand and explicit coverage context; incomplete periods remain clearly labelled. This is a public demand dataset, not hourly price, local capacity or grid compliance evidence. Existing scan schedule and engineering engine are unchanged.

## Release V0.2.1 — historical market intelligence

Existing installations: apply only the upgrade files documented in [docs/V0.2.1_UPGRADE.md](docs/V0.2.1_UPGRADE.md). Do not replace the existing data folder, API key, rules, or other workflows. The new historical workspace retains unique observed EIA-930 hours in Git-tracked monthly CSV files, preserves received value revisions, and reports common-window coverage, observed demand statistics and adjacent-hour changes. No extra key, paid service or AI. The current working EIA adapter is unchanged. Archive accumulation starts with the existing rolling snapshot; earlier unarchived observations are not automatically backfilled.

## Release V0.2.0

V0.2.0 preserves the V0.1.1 engineering engine and 10-rule MISO screening book. The new features are source-health classification, per-source schedule approval, retrieval-age and gap summaries for the optional EIA adapter, and a separate US research catalog with evidence disposition. Research findings do not activate engineering rules. Public source observations and private local evidence are not included in this clean package. The previous 31-test result was user-reported for V0.1.1; see docs/test_results.txt for the V0.2.0 checks and limitations. See docs/DEPLOYMENT_CHECKLIST.md for upgrading the existing repository without losing scan history and README_V0.1.1_ADDON.md for manual evidence instructions.

## Implemented scope

- Project screening for grid-connected campus, standalone storage, renewable and hybrid scenarios.
- 10 source-based MISO BPM-033 screening records; project enforceability, local criteria and exemptions remain unresolved. Other jurisdictions have research topics and source directories, but no encoded requirements.
- Electrical steady-state scenarios, aggregate transformer normal/N-1 screening, BESS energy/PCS apparent-power limits, ideal step-ramp analytical calculation.
- Chronological load/BESS ramp screening and export-only renewable curtailment recovery (CSV or labeled synthetic demo). Enforces battery energy and power, reports unavoidable POI/ramp violations. No forecasting or economic optimization.
- Downloadable Markdown and JSON assessments with deterministic SHA-256, CSV calculation tables and chronological results.
- Public source scanner, 15 seed endpoints, status/last-success/error reporting, content fingerprints and candidate link detection, review queue. Optional 7-region EIA hourly actual demand ingestion, retains latest returned 168 observations per region.
- GitHub scheduled scanning and regression-test workflows; read-only web review page and local review CLI.

## Scanner and maintenance

After verifying access permission, run `python -m srii.scanner --source miso-bpm` to test one source. Multiple --source options select multiple approved-for-this-run sources. The legacy no-argument command scans all configured endpoints; prefer explicit selection. Run `python -m srii.scanner --scheduled` to test the scheduled allowlist; no entries are enabled by default. Unknown IDs are rejected instead of silently skipped. See `data/sources.json`. Honor source access terms/robots policy; review registry before enabling scheduled scanning and remove sources that disallow automated access. No authentication bypass, redirects, recursive crawling or unrestricted fetching. The scanner checks registered pages/PDFs only; a directory link may need manually registering as a new source. JavaScript-rendered pages, scans requiring OCR, redirected URLs, blocking, oversized files and changed site layouts require manual action. It hashes extracted text and relevant links, not the raw document; PDFs exceeding 150 pages require manual review; file size limited to 15 MB. It stores metadata and a 25-word sample, not full publisher documents. Hash changes can be cosmetic and diffs are short previews, not full clause comparisons. No changes to the rules are automatic. Last 1,000 events retained; archive externally for long-term history. A successful scan is not a verified regulation. A changed URL or legacy baseline without recorded URL establishes a new baseline on the next successful scan. Git history retains prior committed observations. In the prior local user run, 10/15 endpoints succeeded; five remained unresolved. This clean package has no local scan history, and live connectivity from the cloud is unverified.

Review events from the dashboard, then locally use:

```powershell
.\.venv\Scripts\python.exe -m srii.review EVENT_ID --reviewer "Engineer" --decision "Rule change required" --note "Review tariff and technical clause"
```

Other decisions: `Reviewed - no rule change`, `Dismissed`. Commit `data/reviews.json`. To change an actual rule, independently verify source, clause, applicability, effective date and tariff; edit `data/rules.json`, bump revision, rebuild SQLite, run tests, review and commit both files. The prototype only interprets the two classification thresholds; the published ramp value is reference information, and the user-entered ramp target is explicit and independent. New rules may require code and test changes, not just a new JSON row. Do not silently replace historical versions. Rule data is paraphrased and source-linked; no restricted full standards included.

## US research catalog and evidence workflow

The 15-topic catalog provides a starting research plan for MISO, ERCOT, PJM, SPP, CAISO, NYISO, ISO-NE, non-RTO utilities and USA-wide sources. The supplemental publisher links were researched on 2026-12-18; their document contents and current enforceability have not been qualified for project screening. Other registry URLs are inherited from V0.1.1. The catalog is not a comprehensive set of regulations. PJM Data Miner identifies internal-use and redistribution restrictions; do not republish its data without applicable permission. MISO market reports and Data Exchange are documented future price-adapter options, not active ingestion.

Only enter public, nonconfidential paraphrases in the research register. Keep source files private using the separate manual evidence module. Example command template (replace each placeholder with independently checked public evidence):

```powershell
python -m srii.research add --topic ERCOT-LL --url "https://example.com/public-document" --title "Verified document title" --revision "Revision or published date" --clause "Section / page" --observed "2026-12-18" --finding "Your paraphrased finding"
python -m srii.research list
python -m srii.research review EVIDENCE_ID --reviewer "Engineer" --decision "Evidence checked" --note "Verified revision and section; evaluate project applicability separately"
```

The example is not actual ERCOT evidence; do not run it verbatim. The review action is a maintainer assertion; it does not verify publisher authenticity, enforceability or engineering applicability. A controlled rulebook revision, independent review and regression tests are still required before activating a new engineering rule. No automatic regulatory interpretation occurs.

## Market observations

The optional existing EIA-930 adapter retrieves up to 168 returned hourly observations per region. Its dashboard now reports latest publisher period, count, missing intervals within the observed span, latest/peak/mean demand, sum of observed hourly energy and retrieval timestamp. The 24-hour retrieval freshness and 48-hour source-monitor thresholds are internal settings, not source guarantees or regulatory limits. Retrieval freshness does not establish that publisher periods are recent. There is no artificial gap filling, no price data, and no inference about local grid capacity. If a retrieval fails, retained data is explicitly labeled.

## Benchmark / model limitations

Default 500 MW campus / 345 kV / 100 MW 200 MWh BESS is illustrative. 4 x 225 MVA, PF 0.95, 34.5 kV, 5–95% SOC, 95% charge/discharge efficiency, 100% SOH, zero external losses, 25 MW/min internal ramp and 500 MW import are assumptions. IT MW and coordination are deliberately unknown. Generation is coincident nameplate only if supplied as such. Net PF is assumed constant (not independent P/Q), and transformer N-1 is aggregate capacity only; neither a network model nor protection design. Simulated battery energy is DC nominal times SOH, PCS power is AC. Initial SOC is user-specified; no cyclic terminal-SOC constraint; renewable exports can include initially stored energy. No degradation trajectory, auxiliary load model or full cost model. Chronological averages cannot demonstrate one-minute measured endpoint compliance, EMT, voltage/frequency ride-through or transient performance. The synthetic renewable profile requires a positive export limit for meaningful results. All reports are preliminary, not approved engineering designs or regulatory compliance certificates.

## Privacy and commercial limitations

No external AI services. Core inputs held in Streamlit session, not stored in GitHub or a server database. Download results for retention. Free Streamlit runtime storage is not durable. Do not upload actual restricted utility models or personal data; production security, access control, audit retention, tenant isolation, backups and independent engineering review remain future work. GitHub Action stores only public source monitoring data. No PSS/E or PSCAD execution from cloud; future GridVerify integration is separate. No live market pricing/LMP, queue ingestion, automatic tariff interpretation, detailed SLD, full US rules database, OEM library or optimized sizing yet. Source endpoints and optional EIA adapter need live smoke testing after deployment. No guarantee of continuous full-market coverage.

## References

- MISO BPM-033 published 2026-12-04: https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf (sections 2.3, 5.2.3, 10.4–10.5 and related sections; tariff enforceability unverified).
- MISO BPM registry: https://www.misoenergy.org/legal/rules-manuals-and-agreements/business-practice-manuals/
- EIA-930 methodology: https://www.eia.gov/electricity/930-content/about.html
- EIA API documentation: https://www.eia.gov/opendata/documentation.php
- Streamlit deployment: https://docs.streamlit.io/deploy/streamlit-community-cloud
- GitHub Actions billing: https://docs.github.com/en/actions/concepts/billing-and-usage

This release is an internal prototype supplied for review. Ownership/licensing of a future commercial release must be established separately.
