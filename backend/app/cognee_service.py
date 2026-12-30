import os
import re
from typing import Any

import cognee
from fastapi.encoders import jsonable_encoder
from starlette.datastructures import UploadFile
from cognee.modules.users.models import User
from cognee.modules.retrieval.hybrid.context import extract_context_object_ids
from cognee.modules.retrieval.utils.used_graph_elements import extract_from_edges, extract_from_scored_results, is_edge_list

from app.memory.common import MEMORY_DATASET
from app.memory.personalization import answer_sources


DEFAULT_DATASET = MEMORY_DATASET
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_UPLOAD_FILES = 10

STRATEGY_GUIDE = {
    "AUTO": "Routes by query intent to a low-cost retrieval or an answer-producing strategy.",
    "CHUNKS": "Semantic vector search over document passages; lowest-cost semantic retrieval.",
    "CHUNKS_LEXICAL": "BM25 keyword search for exact names, phrases, and identifiers.",
    "SUMMARIES": "Semantic search over stored summaries.",
    "RAG_COMPLETION": "Semantic passage retrieval with an LLM-written answer.",
    "HYBRID_COMPLETION": "Combines document chunks and graph neighborhoods for general questions.",
    "HYBRID_COMPLETION_DECOMPOSITION": "Splits multi-part questions, then combines hybrid results; higher cost.",
    "GRAPH_COMPLETION": "Graph relationship retrieval for connection and dependency questions.",
    "GRAPH_COMPLETION_COT": "Iterative graph reasoning; higher cost.",
    "GRAPH_COMPLETION_CONTEXT_EXTENSION": "Iteratively expands graph context; higher cost.",
    "GRAPH_COMPLETION_DECOMPOSITION": "Splits a question before graph retrieval; higher cost.",
    "GRAPH_SUMMARY_COMPLETION": "Answers from summaries of graph context.",
    "TEMPORAL": "Hybrid retrieval reranked around a time range.",
    "BROAD": "Dataset-wide counts, lists, comparisons, and summaries; can be expensive on large datasets.",
    "FEELING_LUCKY": "Asks Cognee to select a strategy with an LLM; adds routing cost.",
    "AGENTIC_COMPLETION": "Multi-step retrieval with Cognee skills and tools; higher cost.",
    "CODE": "Deterministic code-graph retrieval; requires code data and code_query options.",
    "CODING_RULES": "Retrieves coding rules stored in the graph.",
    "SKILLS": "Discovers skills stored in one dataset.",
    "GRAPH_REPORT": "Builds a report about graph structure; uses an LLM.",
    "NATURAL_LANGUAGE": "Generates and runs Cypher from natural language; guarded by ALLOW_CYPHER_QUERY.",
    "CYPHER": "Runs raw Cypher; guarded by ALLOW_CYPHER_QUERY.",
    "TRIPLET_COMPLETION": "Deprecated Cognee alias for GRAPH_COMPLETION.",
}

_TIME_QUERY = re.compile(
    r"\b(today|yesterday|tomorrow|last\s+(?:week|month|year|quarter)|this\s+(?:week|month|year|quarter)|"
    r"next\s+(?:week|month|year|quarter)|in\s+20\d{2}|20\d{2}|"
    r"(?:before|after|since|during)\s+(?:20\d{2}|last\s+(?:week|month|year|quarter)|"
    r"the\s+(?:beginning|end|start)\s+of\s+(?:20\d{2}|last\s+year)))\b",
    re.IGNORECASE,
)
_DATASET_AGGREGATION_QUERY = re.compile(
    r"\b(count|how many|total|list\s+(?:all|every)|compare\s+(?:all|every))\b",
    re.IGNORECASE,
)
_OVERVIEW_QUERY = re.compile(
    r"\b(overview|overall|summari[sz]e|summary|big picture|current (?:state|status)|"
    r"across (?:the|my|these|all) (?:dataset|documents|files|conversations|notes))\b",
    re.IGNORECASE,
)
_GRAPH_QUERY = re.compile(
    r"\b(related|relationship|connect(?:ed|ion)?|depend(?:s|ency|encies)?|cause(?:s|d)?|"
    r"impact|influence|between|link(?:ed|s)?|associated)\b",
    re.IGNORECASE,
)
_EXACT_QUERY = re.compile(
    r'"[^"\n]{2,}"|\b(exact phrase|exact wording|literal|identifier|filename|function name|class name)\b|'
    r"\b[A-Za-z_][A-Za-z0-9_]*[_][A-Za-z0-9_]+\b|\b[A-Za-z_]*[0-9][A-Za-z0-9_]*\b",
    re.IGNORECASE,
)
_MULTI_QUERY = re.compile(r"\b(each|separately|multiple questions|first .* then|and also)\b", re.IGNORECASE)


class KnowledgeInputError(ValueError):
    """A knowledge request is invalid before it reaches Cognee."""


def _serialize_result(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return jsonable_encoder(value)


async def ingest_text(text: str, dataset_name: str, user: User) -> Any:
    if not text.strip():
        raise KnowledgeInputError("Text must contain at least one non-whitespace character.")
    if text.strip().lower().startswith(("http://", "https://")):
        raise KnowledgeInputError("Web URLs are not accepted as text input. Upload a local file or paste text.")

    result = await cognee.add(text, dataset_name=dataset_name, user=user, run_in_background=False)
    return _serialize_result(result)


async def ingest_files(files: list[UploadFile], dataset_name: str, user: User) -> Any:
    if not files:
        raise KnowledgeInputError("Upload at least one file.")
    if len(files) > MAX_UPLOAD_FILES:
        raise KnowledgeInputError(f"Upload no more than {MAX_UPLOAD_FILES} files at a time.")

    for upload in files:
        upload.file.seek(0, 2)
        size = upload.file.tell()
        await upload.seek(0)
        if size > MAX_UPLOAD_BYTES:
            raise KnowledgeInputError(f"'{upload.filename or 'upload'}' exceeds the 25 MiB file limit.")
        if size == 0:
            raise KnowledgeInputError(f"'{upload.filename or 'upload'}' is empty.")

    result = await cognee.add(files, dataset_name=dataset_name, user=user, run_in_background=False)
    return _serialize_result(result)


async def cognify_dataset(dataset_name: str, user: User) -> Any:
    result = await cognee.cognify(datasets=[dataset_name], user=user, run_in_background=False)
    return _serialize_result(result)


async def search_dataset(
    query: str,
    dataset_name: str,
    query_type: str,
    top_k: int,
    user: User,
    strategy_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    strategy = resolve_strategy(query, query_type)
    search_type = getattr(cognee.SearchType, strategy, None)
    if search_type is None:
        raise KnowledgeInputError("Unsupported search type.")

    if strategy in {"CYPHER", "NATURAL_LANGUAGE"} and os.getenv("ALLOW_CYPHER_QUERY", "false").lower() not in {
        "true",
        "1",
        "yes",
    }:
        raise KnowledgeInputError(
            f"{strategy} is disabled by Cognee. Enable ALLOW_CYPHER_QUERY only for a trusted local environment."
        )

    options = strategy_options or {}
    if strategy == "CODE" and not options.get("code_query"):
        raise KnowledgeInputError("CODE strategy requires strategy_options.code_query.")
    if strategy == "AGENTIC_COMPLETION" and not (options.get("skills") or options.get("tools")):
        raise KnowledgeInputError("AGENTIC_COMPLETION requires configured Cognee skills or tools.")

    kwargs = {
        "query_text": query,
        "query_type": search_type,
        "datasets": [dataset_name],
        "top_k": top_k,
        "user": user,
    }
    allowed_options = {
        "code_query",
        "include_references",
        "max_iter",
        "neighborhood_depth",
        "neighborhood_seed_top_k",
        "retriever_specific_config",
        "skills",
        "tools",
        "wide_search_top_k",
    }
    kwargs.update({key: value for key, value in options.items() if key in allowed_options and value is not None})
    if strategy in {"GRAPH_COMPLETION", "HYBRID_COMPLETION", "HYBRID_COMPLETION_DECOMPOSITION"}:
        kwargs["retriever_specific_config"] = {
            "include_global_context_index": True,
            **(options.get("retriever_specific_config") or {}),
        }

    sources = answer_sources.get()
    if sources is not None and strategy in {
        "GRAPH_COMPLETION", "HYBRID_COMPLETION", "HYBRID_COMPLETION_DECOMPOSITION", "RAG_COMPLETION",
    }:
        kwargs["verbose"] = True
    results = await cognee.search(**kwargs)
    if kwargs.get("verbose") and sources is not None:
        answers = []
        for result in results:
            objects = result.get("objects_result")
            ids = None
            if result.get("text_result"):
                if isinstance(objects, dict):
                    ids = extract_context_object_ids(objects)
                elif is_edge_list(objects):
                    ids = extract_from_edges(objects)
                elif strategy == "RAG_COMPLETION" and isinstance(objects, list):
                    ids = extract_from_scored_results(objects)
            if ids:
                sources.update(ids.get("node_ids", []))
            answer = {key: value for key, value in result.items() if key.startswith("dataset_") or key == "error"}
            answer["search_result"] = result.get("text_result")
            answers.append(answer)
        results = answers
    return {
        "strategy": strategy,
        "requested_strategy": query_type.upper(),
        "results": [_serialize_result(result) for result in results],
    }


def resolve_strategy(query: str, requested: str) -> str:
    requested = requested.upper()
    if requested != "AUTO":
        if requested not in {item.name for item in cognee.SearchType}:
            raise KnowledgeInputError("Unsupported search strategy.")
        return requested

    if _TIME_QUERY.search(query):
        return "TEMPORAL"
    if _DATASET_AGGREGATION_QUERY.search(query):
        return "BROAD"
    is_multi_part = bool(_MULTI_QUERY.search(query) or query.count("?") > 1)
    if _OVERVIEW_QUERY.search(query):
        return "HYBRID_COMPLETION_DECOMPOSITION" if is_multi_part else "HYBRID_COMPLETION"
    if _EXACT_QUERY.search(query):
        return "CHUNKS_LEXICAL"
    if is_multi_part:
        return "HYBRID_COMPLETION_DECOMPOSITION"
    if _GRAPH_QUERY.search(query):
        return "GRAPH_COMPLETION"
    if re.search(r"\b(quote|passage|snippet|find the text|show the text)\b", query, re.IGNORECASE):
        return "CHUNKS"
    return "HYBRID_COMPLETION"


def list_search_strategies() -> list[dict[str, str]]:
    strategies = [
        {"name": strategy.name, "description": STRATEGY_GUIDE.get(strategy.name, "Cognee retrieval strategy.")}
        for strategy in cognee.SearchType
    ]
    return [{"name": "AUTO", "description": STRATEGY_GUIDE["AUTO"]}, *strategies]
