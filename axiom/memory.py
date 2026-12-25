"""
llm_engine/vector_memory.py

Local vector-database memory for Axiom AI narrative chunks.

Every piece of narrative embedded here carries a `turn_id` metadata tag.
This enables the surgical rollback required by the Checkpoint system:
when the player rewinds to turn N, all chunks with turn_id > N are
permanently deleted so they cannot bleed into the rebuilt timeline.

Backend: ChromaDB (persistent, local)
Embedding model: all-MiniLM-L6-v2 in its ONNX form (offline once downloaded, no torch).
Without it (not downloaded yet, refused by the settings, broken runtime) the same store
is searched by keywords alone: the game never waits for it.

Collection layout
-----------------
Collection name : "narrative_memory"
Document        : the text chunk
Metadata fields : save_id (str), turn_id (int), chunk_type (str)
ID              : UUID string, generated per chunk
"""

import json
import re
import threading
import weakref
from typing import Any

from axiom.logger import logger
from axiom.retrieval import fusion, lexical

_COLLECTION_NAME: str = "narrative_memory"
_EMBEDDING_SIZE: int = 384

# The model reads 256 tokens, about 600 characters of French: past that, the end of a turn
# would not exist for it. Shorter passages also cost the narrator fewer words to read.
_PASSAGE_CHARS: int = 500
_PASSAGES_PER_TURN: int = 2  # in one answer: a single long scene must not take all the room
# Reciprocal rank fusion: small, so that the first answers of ONE way of searching weigh more
# than what both find middling (a name found by keywords was lost with the usual 60).
_FUSION_K: int = 3

# --- Scoring calibration ----------------------------------------------------
# Algorithm adapted from Hindsight (MIT, search/reranking.py::apply_combined_scoring).
# Instead of letting recency *multiply down* a relevant memory (old behaviour:
# semantic × time_weight, time_weight in [0.10, 1.0] — a 200-turn-old but highly
# relevant memory was crushed to 10% of its score), recency is applied as a
# *multiplicative modulation around a neutral 0.5*:
#
#     recency_boost = 1 + RECENCY_ALPHA * (recency - 0.5)   # in [1-α/2, 1+α/2]
#     final_score   = semantic_score * recency_boost
#
# So semantic relevance stays the dominant signal and recency only nudges the
# order (±α/2). recency itself decays linearly over the turn horizon and is held
# *neutral* (0.5 → boost 1.0) for lore / turn 0 / when no current turn is known.
_RECENCY_ALPHA: float = 0.2        # max relative recency adjustment → ±10%
_RECENCY_TURN_HORIZON: int = 100   # turns over which recency decays to its floor
_RECENCY_FLOOR: float = 0.1        # recency value of the oldest memories

# How many extra candidates each retrieval arm over-fetches before fusion/trim.
_CANDIDATE_FANOUT: int = 3
_CANDIDATE_FLOOR: int = 20

# Flat additive bump for a chunk that mentions a "focus" term (the current
# location, an on-scene character). Adapted from Hindsight's additive strategy
# boost (search/recall_boost.py, "medium" level = 0.2): added to the final score
# (base in ~[0,1] × recency), so on-scene memories surface without overriding a
# strong direct relevance match.
_FOCUS_BOOST: float = 0.25


def _recency_boost(turn_id: int, chunk_type: str, current_turn_id: int | None) -> float:
    """Recency as a multiplicative modulation around a neutral 0.5.

    Returns a factor in ``[1 - α/2, 1 + α/2]``. Held neutral (1.0) for lore, the
    seed turn (0), or when no current turn is known, so old-but-relevant memories
    are nudged, never crushed (see module-level scoring note).
    """
    if current_turn_id is None or chunk_type == "lore" or turn_id == 0:
        recency = 0.5
    else:
        age = max(0, current_turn_id - turn_id)
        recency = max(_RECENCY_FLOOR, 1.0 - (age / _RECENCY_TURN_HORIZON))
    return 1.0 + _RECENCY_ALPHA * (recency - 0.5)


def preload_embedding_runtime() -> bool:
    """Load the native runtime on the *calling* (main) thread. Never raises.

    The model is used on worker threads; loading native libraries from a secondary thread
    while Qt is running has crashed the process before (then with torch, see TICKET-067).
    """
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


class _EmbeddingSingleton:
    """The embedding model, loaded once per process."""
    _instance = None
    _fetching: threading.Thread | None = None
    _failed = False

    @classmethod
    def get(cls):
        """The model, or None when it cannot be used now. Downloaded in the background."""
        if cls._instance is None and not cls._failed and cls._fetching is None:
            from axiom.options import option_value
            if not option_value("axiom.rag:semantic", True):
                return None
            try:
                from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2
                # CPU: a graphics card, if any, is for the AI that tells the story.
                model = ONNXMiniLM_L6_V2(preferred_providers=["CPUExecutionProvider"])
                if (model.DOWNLOAD_PATH / model.EXTRACTED_FOLDER_NAME / "model.onnx").exists():
                    cls._load(model)
                else:
                    cls._fetching = threading.Thread(target=cls._load, args=(model,), daemon=True, name="axiom-memory-model")
                    cls._fetching.start()
            except Exception as exc:
                cls._give_up(exc)
        return cls._instance

    @classmethod
    def _load(cls, model: Any) -> None:
        try:
            model(["ready"])
            cls._instance = model
        except Exception as exc:
            cls._give_up(exc)

    @classmethod
    def _give_up(cls, exc: BaseException) -> None:
        cls._failed = True
        logger.warning(
            "Memories are searched by keywords only: the search model could not load (%s). On Windows, "
            "this usually means that the Microsoft Visual C++ Redistributable (x64) is missing.", exc,
        )


def passages(text: str) -> list[str]:
    """Cut a turn into passages that the model reads whole, at paragraphs then at sentences."""
    pieces: list[str] = []
    for paragraph in (p.strip() for p in text.split("\n")):
        if len(paragraph) > _PASSAGE_CHARS:
            pieces.extend(re.split(r"(?<=[.!?…。！？])\s*(?=\S)", paragraph))
        elif paragraph:
            pieces.append(paragraph)
    out: list[str] = []
    for piece in pieces:
        if out and len(out[-1]) + len(piece) < _PASSAGE_CHARS:
            out[-1] += "\n" + piece
        else:
            out.append(piece)
    return out


def _forget_former_model() -> None:
    """Stores made before the ONNX model name sentence-transformers as theirs, and ChromaDB
    rebuilds it on opening: PyTorch would load, on a worker thread, for nothing (the vectors
    are the same and always given). An inert class takes its place in ChromaDB's registry."""
    from chromadb.api.types import EmbeddingFunction
    from chromadb.utils import embedding_functions as chroma

    class FormerModel(EmbeddingFunction):
        def __init__(self, config: dict[str, Any] | None = None) -> None:
            self._config = dict(config or {})

        def __call__(self, input: Any) -> Any:  # noqa: A002 — ChromaDB's own name
            raise RuntimeError("Axiom AI always gives the vectors itself.")

        @staticmethod
        def name() -> str:
            return "sentence_transformer"

        @staticmethod
        def build_from_config(config: dict[str, Any]) -> "FormerModel":
            return FormerModel(config)

        def get_config(self) -> dict[str, Any]:
            return self._config

    chroma.known_embedding_functions["sentence_transformer"] = FormerModel


def chunk_id(save_id: str, turn_id: int, chunk_type: str, index: int) -> str:
    """Deterministic ChromaDB id of a memory chunk (TICKET-100)."""
    return f"{save_id}:{int(turn_id)}:{chunk_type}:{int(index)}"


_LIVE_VECTOR_MEMORIES: "weakref.WeakSet[VectorMemory]" = weakref.WeakSet()


def close_all_vector_memories() -> None:
    """Close all live VectorMemory ChromaDB clients to release file descriptors."""
    for vm in list(_LIVE_VECTOR_MEMORIES):
        try:
            vm.close()
        except Exception:
            pass
    try:
        from chromadb.api.shared_system_client import SharedSystemClient
        for ident, system in list(SharedSystemClient._identifier_to_system.items()):
            try:
                system.stop()
            except Exception:
                pass
            SharedSystemClient._identifier_to_system.pop(ident, None)
    except Exception:
        pass


class VectorMemory:
    """Local semantic memory store backed by ChromaDB.

    Args:
        persist_dir: Filesystem path where ChromaDB will store its data.
                     Created automatically if it does not exist.
    """

    def __init__(self, persist_dir: str, reranker: Any | None = None) -> None:
        self._persist_dir = persist_dir
        self._chroma_client = None
        self._collection = None
        # Set True if ChromaDB itself can't open the store: memory is then a no-op, so
        # the game stays playable instead of crashing every turn.
        self._disabled = False
        # Optional cross-encoder reranker (CrossEncoderReranker). OFF unless the
        # caller injects one; it self-disables to a no-op if its model can't load.
        self._reranker = reranker
        # BM25 index cache, keyed by the query's where-filter signature. Building a
        # BM25 index tokenises the whole corpus + computes IDF (the expensive part
        # of the lexical arm); rebuilding it identically every turn is wasteful for
        # a corpus that did not change (e.g. the lore subset, embedded once per
        # session). Value: (fingerprint, bm25, built_ids). The fingerprint is the
        # corpus's id-set — sound because a new chunk gets a new id and the only
        # in-place overwrite (embed_chunk upserting an existing deterministic id)
        # clears this cache, so an unchanged id-set means unchanged content. ``built_ids`` is the id order
        # the index was built against (Chroma's get() does not promise a stable
        # order across calls, and BM25 scoring aligns by position). The growing
        # narrative corpus changes its id-set each turn and correctly rebuilds.
        # (TICKET-078)
        self._bm25_cache: dict[str, tuple[int, Any, list[str]]] = {}
        _LIVE_VECTOR_MEMORIES.add(self)

    def close(self) -> None:
        """Release the underlying ChromaDB client and its open SQLite/HNSW file descriptors."""
        client = self._chroma_client
        self._chroma_client = None
        self._collection = None
        self._bm25_cache.clear()
        if client is None:
            return
        try:
            system = getattr(client, "_system", None)
            if system is not None and hasattr(system, "stop"):
                system.stop()
        except Exception:
            pass
        try:
            ident = getattr(client, "_identifier", None)
            if ident is not None:
                from chromadb.api.shared_system_client import SharedSystemClient
                SharedSystemClient._identifier_to_system.pop(ident, None)
        except Exception:
            pass

    def _ensure_connected(self) -> None:
        """Lazy-init ChromaDB only when first used.

        If the store cannot be opened, it is marked disabled rather than raising:
        callers then get empty results / no-ops.
        """
        if self._collection is not None or self._disabled:
            return

        try:
            import chromadb
            _forget_former_model()
            self._chroma_client = chromadb.PersistentClient(path=self._persist_dir)
            self._collection = self._chroma_client.get_or_create_collection(
                name=_COLLECTION_NAME,
                embedding_function=None,  # vectors are always given: see _write
            )
        except Exception as exc:
            self._disabled = True
            logger.warning("Memory of past turns disabled: its store could not be opened (%s).", exc)

    def _write(self, ids: list[str], texts: list[str], metadatas: list[dict[str, Any]]) -> None:
        """Store passages. Without the model they wait for it, marked "bare" (see _fill_in)."""
        model = _EmbeddingSingleton.get()
        if model is None:
            vectors: Any = [[0.0] * _EMBEDDING_SIZE for _ in texts]
            metadatas = [{**m, "bare": True} for m in metadatas]
        else:
            vectors = model(texts)
        self._collection.upsert(ids=ids, documents=texts, metadatas=metadatas, embeddings=vectors)
        self._bm25_cache.clear()

    def _fill_in(self, model: Any) -> None:
        """Give their vector to the passages stored while the model was not there."""
        bare = self._collection.get(where={"bare": {"$eq": True}}, include=["documents", "metadatas"])
        if bare["ids"]:
            self._collection.update(
                ids=bare["ids"], embeddings=model(bare["documents"]),
                metadatas=[{**m, "bare": False} for m in bare["metadatas"]],
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def embed_chunk(
        self,
        save_id: str,
        turn_id: int,
        text: str,
        chunk_type: str = "narrative",
        metadata_extra: dict[str, Any] | None = None,
        chunk_index: int | None = None,
    ) -> str:
        """Embed a text chunk and store it with turn_id metadata.

        The chunk id is deterministic, ``"{save_id}:{turn_id}:{chunk_type}:{idx}"``,
        and written with ``upsert`` (TICKET-100): embedding the same chunk of the
        same turn again (a turn replayed after a rewind) replaces it instead of
        adding a duplicate.

        Args:
            metadata_extra: Optional extra metadata merged into the chunk record
                (e.g. a lore entry's ``entry_id``). The core keys (save_id,
                turn_id, chunk_type) always take precedence.
            chunk_index: Position of the chunk within (turn, chunk_type). Callers
                that know it (one narrative chunk per turn → 0) pass it so a
                replay overwrites. ``None`` appends: next free index of that
                turn and type.
        """
        if not text or not text.strip():
            raise ValueError("Cannot embed empty or whitespace-only text.")

        self._ensure_connected()
        if self._disabled:
            return ""
        if chunk_index is None:
            chunk_index = self._next_chunk_index(save_id, turn_id, chunk_type)
        doc_id = chunk_id(save_id, turn_id, chunk_type, chunk_index)
        metadata: dict[str, Any] = dict(metadata_extra or {})
        metadata.update({
            "save_id": save_id,
            "turn_id": turn_id,
            "chunk_type": chunk_type,
        })
        self._write([doc_id], [text], [metadata])
        return doc_id

    def _next_chunk_index(self, save_id: str, turn_id: int, chunk_type: str) -> int:
        """First unused index among this (save, turn, type)'s deterministic ids."""
        existing = self._collection.get(
            where={"$and": [
                {"save_id": {"$eq": save_id}},
                {"turn_id": {"$eq": turn_id}},
                {"chunk_type": {"$eq": chunk_type}},
            ]},
            include=[],
        )
        used = set(existing.get("ids", []) or [])
        idx = 0
        while chunk_id(save_id, turn_id, chunk_type, idx) in used:
            idx += 1
        return idx

    def query(
        self,
        save_id: str,
        query_text: str,
        k: int = 5,
        current_turn_id: int | None = None,
        max_turn_id: int | None = None,
        focus_terms: list[str] | None = None,
        chunk_type: str | None = None,
        exclude_chunk_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve the top-k most relevant chunks using hybrid scored search.

        Args:
            focus_terms: Optional "here-and-now" terms (current location name,
                on-scene character names). A chunk whose text mentions any of
                them gets a small additive boost so memories about the current
                scene surface more readily. No effect when omitted.
            chunk_type: Restrict the search to chunks of this type (e.g. "lore").
            exclude_chunk_type: Exclude chunks of this type (e.g. the narrative
                query passes "lore" so lore entries never eat its k budget).

        Each returned candidate carries ``entry_id`` (the chunk's source id when
        one was stored, e.g. a lore entry's id; otherwise ``None``).
        """
        if not query_text or not query_text.strip():
            raise ValueError("Query text must not be empty.")

        self._ensure_connected()
        if self._disabled:
            return []
        # Over-fetch candidates per arm before fusion/trim so a good chunk that
        # ranks mid-pack in one arm can still be rescued by the other.
        fanout = max(k * _CANDIDATE_FANOUT, _CANDIDATE_FLOOR)

        # Build filter condition (shared by both arms). Chroma needs an explicit
        # $and once there is more than one clause.
        clauses: list[dict[str, Any]] = [{"save_id": {"$eq": save_id}}]
        if max_turn_id is not None:
            clauses.append({"turn_id": {"$lte": max_turn_id}})
        if chunk_type is not None:
            clauses.append({"chunk_type": {"$eq": chunk_type}})
        if exclude_chunk_type is not None:
            clauses.append({"chunk_type": {"$ne": exclude_chunk_type}})
        where_cond: dict[str, Any] = clauses[0] if len(clauses) == 1 else {"$and": clauses}

        # Each save has its OWN collection (persist_dir is per save_id), so
        # count() is exactly this save's chunk count — a cheap metadata read.
        available = self._collection.count()
        if available == 0:
            return []

        fetch_k = min(fanout, available)

        # --- Arm 1: semantic (ChromaDB ANN) -------------------------------
        sem_ids, sem_docs, sem_metas, sem_dists = [], [], [], []
        model = _EmbeddingSingleton.get()
        if model is not None:
            self._fill_in(model)
            sem = self._collection.query(
                query_embeddings=model([query_text]),
                n_results=fetch_k,
                where=where_cond,
                include=["documents", "metadatas", "distances"],
            )
            sem_ids, sem_docs, sem_metas, sem_dists = (
                sem[part][0] for part in ("ids", "documents", "metadatas", "distances"))

        # Per-doc record store, keyed by Chroma's stable chunk id.
        records: dict[str, dict[str, Any]] = {}
        for did, doc, meta, dist in zip(sem_ids, sem_docs, sem_metas, sem_dists):
            records[did] = {
                "text": doc,
                "turn_id": int(meta.get("turn_id", 0)),
                "chunk_type": str(meta.get("chunk_type", "narrative")),
                "entry_id": meta.get("entry_id"),
                "distance": float(dist),
                "semantic_score": max(0.0, 1.0 - (float(dist) / 2.0)),
            }
        semantic_ranked = list(sem_ids)

        # --- Arm 2: lexical (BM25 over the save's corpus) -----------------
        # Lexical recall can surface an exact token (a name, an item) the
        # embedding arm misses. Needs the actual texts, so we fetch the corpus
        # here (degrades to semantic-only if rank_bm25 is unavailable).
        lexical_ranked: list[str] = []
        if lexical.is_available():
            corpus = self._collection.get(
                where=where_cond,
                include=["documents", "metadatas"],
            )
            corpus_ids = corpus.get("ids", []) or []
            corpus_docs = corpus.get("documents", []) or []
            corpus_metas = corpus.get("metadatas", []) or []
            # Reuse a cached BM25 index when the corpus (id-set) is unchanged;
            # otherwise (re)build and cache it. Skips tokenising + IDF for stable
            # corpora like the lore subset (TICKET-078).
            cache_key = json.dumps(where_cond, sort_keys=True)
            fingerprint = hash(frozenset(corpus_ids))
            cached = self._bm25_cache.get(cache_key)
            if cached is not None and cached[0] == fingerprint:
                _, bm25, ranked_ids = cached
            else:
                bm25 = lexical.build_bm25(corpus_docs)
                ranked_ids = corpus_ids  # the order the index was built against
                # A handful of stable query shapes in play; rewind/replay can add
                # transient max_turn_id variants, so cap to avoid slow growth.
                if len(self._bm25_cache) >= 8:
                    self._bm25_cache.clear()
                self._bm25_cache[cache_key] = (fingerprint, bm25, ranked_ids)
            lexical_ranked = lexical.rank_with_bm25(bm25, query_text, ranked_ids)[:fetch_k]
            # Backfill records for lexical-only hits the semantic arm never saw.
            meta_by_id = dict(zip(corpus_ids, corpus_metas))
            doc_by_id = dict(zip(corpus_ids, corpus_docs))
            for did in lexical_ranked:
                if did not in records:
                    meta = meta_by_id.get(did, {}) or {}
                    records[did] = {
                        "text": doc_by_id.get(did, ""),
                        "turn_id": int(meta.get("turn_id", 0)),
                        "chunk_type": str(meta.get("chunk_type", "narrative")),
                        "entry_id": meta.get("entry_id"),
                        "distance": None,
                        "semantic_score": 0.0,
                    }

        # --- Fuse + score -------------------------------------------------
        if lexical_ranked:
            # Two arms → Reciprocal Rank Fusion. The (batch-normalised) RRF score
            # is the post-fusion base: it stays smooth (a doc found by both arms
            # outscores one found by a single arm) and incomparable per-arm scales
            # never leak in. No cross-encoder yet — item 3 will replace this base.
            fused = fusion.reciprocal_rank_fusion([
                fusion.cap_per_source(semantic_ranked, fetch_k),
                fusion.cap_per_source(lexical_ranked, fetch_k),
            ], k=_FUSION_K)
            order = [doc_id for doc_id, _ in fused]
            max_rrf = max((score for _, score in fused), default=1.0) or 1.0
            base_by_id = {doc_id: score / max_rrf for doc_id, score in fused}
        else:
            # Single arm → keep the smooth semantic score as the base.
            order = semantic_ranked
            base_by_id = {did: records[did]["semantic_score"] for did in order}

        # The first answer of each way of searching always has its place.
        best = {arm[0] for arm in (semantic_ranked, lexical_ranked) if arm}

        # Optional cross-encoder rerank: the most accurate relevance signal,
        # replacing the fused base when enabled. No-op (None) when unavailable,
        # leaving the fused/semantic base untouched.
        if self._reranker is not None and order:
            ce_scores = self._reranker.rerank(
                query_text, [records[did]["text"] for did in order]
            )
            if ce_scores is not None:
                best = set()
                base_by_id = {did: ce_scores[i] for i, did in enumerate(order)}

        # Pre-tokenise focus terms once: a chunk matches a term when all of the
        # term's tokens appear in it (so "Black Keep" needs both, but a single
        # name still matches), avoiding substring false positives.
        focus_token_sets: list[set[str]] = []
        for term in focus_terms or []:
            toks = set(lexical.tokenize(term))
            if toks:
                focus_token_sets.append(toks)

        candidates: list[dict[str, Any]] = []
        for doc_id in order:
            rec = records.get(doc_id)
            if rec is None:
                continue
            boost = _recency_boost(rec["turn_id"], rec["chunk_type"], current_turn_id)
            score = base_by_id[doc_id] * boost
            if focus_token_sets:
                chunk_tokens = set(lexical.tokenize(rec["text"]))
                if any(fs <= chunk_tokens for fs in focus_token_sets):
                    score += _FOCUS_BOOST
            candidates.append({
                "id": doc_id,
                "text": rec["text"],
                "turn_id": rec["turn_id"],
                "chunk_type": rec["chunk_type"],
                "entry_id": rec.get("entry_id"),
                "distance": rec["distance"],
                "score": score,
            })

        # Sort by final score descending and take top k
        candidates.sort(key=lambda x: x["score"], reverse=True)
        kept: list[tuple[bool, dict[str, Any]]] = []
        taken: dict[Any, int] = {}
        for candidate in candidates:
            lore = candidate["chunk_type"] == "lore" and candidate["entry_id"]
            source = lore or (candidate["chunk_type"], candidate["turn_id"])
            taken[source] = taken.get(source, 0) + 1
            if taken[source] <= (1 if lore else _PASSAGES_PER_TURN):
                kept.append((candidate.pop("id") not in best, candidate))
        if k > len(best):
            kept.sort(key=lambda pair: pair[0])  # stable: by score within each group
        return sorted((c for _, c in kept[:k]), key=lambda x: x["score"], reverse=True)

    def sync_lore(self, save_id: str, entries: list[dict[str, Any]]) -> int:
        """Re-embed this save's Lore Book entries (idempotent).

        Deletes any existing lore chunks for the save, then embeds each entry
        tagged ``chunk_type="lore"`` and ``turn_id=0`` (timeless → survives any
        rewind) with its ``entry_id`` in metadata, so a retrieval hit maps back to
        the structured row for link expansion. Call once per session (and after a
        hot reload) to keep lore embeddings in sync with the definition. No-op
        when the embedding runtime is unavailable.

        Args:
            save_id: The save whose lore embeddings are (re)built.
            entries: Lore rows, each a dict with ``entry_id`` and ``text``.

        Returns:
            The number of entries embedded (0 when embeddings are disabled).
        """
        self._ensure_connected()
        if self._disabled:
            return 0
        # Drop existing lore chunks for this save, then rebuild from the current
        # definition (handles edits / hot reload without leaving stale entries).
        existing = self._collection.get(
            where={"$and": [
                {"save_id": {"$eq": save_id}},
                {"chunk_type": {"$eq": "lore"}},
            ]}
        )
        stale_ids = existing.get("ids", []) or []
        if stale_ids:
            self._collection.delete(ids=stale_ids)
            self._bm25_cache.clear()

        count = index = 0
        for entry in entries:
            text = (entry.get("text") or "").strip()
            entry_id = entry.get("entry_id")
            if not text or not entry_id:
                continue
            ids, texts, metas = [], [], []
            for passage in passages(text):
                ids.append(chunk_id(save_id, 0, "lore", index))
                texts.append(passage)
                metas.append({"save_id": save_id, "turn_id": 0, "chunk_type": "lore", "entry_id": str(entry_id)})
                index += 1
            self._write(ids, texts, metas)
            count += 1
        return count

    def rollback(self, save_id: str, target_turn_id: int) -> int:
        """Delete all chunks for a save with turn_id strictly greater than target."""
        self._ensure_connected()
        if self._disabled:
            return 0
        # ChromaDB's $gt operator requires a numeric type
        result = self._collection.get(
            where={
                "$and": [
                    {"save_id": {"$eq": save_id}},
                    {"turn_id": {"$gt": target_turn_id}},
                ]
            }
        )

        ids_to_delete: list[str] = result["ids"]
        if ids_to_delete:
            self._collection.delete(ids=ids_to_delete)
            self._bm25_cache.clear()

        return len(ids_to_delete)

    def copy_to(
        self,
        target: "VectorMemory",
        src_save_id: str,
        dst_save_id: str,
        max_turn_id: int,
    ) -> int:
        """Copy this save's chunks up to ``max_turn_id`` into ``target`` (save fork).

        Embeddings are copied as is (no re-embedding); ids are re-derived for the
        new save. Returns the number of chunks copied (0 when a store is disabled).
        """
        self._ensure_connected()
        target._ensure_connected()
        if self._disabled or target._disabled:
            return 0
        res = self._collection.get(
            where={"$and": [
                {"save_id": {"$eq": src_save_id}},
                {"turn_id": {"$lte": max_turn_id}},
            ]},
            include=["documents", "metadatas", "embeddings"],
        )
        ids = list(res.get("ids") or [])
        if not ids:
            return 0
        docs = list(res.get("documents") or [])
        metas = list(res.get("metadatas") or [])
        embs = res.get("embeddings")
        embs = [list(e) for e in embs] if embs is not None else None

        order = sorted(range(len(ids)), key=lambda i: ids[i])
        next_idx: dict[tuple[int, str], int] = {}
        new_ids, new_docs, new_metas, new_embs = [], [], [], []
        for i in order:
            meta = dict(metas[i] or {})
            turn = int(meta.get("turn_id", 0))
            ctype = str(meta.get("chunk_type", "narrative"))
            idx = next_idx.get((turn, ctype), 0)
            next_idx[(turn, ctype)] = idx + 1
            meta["save_id"] = dst_save_id
            new_ids.append(chunk_id(dst_save_id, turn, ctype, idx))
            new_docs.append(docs[i])
            new_metas.append(meta)
            if embs is not None:
                new_embs.append(embs[i])
        kwargs: dict[str, Any] = {"ids": new_ids, "documents": new_docs, "metadatas": new_metas}
        if embs is not None:
            kwargs["embeddings"] = new_embs
        target._collection.upsert(**kwargs)
        target._bm25_cache.clear()
        return len(new_ids)

    def update_turn_narrative(
        self,
        save_id: str,
        turn_id: int,
        new_text: str,
        chunk_type: str = "narrative",
    ) -> None:
        """The memory of this turn is now ``new_text``, whatever it held before."""
        self._ensure_connected()
        if self._disabled:
            return
        
        result = self._collection.get(
            where={
                "$and": [
                    {"save_id": {"$eq": save_id}},
                    {"turn_id": {"$eq": turn_id}},
                    {"chunk_type": {"$eq": chunk_type}},
                ]
            }
        )
        ids_to_delete: list[str] = result["ids"]
        if ids_to_delete:
            self._collection.delete(ids=ids_to_delete)
            self._bm25_cache.clear()
        
        if new_text and new_text.strip():
            texts = passages(new_text)
            self._write(
                [chunk_id(save_id, turn_id, chunk_type, i) for i in range(len(texts))], texts,
                [{"save_id": save_id, "turn_id": turn_id, "chunk_type": chunk_type} for _ in texts],
            )


def open_vector_memory(persist_dir: str) -> VectorMemory:
    """The semantic memory of a save, with the reranker if the settings ask for it."""
    from axiom.config import load_config
    from axiom.retrieval.reranker import CrossEncoderReranker

    wanted = bool(getattr(load_config(), "memory_reranker_enabled", False))
    return VectorMemory(persist_dir=persist_dir, reranker=CrossEncoderReranker() if wanted else None)
