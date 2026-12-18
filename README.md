# SunStripe Renewable Integration Intelligence — V0.1.1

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
3. The scanner workflow is included but its job is disabled by default. Review each source and remove any source that disallows automated access. Only after review, create a repository Actions variable named SRII_ENABLE_SCANNER with value true (Settings → Secrets and variables → Actions → Variables). Permit the workflow contents: write permission and ensure branch protection permits its commit, or use a separately reviewed branch workflow. Open Actions → SRII public-source scanner → Run workflow. Inspect results; empty dashboard is expected until the first successful fetch. If all fetches fail, do not infer no changes.
4. Schedule is 01:17 and 13:17 UTC daily (06:47 and 18:47 IST), subject to GitHub delays and usage quotas. Monitor monthly Actions usage. Set SRII_ENABLE_SCANNER to false or disable the workflow to stop scanning. No laptop or running Streamlit session is required. This is not a guaranteed real-time service.
5. Optional: obtain a free EIA data API key at https://www.eia.gov/opendata/. Add repository Settings → Secrets and variables → Actions → New repository secret named `EIA_API_KEY`. This is a public energy data credential, **not an AI credential**. Without it the scanner and all engineering functions work, but numerical EIA ingestion is skipped. Do not commit the key.

## Consolidated release

This ZIP combines V0.1.0, four confirmed UI/reporting corrections and the V0.1.1 manual evidence module. It excludes local scan history and private evidence. The user previously reported 31 passing tests on Python 3.14.3; rerun regression tests on this consolidated package and in GitHub CI. See README_V0.1.1_ADDON.md for manual evidence instructions and docs/DEPLOYMENT_CHECKLIST.md for manual upload.

## Implemented scope

- Project screening for grid-connected campus, standalone storage, renewable and hybrid scenarios.
- 10 source-based MISO BPM-033 screening records; project enforceability, local criteria and exemptions remain unresolved. Other jurisdictions have monitoring entries only.
- Electrical steady-state scenarios, aggregate transformer normal/N-1 screening, BESS energy/PCS apparent-power limits, ideal step-ramp analytical calculation.
- Chronological load/BESS ramp screening and export-only renewable curtailment recovery (CSV or labeled synthetic demo). Enforces battery energy and power, reports unavoidable POI/ramp violations. No forecasting or economic optimization.
- Downloadable Markdown and JSON assessments with deterministic SHA-256, CSV calculation tables and chronological results.
- Public source scanner, 15 seed endpoints, status/last-success/error reporting, content fingerprints and candidate link detection, review queue. Optional 7-region EIA hourly actual demand ingestion, retains latest returned 168 observations per region.
- GitHub scheduled scanning and regression-test workflows; read-only web review page and local review CLI.

## Scanner and maintenance

Run `python -m srii.scanner --source miso-bpm` to test one source, or `python -m srii.scanner` for all configured endpoints. See `data/sources.json`. Honor source access terms/robots policy; review registry before enabling scheduled scanning and remove sources that disallow automated access. No authentication bypass, redirects, recursive crawling or unrestricted fetching. The scanner checks registered pages/PDFs only; a directory link may need manually registering as a new source. JavaScript-rendered pages, scans requiring OCR, redirected URLs, blocking, oversized files and changed site layouts require manual action. It hashes extracted text and relevant links, not the raw document; PDF extraction limited to 150 pages and file size 15 MB. It stores metadata and a 25-word sample, not full publisher documents. Hash changes can be cosmetic and diffs are short previews, not full clause comparisons. No changes to the rules are automatic. Last 1,000 events retained; archive externally for long-term history. Git history retains prior committed observations. In the prior local user run, 10/15 endpoints succeeded; five remained unresolved. This clean package has no local scan history, and live connectivity from the cloud is unverified.

Review events from the dashboard, then locally use:

```powershell
.\.venv\Scripts\python.exe -m srii.review EVENT_ID --reviewer "Engineer" --decision "Rule change required" --note "Review tariff and technical clause"
```

Other decisions: `Reviewed - no rule change`, `Dismissed`. Commit `data/reviews.json`. To change an actual rule, independently verify source, clause, applicability, effective date and tariff; edit `data/rules.json`, bump revision, rebuild SQLite, run tests, review and commit both files. The prototype only interprets the two classification thresholds; the published ramp value is reference information, and the user-entered ramp target is explicit and independent. New rules may require code and test changes, not just a new JSON row. Do not silently replace historical versions. Rule data is paraphrased and source-linked; no restricted full standards included.

## Benchmark / model limitations

Default 500 MW campus / 345 kV / 100 MW 200 MWh BESS is illustrative. 4 x 225 MVA, PF 0.95, 34.5 kV, 5–95% SOC, 95% charge/discharge efficiency, 100% SOH, zero external losses, 25 MW/min internal ramp and 500 MW import are assumptions. IT MW and coordination are deliberately unknown. Generation is coincident nameplate only if supplied as such. Net PF is assumed constant (not independent P/Q), and transformer N-1 is aggregate capacity only; neither a network model nor protection design. Simulated battery energy is DC nominal times SOH, PCS power is AC. Initial SOC is user-specified; no cyclic terminal-SOC constraint; renewable exports can include initially stored energy. No degradation trajectory, auxiliary load model or full cost model. Chronological averages cannot demonstrate one-minute measured endpoint compliance, EMT, voltage/frequency ride-through or transient performance. The synthetic renewable profile requires a positive export limit for meaningful results. All reports are preliminary, not approved engineering designs or regulatory compliance certificates.

## Privacy and commercial limitations

No external AI services. Core inputs held in Streamlit session, not stored in GitHub or a server database. Download results for retention. Free Streamlit runtime storage is not durable. Do not upload actual restricted utility models or personal data; production security, access control, audit retention, tenant isolation, backups and independent engineering review remain future work. GitHub Action stores only public source monitoring data. No PSS/E or PSCAD execution from cloud; future GridVerify integration is separate. No live market pricing/LMP, queue ingestion, automatic tariff interpretation, detailed SLD, full US rules database, OEM library or optimized sizing yet. Source endpoints and optional EIA adapter need live smoke testing after deployment. No guarantee of continuous full-market coverage.

## References

- MISO BPM-033 published 2026-12-04: https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf (sections 2.3, 5.2.3, 10.4–10.5 and related sections; tariff enforceability unverified).
- MISO BPM registry: https://www.misoenergy.org/legal/rules-manuals-and-agreements/business-practice-manuals/
- EIA API documentation: https://www.eia.gov/opendata/documentation.php
- Streamlit deployment: https://docs.streamlit.io/deploy/streamlit-community-cloud
- GitHub Actions billing: https://docs.github.com/en/actions/concepts/billing-and-usage

This release is an internal prototype supplied for review. Ownership/licensing of a future commercial release must be established separately.
