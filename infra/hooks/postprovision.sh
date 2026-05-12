#!/usr/bin/env sh
set -e

echo "Writing azd outputs to .env ..."
azd env get-values > .env

cat <<'EOM'

Next steps:
  1. python scripts/create.py        # create AI Search indexes
  2. python scripts/ingest.py        # chunk + embed + upload
  3. python scripts/setup_kb.py      # wire KB + KS in Foundry IQ
  4. python scripts/query.py         # baseline vs agentic
  5. python scripts/eval.py          # full eval
EOM
