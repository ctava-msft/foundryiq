"""Crack, chunk, embed, and upload PA inputs into Azure AI Search.

* PDFs under ``inputs/`` (root) -> ``pa-policies`` index (one doc per chunk).
* JSON files under ``inputs/auth-requests/`` -> ``pa-auth-requests`` index (one doc per file).

Embeddings are generated via the Foundry-hosted ``text-embedding-3-large``
deployment using ``DefaultAzureCredential`` (no API keys).
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any, Iterable, List

import fitz  # PyMuPDF
from azure.search.documents import SearchClient
from openai import AzureOpenAI

from _common import (
    INDEX_AUTH_REQUESTS,
    INDEX_POLICIES,
    INPUTS,
    aoai_base_endpoint,
    credential,
    embedding_deployment,
    load_env,
    search_endpoint,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ingest")

CHUNK_WORDS = 350  # ~ 450 tokens
CHUNK_OVERLAP_WORDS = 50

POLICY_META = {
    "MP.PA.133": {
        "policy_title": "Knee Arthroplasty",
        "policy_type": "MEDICAL_PA",
        "effective_date": "09/25",
        "revision_date": "06/25",
        "lines_of_business": [
            "COMMERCIAL_HMO", "COMMERCIAL_PPO", "MEDICARE_PA",
            "MEDICAID_HEALTH_CHOICES_PH", "CHIP", "MEDICARE_DSNP",
            "CHC_MLTSS", "FEHBP", "PSHBP",
        ],
        "procedure_codes": ["27438", "27446", "27447", "27486", "27487"],
        "denial_classifications": [
            "ACTIVE INFECTION CONTRAINDICATION",
            "CONTRAINDICATION PRESENT",
            "BMI INSUFFICIENT",
            "FDA OFF LABEL",
            "CONDITIONAL COVERAGE",
            "LIMITATION DUE TO BODY HABITUS",
        ],
        "url": "",
    }
}

POLICY_ID_RE = re.compile(r"(MP\.PA\.\d+)")


def _aoai_client() -> AzureOpenAI:
    token = credential().get_token("https://cognitiveservices.azure.com/.default")
    return AzureOpenAI(
        azure_endpoint=aoai_base_endpoint(),
        api_key=token.token,
        api_version="2024-06-01",
    )


def _embed_batch(client: AzureOpenAI, texts: List[str]) -> List[List[float]]:
    if not texts:
        return []
    resp = client.embeddings.create(model=embedding_deployment(), input=texts)
    return [d.embedding for d in resp.data]


def _chunks(text: str) -> Iterable[str]:
    words = text.split()
    if not words:
        return
    step = max(1, CHUNK_WORDS - CHUNK_OVERLAP_WORDS)
    for start in range(0, len(words), step):
        piece = " ".join(words[start : start + CHUNK_WORDS])
        if piece.strip():
            yield piece
        if start + CHUNK_WORDS >= len(words):
            break


def _detect_policy_id(name: str, text: str) -> str:
    m = POLICY_ID_RE.search(name) or POLICY_ID_RE.search(text[:2000])
    return m.group(1) if m else "UNKNOWN"


def ingest_policies(aoai: AzureOpenAI, search: SearchClient, pdf_paths: List[Path]) -> int:
    docs: List[dict[str, Any]] = []
    for pdf in pdf_paths:
        log.info("cracking %s", pdf.name)
        with fitz.open(pdf) as pdoc:
            pages = [p.get_text() for p in pdoc]
        policy_id = _detect_policy_id(pdf.name, "\n".join(pages))
        meta = POLICY_META.get(policy_id, {})
        for page_num, page_text in enumerate(pages, start=1):
            for chunk_num, chunk in enumerate(_chunks(page_text)):
                docs.append({
                    "id": str(uuid.uuid4()),
                    "policy_id": policy_id,
                    "policy_title": meta.get("policy_title", ""),
                    "policy_type": meta.get("policy_type", ""),
                    "lines_of_business": meta.get("lines_of_business", []),
                    "procedure_codes": meta.get("procedure_codes", []),
                    "denial_classifications": meta.get("denial_classifications", []),
                    "effective_date": meta.get("effective_date", ""),
                    "revision_date": meta.get("revision_date", ""),
                    "page_num": page_num,
                    "chunk_num": chunk_num,
                    "chunk": chunk,
                    "url": meta.get("url", ""),
                })

    if not docs:
        log.warning("no policy chunks to upload")
        return 0

    log.info("embedding %d policy chunks", len(docs))
    BATCH = 16
    for i in range(0, len(docs), BATCH):
        batch = docs[i : i + BATCH]
        embeds = _embed_batch(aoai, [d["chunk"] for d in batch])
        for d, e in zip(batch, embeds):
            d["embeddings"] = e

    search.upload_documents(documents=docs)
    log.info("uploaded %d docs to %s", len(docs), INDEX_POLICIES)
    return len(docs)


def ingest_auth_requests(aoai: AzureOpenAI, search: SearchClient, json_paths: List[Path]) -> int:
    docs: List[dict[str, Any]] = []
    for jf in json_paths:
        body = json.loads(jf.read_text(encoding="utf-8"))
        member = body.get("member", {})
        docs.append({
            "id": body["auth_request_id"],
            "auth_request_id": body["auth_request_id"],
            "policy_id": body.get("policy_id", ""),
            "line_of_business": body.get("line_of_business", ""),
            "procedure_codes": body.get("procedure_codes", []),
            "diagnosis_codes": body.get("diagnosis_codes", []),
            "expected_decision": body.get("expected_decision", ""),
            "clinical_notes": body.get("clinical_notes", ""),
            "decision_rationale": body.get("decision_rationale", ""),
            "bmi": float(member.get("bmi", 0) or 0),
            "age": int(member.get("age", 0) or 0),
            "smoker": bool(member.get("smoker", False)),
            "raw_json": json.dumps(body),
        })

    if not docs:
        log.warning("no auth requests to upload")
        return 0

    log.info("embedding %d auth requests", len(docs))
    embeds = _embed_batch(aoai, [d["clinical_notes"] or d["decision_rationale"] or d["auth_request_id"] for d in docs])
    for d, e in zip(docs, embeds):
        d["embeddings"] = e

    search.upload_documents(documents=docs)
    log.info("uploaded %d docs to %s", len(docs), INDEX_AUTH_REQUESTS)
    return len(docs)


def main() -> None:
    load_env()
    aoai = _aoai_client()
    cred = credential()

    pdfs = sorted(p for p in INPUTS.glob("*.pdf"))
    auth_jsons = sorted((INPUTS / "auth-requests").glob("*.json"))

    pol_client = SearchClient(endpoint=search_endpoint(), index_name=INDEX_POLICIES, credential=cred)
    ar_client = SearchClient(endpoint=search_endpoint(), index_name=INDEX_AUTH_REQUESTS, credential=cred)

    ingest_policies(aoai, pol_client, pdfs)
    ingest_auth_requests(aoai, ar_client, auth_jsons)


if __name__ == "__main__":
    main()
