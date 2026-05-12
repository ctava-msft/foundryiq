"""Compare retrieval modes for a PA question.

Modes:
  * ``baseline-vector``  — single-shot vector top-k on ``pa-policies``.
  * ``baseline-hybrid``  — single-shot hybrid (keyword + vector) + semantic ranker.
  * ``agentic``          — Azure AI Search **knowledge agent** (multi-sub-query
                           planner over ``pa-policies`` + ``pa-auth-requests``).

Each run captures latency, the retrieved references, and a final grounded answer
from the chat model. Output is written to ``outputs/<timestamp>/<mode>.json``.
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List

import requests
from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery
from openai import AzureOpenAI

from _common import (
    AGENT_NAME,
    INDEX_AUTH_REQUESTS,
    INDEX_POLICIES,
    OUTPUTS,
    aoai_base_endpoint,
    chat_deployment,
    credential,
    embedding_deployment,
    load_env,
    search_endpoint,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("query")

API_VERSION = "2025-11-01-Preview"
KB_NAME = AGENT_NAME  # KB shares the name of the legacy agent
KS_POLICIES = "pa-policies-ks"
KS_AUTH_REQUESTS = "pa-auth-requests-ks"
SYSTEM_PROMPT = (
    "You are a prior-authorization decision support assistant for a US payer. "
    "Answer the user's question using ONLY the retrieved policy excerpts. "
    "Cite the policy id (e.g., MP.PA.133) and, when relevant, the procedure code. "
    "If the answer is not in the retrieved context, say so and decline. "
    "Be concise: at most 4 sentences."
)


def _aoai() -> AzureOpenAI:
    token = credential().get_token("https://cognitiveservices.azure.com/.default")
    return AzureOpenAI(
        azure_endpoint=aoai_base_endpoint(),
        api_key=token.token,
        api_version="2024-06-01",
    )


def _embed(client: AzureOpenAI, text: str) -> List[float]:
    return client.embeddings.create(model=embedding_deployment(), input=text).data[0].embedding


def _chat(client: AzureOpenAI, question: str, context: str) -> str:
    msgs = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Question: {question}\n\nRetrieved context:\n{context}"},
    ]
    resp = client.chat.completions.create(model=chat_deployment(), messages=msgs, temperature=0.1, max_tokens=400)
    return resp.choices[0].message.content or ""


def _select_fields() -> List[str]:
    return ["policy_id", "policy_title", "procedure_codes", "denial_classifications", "chunk", "page_num", "chunk_num"]


def _format_context(docs: List[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for i, d in enumerate(docs, start=1):
        parts.append(
            f"[{i}] policy={d.get('policy_id')} page={d.get('page_num')} chunk={d.get('chunk_num')}\n"
            f"{d.get('chunk','')[:1200]}"
        )
    return "\n\n".join(parts)


def _citations(docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            "policy_id": d.get("policy_id"),
            "page_num": d.get("page_num"),
            "chunk_num": d.get("chunk_num"),
            "score": d.get("@search.score"),
            "reranker_score": d.get("@search.reranker_score"),
        }
        for d in docs
    ]


# -------------------- baselines --------------------

def run_baseline_vector(question: str, aoai: AzureOpenAI) -> Dict[str, Any]:
    cred = credential()
    sc = SearchClient(endpoint=search_endpoint(), index_name=INDEX_POLICIES, credential=cred)
    vec = _embed(aoai, question)
    t0 = time.perf_counter()
    results = list(sc.search(
        search_text=None,
        vector_queries=[VectorizedQuery(vector=vec, k_nearest_neighbors=5, fields="embeddings")],
        select=_select_fields(),
        top=5,
    ))
    answer = _chat(aoai, question, _format_context(results))
    return {
        "mode": "baseline-vector",
        "latency_s": round(time.perf_counter() - t0, 3),
        "answer": answer,
        "citations": _citations(results),
    }


def run_baseline_hybrid(question: str, aoai: AzureOpenAI) -> Dict[str, Any]:
    cred = credential()
    sc = SearchClient(endpoint=search_endpoint(), index_name=INDEX_POLICIES, credential=cred)
    vec = _embed(aoai, question)
    t0 = time.perf_counter()
    results = list(sc.search(
        search_text=question,
        vector_queries=[VectorizedQuery(vector=vec, k_nearest_neighbors=5, fields="embeddings")],
        query_type="semantic",
        semantic_configuration_name="default-semantic-config",
        select=_select_fields(),
        top=5,
    ))
    answer = _chat(aoai, question, _format_context(results))
    return {
        "mode": "baseline-hybrid",
        "latency_s": round(time.perf_counter() - t0, 3),
        "answer": answer,
        "citations": _citations(results),
    }


# -------------------- agentic --------------------

def run_agentic(question: str, aoai: AzureOpenAI, reasoning_effort: str = "medium") -> Dict[str, Any]:
    """Call the AI Search Knowledge Agent ``retrieve`` endpoint, then synthesize an answer.

    The knowledge agent returns merged, re-ranked reference chunks from a single
    call (with internal sub-query planning). We then run the same chat model
    over those chunks to produce an answer comparable to the baselines.
    """
    url = f"{search_endpoint()}/knowledgeBases/{KB_NAME}/retrieve?api-version={API_VERSION}"
    token = credential().get_token("https://search.azure.com/.default").token
    body = {
        "messages": [
            {"role": "user", "content": [
                {"type": "text", "text": f"Instructions: {SYSTEM_PROMPT}\n\nQuestion: {question}"}
            ]},
        ],
        "knowledgeSourceParams": [
            {"knowledgeSourceName": KS_POLICIES, "kind": "searchIndex", "includeReferenceSourceData": True},
            {"knowledgeSourceName": KS_AUTH_REQUESTS, "kind": "searchIndex", "includeReferenceSourceData": True},
        ],
    }
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    t0 = time.perf_counter()
    resp = requests.post(url, headers=headers, data=json.dumps(body), timeout=120)
    if resp.status_code >= 300:
        log.error("agentic retrieve failed [%s]: %s", resp.status_code, resp.text[:600])
        resp.raise_for_status()
    data = resp.json()

    # Extract retrieved chunks (the agent flattens them into the first response message text).
    retrieved_text = ""
    for msg in data.get("response", []) or []:
        for c in msg.get("content", []) or []:
            if c.get("type") == "text":
                retrieved_text += c.get("text", "")

    # Try to surface structured chunks if present; otherwise pass the raw retrieved text as context.
    refs = data.get("references", []) or data.get("citations", [])
    context_parts: List[str] = []
    if refs:
        for i, r in enumerate(refs[:10], start=1):
            content = r.get("content") if isinstance(r, dict) else None
            context_parts.append(f"[{i}] {content or json.dumps(r)[:1200]}")
    if not context_parts and retrieved_text:
        context_parts.append(retrieved_text[:6000])
    context = "\n\n".join(context_parts)

    answer = _chat(aoai, question, context)
    latency = round(time.perf_counter() - t0, 3)
    return {
        "mode": "agentic",
        "latency_s": latency,
        "answer": answer,
        "citations": refs,
        "activity": data.get("activity", []),
    }


# -------------------- CLI --------------------

def main() -> None:
    load_env()
    parser = argparse.ArgumentParser()
    parser.add_argument("--question", "-q", required=False, help="Question to ask")
    parser.add_argument("--mode", choices=["baseline-vector", "baseline-hybrid", "agentic", "all"], default="all")
    parser.add_argument("--reasoning-effort", choices=["minimal", "low", "medium"], default="medium")
    parser.add_argument("--run-id", default=datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    args = parser.parse_args()

    question = args.question or input("Enter your PA question: ").strip()
    if not question:
        raise SystemExit("no question provided")

    aoai = _aoai()
    out_dir = OUTPUTS / args.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "question.txt").write_text(question, encoding="utf-8")

    modes = ["baseline-vector", "baseline-hybrid", "agentic"] if args.mode == "all" else [args.mode]
    results: Dict[str, Any] = {}
    for m in modes:
        log.info("running mode=%s", m)
        if m == "baseline-vector":
            results[m] = run_baseline_vector(question, aoai)
        elif m == "baseline-hybrid":
            results[m] = run_baseline_hybrid(question, aoai)
        else:
            results[m] = run_agentic(question, aoai, reasoning_effort=args.reasoning_effort)
        (out_dir / f"{m}.json").write_text(json.dumps(results[m], indent=2, default=str), encoding="utf-8")
        print(f"\n=== {m} ({results[m]['latency_s']}s) ===\n{results[m]['answer']}\n")

    log.info("wrote %s", out_dir)


if __name__ == "__main__":
    main()
