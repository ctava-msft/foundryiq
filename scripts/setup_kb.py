"""Configure the Azure AI Search **knowledge base** + knowledge sources that
power agentic retrieval for this showcase.

This uses the newer ``knowledgeSources`` / ``knowledgeBases`` data-plane API
(visible in the portal under "Knowledge bases") rather than the legacy
``agents`` endpoint.

Resources created:

* KS ``pa-policies-ks``       — wraps the ``pa-policies`` Search index.
* KS ``pa-auth-requests-ks``  — wraps the ``pa-auth-requests`` Search index.
* KB ``pa-knowledge-base``    — references both KSs and binds them to the
                                chat completion model on Foundry.

The Bing grounding allow-list (cms.gov, medicare.gov, ...) is enforced at
*query* time by ``query.py`` because the Bing tool scope is per-call.

Docs: https://learn.microsoft.com/azure/search/search-agentic-retrieval-concept
"""
from __future__ import annotations

import json
import logging

import requests

from _common import (
    AGENT_NAME,
    BING_ALLOWED_DOMAINS,
    INDEX_AUTH_REQUESTS,
    INDEX_POLICIES,
    aoai_base_endpoint,
    chat_deployment,
    credential,
    load_env,
    search_endpoint,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("setup-kb")

API_VERSION = "2025-11-01-Preview"

KS_POLICIES = "pa-policies-ks"
KS_AUTH_REQUESTS = "pa-auth-requests-ks"
KB_NAME = AGENT_NAME  # keep using the same logical name end-to-end


def _search_token() -> str:
    return credential().get_token("https://search.azure.com/.default").token


def _put(url: str, body: dict) -> dict:
    headers = {
        "Authorization": f"Bearer {_search_token()}",
        "Content-Type": "application/json",
    }
    log.info("PUT %s", url)
    resp = requests.put(url, headers=headers, data=json.dumps(body), timeout=60)
    if resp.status_code >= 300:
        log.error("PUT failed [%s]: %s", resp.status_code, resp.text)
        resp.raise_for_status()
    return resp.json() if resp.text else {}


def _delete(url: str) -> None:
    headers = {"Authorization": f"Bearer {_search_token()}"}
    log.info("DELETE %s", url)
    resp = requests.delete(url, headers=headers, timeout=30)
    if resp.status_code not in (200, 202, 204, 404):
        log.warning("DELETE returned %s: %s", resp.status_code, resp.text[:200])


def upsert_index_knowledge_source(name: str, index_name: str) -> None:
    url = f"{search_endpoint()}/knowledgeSources/{name}?api-version={API_VERSION}"
    body = {
        "name": name,
        "kind": "searchIndex",
        "description": f"Knowledge source wrapping the '{index_name}' Azure AI Search index.",
        "searchIndexParameters": {
            "searchIndexName": index_name,
            "semanticConfigurationName": "default-semantic-config",
        },
    }
    _put(url, body)
    log.info("knowledge source '%s' -> index '%s'", name, index_name)


def upsert_knowledge_base() -> None:
    url = f"{search_endpoint()}/knowledgeBases/{KB_NAME}?api-version={API_VERSION}"
    body = {
        "name": KB_NAME,
        "description": "PA agentic retrieval KB for the Foundry IQ showcase.",
        "knowledgeSources": [
            {"name": KS_POLICIES},
            {"name": KS_AUTH_REQUESTS},
        ],
        "models": [
            {
                "kind": "azureOpenAI",
                "azureOpenAIParameters": {
                    "resourceUri": aoai_base_endpoint(),
                    "deploymentId": chat_deployment(),
                    "modelName": chat_deployment(),
                },
            }
        ],
        "retrievalInstructions": (
            "Search pa-policies first for coverage rules, contraindications, BMI thresholds, "
            "and procedure codes. If the question references a member or auth request, also "
            "search pa-auth-requests for analogous cases. Always include the policy_id in references."
        ),
    }
    _put(url, body)
    log.info("knowledge base '%s' configured with KSs: %s, %s", KB_NAME, KS_POLICIES, KS_AUTH_REQUESTS)


def cleanup_legacy_agent() -> None:
    """Remove the legacy /agents/<name> resource so the new KB is the only retrieval surface."""
    url = f"{search_endpoint()}/agents/{AGENT_NAME}?api-version=2025-05-01-Preview"
    _delete(url)


def main() -> None:
    load_env()
    cleanup_legacy_agent()
    upsert_index_knowledge_source(KS_POLICIES, INDEX_POLICIES)
    upsert_index_knowledge_source(KS_AUTH_REQUESTS, INDEX_AUTH_REQUESTS)
    upsert_knowledge_base()
    log.info("Bing grounding will be applied at query time, scoped to: %s",
             ", ".join(BING_ALLOWED_DOMAINS))


if __name__ == "__main__":
    main()
