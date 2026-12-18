# SRII V0.1.1 — manual GitHub and Streamlit deployment

1. Extract the ZIP to a **new** folder. Keep your existing D: drive project as a backup, especially scan history and private evidence.
2. Create a private GitHub repository: https://github.com/new. Choose SunStripe-SRII. Do not initialize with a README or license.
3. Use GitHub's Add file > Upload files action. Open the extracted SunStripe_SRII_V0.1.1 folder and upload its CONTENTS (not the ZIP and not the containing folder). Preserve directory structure, including .streamlit/config.toml, .github/workflows/tests.yml and .github/workflows/scan.yml, and .gitignore. If the browser omits dot-prefixed folders, create/upload their files at the exact paths separately. Never upload .venv, private evidence, secrets, backups, or confidential projects. The clean starter database and empty scanner registers are included.
4. Confirm app.py, requirements.txt and data/knowledge.sqlite are visible at the appropriate paths on main. Check the GitHub Actions regression workflow; expected test count is 31. Do not treat a deployment as validated if tests fail.
5. Visit https://share.streamlit.io, select the repository, main branch and app.py. Choose Python 3.12 in advanced settings. Make sure the app is private; check access before sharing.
6. Open the app and run the default assessment. Expect approximately 171 MWh usable AC energy, 675 MVA aggregate N-1 capacity and 600 MW maximum charging-case import. Download regulatory CSV to confirm timing is retained.
7. Scheduled scanner workflow is included, but the job is OFF by default. It will execute only after the repository Actions variable SRII_ENABLE_SCANNER is set to true. Review source access terms and the registry before enabling. The previous local result was 10/15 reachable endpoints; cloud connectivity and all-market coverage remain unverified. This package does not include historical user scan data.
8. EIA demand ingestion is optional and requires a free EIA data API key in GitHub Actions secrets. No AI/LLM service or credentials are needed.

This is an internal engineering prototype, not an approved interconnection or commercial compliance product.
