# Foundry IQ Next Best Action Agent

This repository provisions the Azure infrastructure and ships the Python application for a **Next Best Action** agent built on **Azure AI Foundry** and **Foundry IQ**. The agent is exposed as a FastAPI [Model Context Protocol](https://modelcontextprotocol.io) (MCP) server, runs on AKS, and uses a tiered memory system (short-term, long-term, facts) with Azure AI Search, Cosmos DB, Azure Storage and (optionally) Microsoft Fabric / OneLake.

The repo also includes utility scripts for creating the Azure AI Search index, ingesting PDF and task-instruction content with embeddings, querying the deployed model, and uploading ontology JSON files to Storage or OneLake.

## Repository layout

```text
azure.yaml                       # azd service definition (deploys src/ to AKS)
requirements.txt                 # Top-level Python deps for local scripts
sample.env                       # Template environment variables
infra/
  main.bicep                     # Subscription-scoped deployment entry point
  main.parameters.json
  abbreviations.json
  bicepconfig.json
  core/
    ai/foundry.bicep             # Azure AI Foundry account + chat / embedding / fine-tune deployments
    identity/
      agentIdentity.bicep        # Entra Agent Identity (preview)
      agentIdentityBlueprint.bicep
      aksFederatedCredential.bicep
      userAssignedIdentity.bicep
    storage/storage-account.bicep
  hooks/
    postprovision.ps1            # Wires AKS, ACR, Foundry, Cosmos, Search, Fabric env values
    postprovision.sh
src/
  next_best_action_agent.py      # FastAPI MCP server (Microsoft Agent Framework)
  create.py                      # Create / configure AI Search index (vector + semantic)
  ingest.py                      # Chunk + embed PDFs into AI Search
  ingest_task_instructions.py    # Ingest task-instruction JSON into Foundry IQ knowledge base
  query-simple.py                # Direct chat completion via Azure OpenAI (Entra ID auth)
  query-options.py               # Hybrid retrieval + chat against AI Search index
  Dockerfile                     # Python 3.11 slim image for the MCP server
  host.json
  local.settings.json
  upload-ontologies-to-storage.ps1
  upload-ontologies-to-onelake.ps1
  memory/
    base.py                      # Memory provider abstractions
    cosmos_memory.py             # Short-term memory (Cosmos DB)
    aisearch_memory.py           # Long-term memory (Azure AI Search)
    facts_memory.py              # Facts memory (Fabric IQ / OneLake)
    ontology_data.py             # Domain ontology data generators
```

## Architecture overview

- **Compute:** FastAPI MCP server in a Python 3.11 container, deployed to **Azure Kubernetes Service** via `azd`.
- **Foundry:** Azure AI Foundry account with chat, embedding (`text-embedding-3-large`, 3072-dim), and optional fine-tune model deployments — provisioned by `infra/core/ai/foundry.bicep`.
- **Memory tiers:**
  - Short-term — Cosmos DB (`cosmos_memory.py`).
  - Long-term — Azure AI Search vector + semantic index (`aisearch_memory.py`).
  - Facts — Microsoft Fabric IQ over OneLake when `FABRIC_ENABLED=true`, otherwise Azure Blob Storage (`facts_memory.py`).
- **Identity:** User-assigned managed identity plus optional **Entra Agent Identity** (preview) bound to the AKS workload via federated credential.
- **Optional integrations:** Fabric Data Agents (lakehouse / warehouse / pipelines / semantic models), Agent Lightning fine-tuning, Azure AI Evaluation SDK evaluators, Microsoft Defender for Cloud, Microsoft Purview, Azure Managed Grafana, and an approval Logic App for human-in-the-loop governance.

## Prerequisites

- Python 3.11+
- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) and [Azure Developer CLI (`azd`)](https://learn.microsoft.com/azure/developer/azure-developer-cli/install-azd)
- Docker Desktop and `kubectl`
- Azure subscription with quota for the Foundry models in your chosen region
- For Foundry IQ ingestion: a Foundry project endpoint and assignment of the **Cognitive Services User** role on the project

## Configuration

Copy `sample.env` to `.env` and fill in values. Key variables used by the scripts in `src/`:

| Variable | Used by | Purpose |
| --- | --- | --- |
| `AZURE_AISEARCH_ENDPOINT`, `AZURE_AISEARCH_KEY`, `AZURE_AISEARCH_ADMIN_KEY` | `create.py`, `ingest.py`, `query-options.py` | Azure AI Search connection |
| `AZURE_AISEARCH_INDEX`, `AZURE_AISEARCH_CREATE_INDEX` | `create.py`, `ingest.py` | Target / new index name |
| `AZURE_EMBEDDING_DIMENSIONS` | `create.py` | Vector field dimensions |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_KEY`, `AZURE_OPENAI_API_VERSION` | All scripts | Azure OpenAI / Foundry endpoint |
| `MODEL_CHAT_DEPLOYMENT_NAME`, `MODEL_EMBEDDINGS_DEPLOYMENT_NAME` | `ingest.py`, `query-simple.py` | Model deployment names |
| `AZURE_OPENAI_CHAT_DEPLOYMENT_NAME`, `AZURE_OPENAI_EMBEDDING_DEPLOYMENT_NAME` | `query-options.py` | Model deployment names |
| `AZURE_TENANT_ID`, `SYSTEM_MESSAGE` | `query-simple.py` | Interactive Entra ID auth + system prompt |
| `AZURE_STORAGE_ACCOUNT`, `AZURE_STORAGE_ACCOUNT_KEY`, `AZURE_STORAGE_CONTAINER` | Ingestion / ontology upload | Blob storage for source docs and ontologies |
| `PUBLIC_URL`, `BLOB_NAME`, `DOCUMENT_NAME`, `PAGE_NUM` | `ingest.py` | Source document metadata |
| `FOUNDRY_PROJECT_ENDPOINT`, `EMBEDDING_MODEL_DEPLOYMENT_NAME`, `KNOWLEDGE_BASE_NAME`, `KNOWLEDGE_SOURCE_NAME` | `ingest_task_instructions.py` | Foundry IQ knowledge base ingestion |

## Deploy infrastructure with azd

```powershell
azd auth login
azd up
```

`azd up` provisions resources from `infra/main.bicep` and runs `infra/hooks/postprovision.ps1`, which exports environment values (AKS, ACR, Foundry, Cosmos, AI Search, Fabric/OneLake) for subsequent steps and the container deployment.

For a two-phase deploy that adds the **Entra Agent Identity** (preview):

```powershell
azd env set AZURE_AGENT_IDENTITY_ENABLED false
azd up --no-prompt

azd env set AZURE_AGENT_IDENTITY_ENABLED true
azd provision --no-prompt
```

## Local development

Install dependencies and run the helper scripts directly:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r src/requirements.txt
```

Common workflows:

```powershell
# 1. Create or update the AI Search index
python src/create.py

# 2. Ingest a PDF into the index (path set in src/ingest.py)
python src/ingest.py

# 3. Ingest task instructions into a Foundry IQ knowledge base
python src/ingest_task_instructions.py

# 4. Quick chat completion check (Entra ID interactive auth)
python src/query-simple.py

# 5. Hybrid retrieval + chat against the index
python src/query-options.py
```

## Run the MCP agent locally

```powershell
cd src
docker build -t next-best-action-agent .
docker run --rm -p 8000:8000 --env-file ..\.env next-best-action-agent
```

The server exposes MCP over HTTP/SSE on port `8000` and serves `/health` for the container health check defined in [src/Dockerfile](src/Dockerfile).

## Upload ontologies

When Fabric is disabled, the facts memory provider reads ontology JSON from Blob Storage:

```powershell
./src/upload-ontologies-to-storage.ps1
```

When Fabric is enabled, upload to OneLake instead:

```powershell
./src/upload-ontologies-to-onelake.ps1 -WorkspaceId <guid> -LakehouseName <name>
```

## References

- [Azure AI Foundry](https://learn.microsoft.com/azure/ai-foundry)
- [Foundry IQ](https://learn.microsoft.com/azure/ai-services/agents/concepts/foundry-iq)
- [Azure AI Search](https://learn.microsoft.com/azure/search/)
- [Azure Cosmos DB](https://learn.microsoft.com/azure/cosmos-db/)
- [Microsoft Fabric / OneLake](https://learn.microsoft.com/fabric/onelake/)
- [Microsoft Agent Framework](https://learn.microsoft.com/azure/ai-services/agents/)
- [Model Context Protocol](https://modelcontextprotocol.io)
- [Microsoft Entra Agent Identity (preview)](https://learn.microsoft.com/entra/workload-id/)
- [Azure Developer CLI](https://learn.microsoft.com/azure/developer/azure-developer-cli/)
