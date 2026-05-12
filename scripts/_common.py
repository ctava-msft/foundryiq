"""Shared helpers for scripts/* — env loading, credentials, clients."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from azure.core.credentials import TokenCredential
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
INPUTS = ROOT / "inputs"
OUTPUTS = ROOT / "outputs"
EVALS = ROOT / "evals"

# Index names
INDEX_POLICIES = "pa-policies"
INDEX_AUTH_REQUESTS = "pa-auth-requests"

# Foundry IQ object names
KB_NAME = "pa-knowledge-base"
KS_POLICIES = "pa-policies-ks"
KS_AUTH_REQUESTS = "pa-auth-requests-ks"
KS_BING = "cms-gov-bing-ks"
AGENT_NAME = "pa-knowledge-agent"

EMBEDDING_DIMENSIONS = 3072

# Domains allowed for the Bing grounding knowledge source.
BING_ALLOWED_DOMAINS = [
    "cms.gov",
    "medicare.gov",
    "medicaid.gov",
    "hhs.gov",
    "ncbi.nlm.nih.gov",
]


def load_env() -> None:
    load_dotenv(ROOT / ".env", override=False)
    load_dotenv(ROOT / "sample.env", override=False)


@lru_cache(maxsize=1)
def credential() -> TokenCredential:
    return DefaultAzureCredential(exclude_interactive_browser_credential=False)


def require(name: str) -> str:
    val = os.getenv(name)
    if not val:
        raise SystemExit(f"Missing required env var: {name}. Run `azd env get-values > .env` first.")
    return val


def optional(name: str, default: Optional[str] = None) -> Optional[str]:
    return os.getenv(name, default)


def search_endpoint() -> str:
    return require("AZURE_SEARCH_ENDPOINT")


def foundry_project_endpoint() -> str:
    return require("FOUNDRY_PROJECT_ENDPOINT")


def chat_deployment() -> str:
    return os.getenv("FOUNDRY_MODEL_DEPLOYMENT_NAME", "gpt-4o-mini")


def embedding_deployment() -> str:
    return os.getenv("EMBEDDING_MODEL_DEPLOYMENT_NAME", "text-embedding-3-large")


def aoai_base_endpoint() -> str:
    """Cognitive Services / Azure OpenAI endpoint derived from the Foundry account."""
    raw = os.getenv("AZURE_OPENAI_ENDPOINT") or os.getenv("FOUNDRY_ENDPOINT") or ""
    if raw:
        return raw.rstrip("/")
    # derive from project endpoint
    proj = foundry_project_endpoint()
    base = proj.split("/api/projects")[0]
    return base.replace("services.ai.azure.com", "cognitiveservices.azure.com")
