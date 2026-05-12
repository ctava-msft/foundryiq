"""Create / update the two Azure AI Search indexes used by the showcase.

* ``pa-policies``       — chunked + vectorized PA policy text (KS1 backing).
* ``pa-auth-requests``  — one doc per prior-authorization JSON (KS2 backing).

Auth uses ``DefaultAzureCredential`` (AI Search has local auth disabled).
"""
from __future__ import annotations

import logging

from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    ExhaustiveKnnAlgorithmConfiguration,
    ExhaustiveKnnParameters,
    HnswAlgorithmConfiguration,
    HnswParameters,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
    VectorSearch,
    VectorSearchAlgorithmKind,
    VectorSearchAlgorithmMetric,
    VectorSearchProfile,
)

from _common import (
    EMBEDDING_DIMENSIONS,
    INDEX_AUTH_REQUESTS,
    INDEX_POLICIES,
    credential,
    load_env,
    search_endpoint,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("create")


def _vector_search() -> VectorSearch:
    return VectorSearch(
        algorithms=[
            HnswAlgorithmConfiguration(
                name="hnsw",
                kind=VectorSearchAlgorithmKind.HNSW,
                parameters=HnswParameters(metric=VectorSearchAlgorithmMetric.COSINE),
            ),
            ExhaustiveKnnAlgorithmConfiguration(
                name="exhaustive",
                kind=VectorSearchAlgorithmKind.EXHAUSTIVE_KNN,
                parameters=ExhaustiveKnnParameters(metric=VectorSearchAlgorithmMetric.COSINE),
            ),
        ],
        profiles=[
            VectorSearchProfile(name="default", algorithm_configuration_name="hnsw"),
            VectorSearchProfile(name="exhaustive", algorithm_configuration_name="exhaustive"),
        ],
    )


def _policies_index() -> SearchIndex:
    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SimpleField(name="policy_id", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SearchableField(name="policy_title", type=SearchFieldDataType.String, analyzer_name="en.microsoft"),
        SimpleField(name="policy_type", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SimpleField(name="lines_of_business", type=SearchFieldDataType.Collection(SearchFieldDataType.String), filterable=True, facetable=True),
        SimpleField(name="procedure_codes", type=SearchFieldDataType.Collection(SearchFieldDataType.String), filterable=True, facetable=True),
        SimpleField(name="denial_classifications", type=SearchFieldDataType.Collection(SearchFieldDataType.String), filterable=True, facetable=True),
        SimpleField(name="effective_date", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="revision_date", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="page_num", type=SearchFieldDataType.Int32, filterable=True),
        SimpleField(name="chunk_num", type=SearchFieldDataType.Int32, filterable=True),
        SearchableField(name="chunk", type=SearchFieldDataType.String, analyzer_name="en.microsoft"),
        SimpleField(name="url", type=SearchFieldDataType.String),
        SearchField(
            name="embeddings",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=EMBEDDING_DIMENSIONS,
            vector_search_profile_name="default",
        ),
    ]
    semantic = SemanticSearch(
        default_configuration_name="default-semantic-config",
        configurations=[
            SemanticConfiguration(
                name="default-semantic-config",
                prioritized_fields=SemanticPrioritizedFields(
                    title_field=SemanticField(field_name="policy_title"),
                    content_fields=[SemanticField(field_name="chunk")],
                    keywords_fields=[
                        SemanticField(field_name="procedure_codes"),
                        SemanticField(field_name="denial_classifications"),
                    ],
                ),
            )
        ],
    )
    return SearchIndex(
        name=INDEX_POLICIES,
        fields=fields,
        vector_search=_vector_search(),
        semantic_search=semantic,
    )


def _auth_requests_index() -> SearchIndex:
    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SimpleField(name="auth_request_id", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="policy_id", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SimpleField(name="line_of_business", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SimpleField(name="procedure_codes", type=SearchFieldDataType.Collection(SearchFieldDataType.String), filterable=True, facetable=True),
        SimpleField(name="diagnosis_codes", type=SearchFieldDataType.Collection(SearchFieldDataType.String), filterable=True, facetable=True),
        SimpleField(name="expected_decision", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SearchableField(name="clinical_notes", type=SearchFieldDataType.String, analyzer_name="en.microsoft"),
        SearchableField(name="decision_rationale", type=SearchFieldDataType.String, analyzer_name="en.microsoft"),
        SimpleField(name="bmi", type=SearchFieldDataType.Double, filterable=True),
        SimpleField(name="age", type=SearchFieldDataType.Int32, filterable=True),
        SimpleField(name="smoker", type=SearchFieldDataType.Boolean, filterable=True),
        SimpleField(name="raw_json", type=SearchFieldDataType.String),
        SearchField(
            name="embeddings",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=EMBEDDING_DIMENSIONS,
            vector_search_profile_name="default",
        ),
    ]
    semantic = SemanticSearch(
        default_configuration_name="default-semantic-config",
        configurations=[
            SemanticConfiguration(
                name="default-semantic-config",
                prioritized_fields=SemanticPrioritizedFields(
                    title_field=SemanticField(field_name="auth_request_id"),
                    content_fields=[
                        SemanticField(field_name="clinical_notes"),
                        SemanticField(field_name="decision_rationale"),
                    ],
                    keywords_fields=[
                        SemanticField(field_name="procedure_codes"),
                        SemanticField(field_name="diagnosis_codes"),
                    ],
                ),
            )
        ],
    )
    return SearchIndex(
        name=INDEX_AUTH_REQUESTS,
        fields=fields,
        vector_search=_vector_search(),
        semantic_search=semantic,
    )


def main() -> None:
    load_env()
    client = SearchIndexClient(endpoint=search_endpoint(), credential=credential())
    for idx in (_policies_index(), _auth_requests_index()):
        result = client.create_or_update_index(idx)
        log.info("created/updated index %s", result.name)


if __name__ == "__main__":
    main()
