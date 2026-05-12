#!/usr/bin/env pwsh
# Post-provision hook: writes azd outputs to .env and reminds next steps.
$ErrorActionPreference = 'Stop'

Write-Host "Writing azd outputs to .env ..." -ForegroundColor Cyan
azd env get-values | Out-File -FilePath .env -Encoding utf8

Write-Host ""
Write-Host "Next steps:" -ForegroundColor Cyan
Write-Host "  1. python scripts/create.py        # create AI Search indexes"
Write-Host "  2. python scripts/ingest.py        # chunk + embed + upload"
Write-Host "  3. python scripts/setup_kb.py      # wire KB + KS in Foundry IQ"
Write-Host "  4. python scripts/query.py         # baseline vs agentic"
Write-Host "  5. python scripts/eval.py          # full eval"
