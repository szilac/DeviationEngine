"""Process settings sampled once at startup, after app.paths loads backend/.env."""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.paths import vector_store_dir


@dataclass(frozen=True)
class AppConfig:
    vector_store_path: Path
    vector_store_enabled: bool
    embedding_model: str
    # Keep numeric tuning as sampled strings until vector operations use it.
    embedding_dimensions: str
    embedding_task_type: str
    embedding_query_task_type: str
    rag_chunk_size: str
    rag_chunk_overlap: str
    rag_ground_truth_top_k: str
    rag_previous_gen_top_k: str
    rag_query_count: str
    log_level: str
    deepl_api_tier: str
    deepl_enabled: bool
    pollinations_api_key: str | None = field(repr=False)
    in_container: bool

    @classmethod
    def from_env(cls) -> "AppConfig":
        return cls(
            vector_store_path=vector_store_dir(),
            vector_store_enabled=os.getenv("VECTOR_STORE_ENABLED", "true").lower() == "true",
            embedding_model=os.getenv("EMBEDDING_MODEL", "gemini-embedding-001"),
            embedding_dimensions=os.getenv("EMBEDDING_DIMENSIONS", "768"),
            embedding_task_type=os.getenv("EMBEDDING_TASK_TYPE", "RETRIEVAL_DOCUMENT"),
            embedding_query_task_type=os.getenv("EMBEDDING_QUERY_TASK_TYPE", "RETRIEVAL_QUERY"),
            rag_chunk_size=os.getenv("RAG_CHUNK_SIZE", "800"),
            rag_chunk_overlap=os.getenv("RAG_CHUNK_OVERLAP", "50"),
            rag_ground_truth_top_k=os.getenv("RAG_GROUND_TRUTH_TOP_K", "10"),
            rag_previous_gen_top_k=os.getenv("RAG_PREVIOUS_GEN_TOP_K", "8"),
            rag_query_count=os.getenv("RAG_QUERY_COUNT", "4"),
            log_level=os.getenv("LOG_LEVEL") or "INFO",
            deepl_api_tier=os.getenv("DEEPL_API_TIER", "free"),
            deepl_enabled=os.getenv("DEEPL_ENABLED", "false").lower() in ("true", "1", "yes"),
            pollinations_api_key=os.getenv("POLLINATIONS_API_KEY"),
            in_container=os.getenv("DEVIATION_IN_DOCKER", "0") == "1",
        )


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    """Return the process snapshot. Tests can clear the cache to sample a different environment."""
    return AppConfig.from_env()
