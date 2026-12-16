"""Rerank Research Desk report excerpts with OCI Generative AI."""

import logging

from oci.exceptions import RequestException, ServiceError
from oci.generative_ai_inference.models import OnDemandServingMode, RerankTextDetails


RERANK_MODEL = "cohere.rerank-v4.0-fast"
RERANK_CANDIDATES = 20
RERANK_RESULTS = 5
VECTOR_RESULTS = 6

logger = logging.getLogger(__name__)


def rerank_report_sources(client, compartment, question, sources):
    """Return the best report excerpts, preserving their citation metadata."""
    top_n = min(RERANK_RESULTS, len(sources))
    if len(sources) < 2:
        return sources

    logger.info("Reranking %d report excerpts", len(sources))
    try:
        result = client.rerank_text(RerankTextDetails(
            compartment_id=compartment,
            serving_mode=OnDemandServingMode(model_id=RERANK_MODEL),
            input=question,
            documents=[source["excerpt"] for source in sources],
            top_n=top_n,
        ))
    except (ServiceError, RequestException) as error:
        logger.warning("Report reranking failed (%s). Using vector order.", type(error).__name__)
        return sources[:VECTOR_RESULTS]

    ranks = result.data.document_ranks or []
    indices = [rank.index for rank in ranks]
    if (len(indices) != top_n
            or any(type(index) is not int or not 0 <= index < len(sources) for index in indices)
            or len(set(indices)) != len(indices)):
        logger.warning("Report reranker returned invalid positions. Using vector order.")
        return sources[:VECTOR_RESULTS]

    for position, rank in enumerate(ranks, start=1):
        logger.info("Rerank position %d | original vector position %d | score %s",
                    position, rank.index + 1, rank.relevance_score)
    return [
        {**sources[rank.index], "rerank_score": rank.relevance_score}
        for rank in ranks
    ]
