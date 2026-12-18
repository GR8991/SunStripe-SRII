# SRII V0.2.0 — upgrade existing GitHub + Streamlit deployment

Keep the existing repository and Streamlit URL. No new deployment or repo required.

1. Back up your existing project and download a backup of GitHub main. Extract this ZIP to a **new** folder (avoid overwriting your local V0.1.1 data).
2. If upgrading manually, upload the contents of the extracted folder to your existing repository root. Do not upload the parent folder or ZIP.
   - Update app.py, requirements files, README.md, srii/, tests/, docs/, data/sources.json, data/knowledge.sqlite, data/research_catalog.json and data/research_evidence.json (only if the latter does not already exist).
   - **Preserve existing** data/scan_state.json, data/events.json, data/reviews.json and data/market.json if they already contain useful history. The packaged starter versions are empty. Keep data/rules.json if identical to the provided book; if you have an independent revision, reconcile and rebuild its database rather than overwrite it.
   - Preserve the repository LICENSE, permissions and existing private evidence; do not upload private/, .venv/, secrets, customer data or backups.
   - If GitHub's web upload skips hidden directories, create/update exact paths .streamlit/config.toml, .github/workflows/tests.yml and .github/workflows/scan.yml individually through Add file > Create new file, using the packaged contents. The scanner will not be scheduled without scan.yml.
3. GitHub Actions regression tests: check results after committing. Existing Streamlit app should rebuild from main; if it doesn't, use your Streamlit app management page to reboot. Confirm the hero shows V0.2.0, check access settings, and avoid using confidential data on a public app.
4. Run the default project assessment. Expect ~171 MWh usable AC energy, 675 MVA aggregate N-1 transformer capacity, 600 MW charging-case import and an import-limit violation. Check CSVs and reports.
5. Open Market scanner: all 15 entries start with scheduled approval false and the app shows existing history or Not scanned. Existing V0.1.1 successful fingerprints lack URL provenance and are marked Legacy baseline until rescanned. They will not be incorrectly labeled as fresh regulatory changes.
6. For local validation in PyCharm (existing working virtual environment):
   ```powershell
   python -m pip install -r requirements-dev.txt
   python -m pytest -q
   python -m streamlit run app.py
   ```
   Full suite expected 45 cases if all dependencies are installed. The 11 dependency-free V0.2.0 tests can also run with `python -m unittest discover -s tests -p test_intelligence.py -v`.
7. Only enable automatic monitoring after access and redistribution terms are reviewed for each source. Set approved entries in data/sources.json to boolean true for scheduled_enabled, rebuild using `python -m srii.knowledge`, and upload registry and rebuilt database. In GitHub Settings > Secrets and variables > Actions > Variables, set SRII_ENABLE_SCANNER to true; permit workflow writes if consistent with repository policies. Run workflow manually and inspect logs. Without any approved entries, source scans skip without network requests. The optional EIA task independently runs if an EIA key is configured. No AI API key is required.
8. Configure the optional free EIA API key in GitHub Actions secrets as EIA_API_KEY, not in any GitHub file. Test ingestion before relying on values. Schedule is twice daily, subject to GitHub service availability and quotas.
9. For public-facing apps, check publisher redistribution rights, company permission and data confidentiality before enabling the scanner or entering research evidence. Prefer private repository and app access.

Do not use this prototype to certify final equipment, market economics, interconnection compliance or regulatory approval.
