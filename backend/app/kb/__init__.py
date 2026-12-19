"""Hybrid grounded knowledge engine: pgvector + tsvector RRF RAG & deterministic SQL rates."""
from app.kb.embedder import EMBED_DIM, embed_query, reciprocal_rank_fusion
from app.kb.handler import make_kb_handler

__all__ = ["EMBED_DIM", "embed_query", "make_kb_handler", "reciprocal_rank_fusion"]
