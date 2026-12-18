# SRII V0.1.1 — manual source evidence add-on

The manual evidence add-on is already integrated into this consolidated release; no separate installation is required. Keep your original local data and evidence directory as a backup.

Run `python -m pytest -q`. Expected on the user's working Streamlit environment: 31 passed (26 prior tests and 5 new test cases). Build environment: 30 passed, 1 skipped (Streamlit not installed). Live source retrieval is not changed by this add-on.

When a publicly available source document is legitimately obtained, register it locally. Example PowerShell command (replace the example path, URL and title with the actual document information):

```powershell
python -m srii.manual_evidence add --source nerc-standards --file "D:\Downloads\ActualDocument.pdf" --url "https://www.nerc.com/standards" --title "Actual document title"
python -m srii.manual_evidence list
```

Optional `--publication-date YYYY-MM-DD` only when known. Allowed source IDs are from the existing data/sources.json. Supported extensions: PDF, XLSX, CSV, TXT, JSON, HTML. Maximum 100 MiB. Only basic file type/signature validation, not content/authenticity verification. URL must be a public HTTPS source URL without query or fragment. The URL is user supplied; it is not fetched or verified by this module. Use only documents you have permission to retain. The tool stores byte-for-byte copies and SHA-256 hashes in private/manual_evidence, which is excluded from Git by the original .gitignore. Do not remove that exclusion or upload restricted material. Run one ingestion process at a time. Local backups and access control are the operator's responsibility.

Manual evidence remains pending engineering review. It is separate from scan_state.json, the knowledge database and the approved rules; it never marks a source as live or changes a rule. The add-on is command-line only; dashboard integration, review approval UI, automated API connectors and full source coverage are not included. No AI or LLM dependencies.
