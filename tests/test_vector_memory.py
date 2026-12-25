"""
tests/test_vector_memory.py

Unit tests for llm_engine/vector_memory.py.

ChromaDB is used with a real PersistentClient (tmp_path isolation).
The SentenceTransformerEmbeddingFunction is mocked with a fast fake that
returns random-but-consistent unit vectors, avoiding any model downloads
and making the test suite deterministic and instant.
"""

import hashlib
import math
import random
from pathlib import Path
import threading
from unittest.mock import patch
from typing import List

import pytest

import chromadb
from chromadb import EmbeddingFunction, Documents, Embeddings

from axiom.memory import VectorMemory, _COLLECTION_NAME, _EmbeddingSingleton, passages

_MODEL_HOME = Path.home()  # before the fixtures move it


# ---------------------------------------------------------------------------
# Fake embedding function — proper ChromaDB EmbeddingFunction subclass
# ---------------------------------------------------------------------------

class _FakeEmbeddingFn(EmbeddingFunction[Documents]):
    """Deterministic 32-dim unit-vector embedder for testing.

    Produces consistent vectors by hashing each input string.
    Avoids any model download; tests run instantly.
    """

    def __call__(self, input: Documents) -> Embeddings:  # noqa: A002
        embeddings: Embeddings = []
        for text in input:
            seed = int(hashlib.md5(str(text).encode()).hexdigest(), 16) % (2 ** 32)
            rng = random.Random(seed)
            vec = [rng.gauss(0, 1) for _ in range(32)]
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            embeddings.append([x / norm for x in vec])
        return embeddings


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def vm(tmp_path: Path):
    """Provide a VectorMemory instance with mocked embeddings and tmp storage.

    On injecte le faux embedder dans le singleton (et non via un patch autour du
    seul constructeur, qui est paresseux : la connexion réelle — et donc le
    chargement de torch — n'a lieu qu'au premier embed/query, hors du patch).
    Résultat : tests déterministes, rapides, et sans dépendance native torch
    (indispensable là où ses DLL ne se chargent pas, ex. Windows sans VC++).
    """
    saved = _EmbeddingSingleton._instance
    _EmbeddingSingleton._instance = _FakeEmbeddingFn()
    try:
        yield VectorMemory(persist_dir=str(tmp_path / "chroma"))
    finally:
        _EmbeddingSingleton._instance = saved


# ---------------------------------------------------------------------------
# embed_chunk
# ---------------------------------------------------------------------------

class TestEmbedChunk:
    def test_returns_string_id(self, vm: VectorMemory) -> None:
        """embed_chunk returns the chunk's deterministic id "{save}:{turn}:{type}:{idx}" (TICKET-100)."""
        doc_id = vm.embed_chunk("save1", 1, "The knight enters the dungeon.")
        assert doc_id == "save1:1:narrative:0"
        assert vm.embed_chunk("save1", 1, "A second chunk.") == "save1:1:narrative:1"

    def test_replayed_turn_overwrites_its_chunk(self, vm: VectorMemory) -> None:
        """TICKET-100: re-embedding chunk 0 of a turn (turn replayed after a rewind
        whose vector rollback did not run) replaces it instead of duplicating it."""
        vm.embed_chunk("save1", 2, "Old version of turn two.", chunk_index=0)
        vm.embed_chunk("save1", 2, "New version of turn two.", chunk_index=0)
        res = vm._collection.get(where={"turn_id": {"$eq": 2}})
        assert res["ids"] == ["save1:2:narrative:0"]
        assert res["documents"] == ["New version of turn two."]
        hits = vm.query("save1", "version of turn two", k=5)
        assert [h["text"] for h in hits] == ["New version of turn two."]

    def test_returns_unique_ids(self, vm: VectorMemory) -> None:
        """Distinct chunks get distinct ids."""
        id1 = vm.embed_chunk("save1", 1, "chunk one")
        id2 = vm.embed_chunk("save1", 2, "chunk two")
        assert id1 != id2

    def test_empty_text_raises_value_error(self, vm: VectorMemory) -> None:
        """Embedding an empty string raises ValueError."""
        with pytest.raises(ValueError, match="empty"):
            vm.embed_chunk("save1", 1, "")

    def test_whitespace_only_raises_value_error(self, vm: VectorMemory) -> None:
        """Embedding whitespace-only text raises ValueError."""
        with pytest.raises(ValueError):
            vm.embed_chunk("save1", 1, "   \n  ")

    def test_chunk_retrievable_after_embed(self, vm: VectorMemory) -> None:
        """A just-embedded chunk is returned by a semantic query."""
        vm.embed_chunk("save1", 1, "The dragon breathes fire.")
        results = vm.query("save1", "dragon fire", k=1)
        assert len(results) == 1
        assert "dragon" in results[0]["text"]

    def test_metadata_stored_correctly(self, vm: VectorMemory) -> None:
        """The turn_id and chunk_type passed at embed time are returned on query."""
        vm.embed_chunk("save1", 5, "Important event.", chunk_type="dialogue")
        results = vm.query("save1", "important event", k=1)
        assert results[0]["turn_id"] == 5
        assert results[0]["chunk_type"] == "dialogue"

    def test_default_chunk_type_is_narrative(self, vm: VectorMemory) -> None:
        """When chunk_type is omitted it defaults to 'narrative'."""
        vm.embed_chunk("save1", 1, "Some narrative text.")
        results = vm.query("save1", "narrative", k=1)
        assert results[0]["chunk_type"] == "narrative"


# ---------------------------------------------------------------------------
# query
# ---------------------------------------------------------------------------

class TestQuery:
    def test_returns_empty_for_unknown_save(self, vm: VectorMemory) -> None:
        """Querying a save with no chunks returns an empty list."""
        vm.embed_chunk("save1", 1, "text for save1")
        results = vm.query("save999", "text", k=5)
        assert results == []

    def test_does_not_return_other_saves_chunks(self, vm: VectorMemory) -> None:
        """A query is scoped to its save and never leaks another save's chunks."""
        vm.embed_chunk("save1", 1, "secret of save one")
        vm.embed_chunk("save2", 1, "secret of save two")
        results = vm.query("save1", "secret", k=5)
        for r in results:
            # All results must belong to save1 — verify via content
            assert "save one" in r["text"]

    def test_returns_at_most_k_results(self, vm: VectorMemory) -> None:
        """A query returns no more than k results."""
        for i in range(10):
            vm.embed_chunk("save1", i, f"chunk number {i}")
        results = vm.query("save1", "chunk", k=3)
        assert len(results) <= 3

    def test_result_contains_required_keys(self, vm: VectorMemory) -> None:
        """Each result carries text, turn_id, chunk_type and distance keys."""
        vm.embed_chunk("save1", 1, "the hero slays the beast")
        results = vm.query("save1", "hero", k=1)
        assert len(results) == 1
        r = results[0]
        assert "text" in r
        assert "turn_id" in r
        assert "chunk_type" in r
        assert "distance" in r

    def test_distance_is_float(self, vm: VectorMemory) -> None:
        """The similarity distance on each result is a float."""
        vm.embed_chunk("save1", 1, "some text")
        results = vm.query("save1", "some text", k=1)
        assert isinstance(results[0]["distance"], float)

    def test_empty_collection_returns_empty(self, vm: VectorMemory) -> None:
        """Querying before anything is embedded returns an empty list."""
        results = vm.query("save1", "anything", k=5)
        assert results == []

    def test_empty_query_text_raises(self, vm: VectorMemory) -> None:
        """An empty query string raises ValueError."""
        with pytest.raises(ValueError):
            vm.query("save1", "")

    def test_k_larger_than_available_does_not_crash(self, vm: VectorMemory) -> None:
        """Requesting more results than exist returns all of them without error."""
        vm.embed_chunk("save1", 1, "only chunk")
        results = vm.query("save1", "only chunk", k=100)
        assert len(results) == 1

    def test_result_carries_score(self, vm: VectorMemory) -> None:
        """Each result carries a numeric combined score."""
        vm.embed_chunk("save1", 1, "the hero slays the beast")
        results = vm.query("save1", "hero", k=1, current_turn_id=1)
        assert isinstance(results[0]["score"], float)

    def test_recency_modulation_does_not_crush_old_relevant_chunk(
        self, vm: VectorMemory
    ) -> None:
        """An old but on-topic chunk keeps almost all its score; recency only
        modulates by ±10% (Hindsight-style multiplicative boost) instead of the
        old behaviour that multiplied a 200-turn-old memory down to 10%.

        We embed the same text at an old and a recent turn so their semantic
        relevance to the query is identical: the only difference is recency.
        The old chunk's score must stay within ~20% of the recent one, never
        collapse to a fraction of it.
        """
        vm.embed_chunk("save1", 1, "the ancient dragon guards the relic")
        vm.embed_chunk("save1", 300, "the ancient dragon guards the relic")

        results = vm.query("save1", "ancient dragon relic", k=2, current_turn_id=300)
        scores = {r["turn_id"]: r["score"] for r in results}
        assert set(scores) == {1, 300}
        # Recency only modulates by ±10% around a near-identical base, so the old
        # chunk keeps the large majority of the recent one's score — never the
        # ~10x collapse of the previous semantic×time_weight scheme.
        assert scores[1] >= scores[300] * 0.7

    def test_focus_term_boosts_on_scene_chunk(self, vm: VectorMemory) -> None:
        """A chunk mentioning a focus term (the current location) is lifted above
        an equally-relevant chunk that does not, without focus changing recency."""
        vm.embed_chunk("save1", 1, "a meeting happened in the great hall of Eldoria")
        vm.embed_chunk("save1", 1, "a meeting happened in some other distant place")

        focused = vm.query(
            "save1", "a meeting happened", k=2, current_turn_id=1, focus_terms=["Eldoria"]
        )
        assert "Eldoria" in focused[0]["text"]

    def test_focus_term_requires_all_tokens(self, vm: VectorMemory) -> None:
        """A multi-word focus term only matches when every token is present."""
        vm.embed_chunk("save1", 1, "the black market thrives at night")
        partial = vm.query(
            "save1", "market", k=1, current_turn_id=1, focus_terms=["Black Keep"]
        )
        full = vm.query(
            "save1", "market", k=1, current_turn_id=1, focus_terms=["black market"]
        )
        # "Black Keep" needs both 'black' and 'keep' (only 'black' present → no
        # boost); "black market" matches fully → boosted above the partial case.
        assert full[0]["score"] > partial[0]["score"]

    def test_query_filters_by_max_turn_id(self, vm: VectorMemory) -> None:
        """query(max_turn_id=N) excludes chunks from turns later than N."""
        # Arrange: create chunks across different turns
        vm.embed_chunk("save1", 5, "Old memory")
        vm.embed_chunk("save1", 10, "Recent memory")
        vm.embed_chunk("save1", 15, "Future-ish memory")

        # Act: query with max_turn_id = 10
        # Results should only include turns 5 and 10
        results = vm.query("save1", "memory", k=10, max_turn_id=10)

        # Assert
        assert len(results) == 2
        turn_ids = {r["turn_id"] for r in results}
        assert 5 in turn_ids
        assert 10 in turn_ids
        assert 15 not in turn_ids


# ---------------------------------------------------------------------------
# Optional cross-encoder reranker wiring
# ---------------------------------------------------------------------------

class _FakeCE:
    """Scores any document containing 'relic' as highly relevant, else not."""

    def predict(self, pairs):
        return [9.0 if "relic" in doc else -9.0 for _q, doc in pairs]


class TestRerankerWiring:
    def test_reranker_dominates_ordering(self, tmp_path: Path) -> None:
        """When a reranker is injected, its relevance judgement drives the final
        order — here the 'relic' chunk surfaces first regardless of recency."""
        from axiom.retrieval.reranker import CrossEncoderReranker

        saved = _EmbeddingSingleton._instance
        _EmbeddingSingleton._instance = _FakeEmbeddingFn()
        try:
            vm = VectorMemory(
                persist_dir=str(tmp_path / "chroma"),
                reranker=CrossEncoderReranker(model=_FakeCE()),
            )
            vm.embed_chunk("s", 1, "a dusty old relic lies in the vault")
            vm.embed_chunk("s", 2, "the weather is mild and sunny today")
            results = vm.query("s", "tell me something", k=2, current_turn_id=2)
            assert "relic" in results[0]["text"]
        finally:
            _EmbeddingSingleton._instance = saved


# ---------------------------------------------------------------------------
# rollback
# ---------------------------------------------------------------------------

class TestRollback:
    def test_deletes_chunks_after_target_turn(self, vm: VectorMemory) -> None:
        """rollback(target) removes every chunk from turns after the target."""
        vm.embed_chunk("save1", 3, "Turn 3 event")
        vm.embed_chunk("save1", 6, "Turn 6 event")
        vm.embed_chunk("save1", 9, "Turn 9 event")

        deleted = vm.rollback("save1", target_turn_id=5)

        assert deleted == 2  # turns 6 and 9
        remaining = vm.query("save1", "event", k=10)
        assert all(r["turn_id"] <= 5 for r in remaining)

    def test_preserves_chunks_at_or_before_target(self, vm: VectorMemory) -> None:
        """rollback keeps chunks from turns at or before the target."""
        vm.embed_chunk("save1", 1, "Turn 1 story")
        vm.embed_chunk("save1", 5, "Turn 5 story")
        vm.embed_chunk("save1", 10, "Turn 10 story")

        vm.rollback("save1", target_turn_id=5)

        remaining = vm.query("save1", "story", k=10)
        turn_ids = {r["turn_id"] for r in remaining}
        assert 1 in turn_ids
        assert 5 in turn_ids
        assert 10 not in turn_ids

    def test_rollback_to_zero_deletes_all(self, vm: VectorMemory) -> None:
        """rollback(0) removes every chunk for the save."""
        for i in range(1, 6):
            vm.embed_chunk("save1", i, f"event at turn {i}")

        deleted = vm.rollback("save1", target_turn_id=0)

        assert deleted == 5
        assert vm.query("save1", "event", k=10) == []

    def test_rollback_does_not_affect_other_saves(self, vm: VectorMemory) -> None:
        """A rollback on one save leaves other saves' chunks untouched."""
        vm.embed_chunk("save1", 10, "save1 future event")
        vm.embed_chunk("save2", 10, "save2 future event")

        vm.rollback("save1", target_turn_id=5)

        save2_results = vm.query("save2", "save2 future event", k=5)
        assert len(save2_results) == 1

    def test_rollback_beyond_all_turns_deletes_nothing(self, vm: VectorMemory) -> None:
        """Rolling back past the latest turn deletes nothing (count 0)."""
        vm.embed_chunk("save1", 3, "event")
        deleted = vm.rollback("save1", target_turn_id=100)
        assert deleted == 0

    def test_rollback_empty_collection_returns_zero(self, vm: VectorMemory) -> None:
        """Rolling back an empty collection returns a deleted count of 0."""
        deleted = vm.rollback("save1", target_turn_id=5)
        assert deleted == 0

    def test_returns_correct_count(self, vm: VectorMemory) -> None:
        """rollback returns the exact number of chunks it deleted."""
        for i in range(1, 8):
            vm.embed_chunk("save1", i, f"chunk {i}")

        deleted = vm.rollback("save1", target_turn_id=4)
        assert deleted == 3  # turns 5, 6, 7


# ---------------------------------------------------------------------------
# The model: offline once on the disk, downloaded without making the game wait
# ---------------------------------------------------------------------------

class _FakeModel(_FakeEmbeddingFn):
    EXTRACTED_FOLDER_NAME = "onnx"
    built = 0

    def __init__(self, folder: Path) -> None:
        self.DOWNLOAD_PATH = folder
        type(self).built += 1


class TestEmbeddingSingletonOffline:
    """The first turn of a session never waits for the network (regression guard: the check
    made by the former library stalled ~90 s on some hosts, at every session)."""

    @pytest.fixture(autouse=True)
    def _fresh(self, tmp_path, monkeypatch):
        for name, value in (("_instance", None), ("_fetching", None), ("_failed", False)):
            monkeypatch.setattr(_EmbeddingSingleton, name, value)
        monkeypatch.setattr(_FakeModel, "built", 0)
        monkeypatch.setattr("chromadb.utils.embedding_functions.ONNXMiniLM_L6_V2", lambda **_: _FakeModel(tmp_path))
        self.model_file = tmp_path / "onnx" / "model.onnx"

    def test_a_model_on_the_disk_is_loaded_at_once(self) -> None:
        self.model_file.parent.mkdir()
        self.model_file.touch()
        assert isinstance(_EmbeddingSingleton.get(), _FakeModel)
        assert _EmbeddingSingleton._fetching is None

    def test_a_missing_model_is_fetched_in_the_background(self, tmp_path, monkeypatch) -> None:
        """Until it is there, passages are found by keywords; then they get their vector."""
        gate = threading.Event()
        monkeypatch.setattr(_FakeModel, "__call__", lambda self, input: gate.wait(5) and [[1.0] + [0.0] * 383 for _ in input])
        store = VectorMemory(persist_dir=str(tmp_path / "chroma"))
        store.update_turn_narrative("s", 1, "The dagger sleeps under the oak.")
        assert store.query("s", "dagger")[0]["distance"] is None
        gate.set()
        _EmbeddingSingleton._fetching.join(5)
        assert store.query("s", "dagger")[0]["distance"] is not None
        assert not store._collection.get(where={"bare": {"$eq": True}})["ids"]

    def test_singleton_caches_instance(self) -> None:
        """The model is built once and reused across calls."""
        self.model_file.parent.mkdir()
        self.model_file.touch()
        assert _EmbeddingSingleton.get() is _EmbeddingSingleton.get()
        assert _FakeModel.built == 1

    def test_the_settings_can_refuse_the_model(self, monkeypatch) -> None:
        from axiom.config import AppConfig
        monkeypatch.setattr("axiom.config.load_config", lambda: AppConfig(memory_semantic_enabled=False))
        assert _EmbeddingSingleton.get() is None and _FakeModel.built == 0


class TestPassages:
    """A turn is remembered by passages: the model reads the beginning of a text only."""

    def test_nothing_is_lost_and_nothing_is_too_long(self) -> None:
        text = "\n\n".join(["Il pleut. " * 90, "Fin.", "Lucien s'est noyé."])
        cut = passages(text)
        assert all(len(p) <= 510 for p in cut) and len(cut) > 1
        assert " ".join(cut).split() == text.split()

    def test_what_only_keywords_find_stays_ahead(self, vm: VectorMemory) -> None:
        """The fact of an old turn, among talk that shares a few of its words."""
        for turn in range(1, 40):
            vm.update_turn_narrative("s", turn, f"Vous regardez la pluie tomber sur la ville. Le jour {turn} passe.")
        vm.update_turn_narrative("s", 40, "Le vent se lève.\n\n" * 60 + "Yselda est allergique aux noix.")
        found = vm.query("s", "Je regarde la ville : Yselda est-elle allergique ?", k=3)
        assert any("allergique" in r["text"] for r in found)

    def test_one_long_scene_does_not_take_all_the_room(self, vm: VectorMemory) -> None:
        vm.update_turn_narrative("s", 1, "\n\n".join(f"The dragon roars {'loudly ' * 60}{i}" for i in range(6)))
        vm.update_turn_narrative("s", 2, "A small dragon sleeps.")
        assert [r["turn_id"] for r in vm.query("s", "dragon", k=3)].count(1) == 2

    def test_a_shorter_rewrite_leaves_nothing_behind(self, vm: VectorMemory) -> None:
        vm.update_turn_narrative("s", 1, "word " * 400)
        vm.update_turn_narrative("s", 1, "short")
        assert vm._collection.get()["documents"] == ["short"]


@pytest.mark.skipif(
    not (_MODEL_HOME / ".cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx/model.onnx").exists(),
    reason="search model not downloaded")
def test_the_real_model_finds_by_meaning(tmp_path, monkeypatch) -> None:
    """The only test with the true model: without it, nobody saw that it did not help."""
    from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2
    monkeypatch.setattr(ONNXMiniLM_L6_V2, "DOWNLOAD_PATH", _MODEL_HOME / ".cache/chroma/onnx_models/all-MiniLM-L6-v2")
    monkeypatch.setattr(_EmbeddingSingleton, "_instance", ONNXMiniLM_L6_V2())
    store = VectorMemory(persist_dir=str(tmp_path / "chroma"))
    for turn, text in enumerate(("The countess is allergic to nuts.", "The bridge collapsed after the flood.",
                                 "Tomas lost his dog in the woods.", "The bell rings at noon."), 1):
        store.update_turn_narrative("s", turn, text)
    assert store.query("s", "Which food would kill the noble lady?", k=1)[0]["turn_id"] == 1
    assert store.query("s", "Where is his pet?", k=1)[0]["turn_id"] == 3


class TestLoreSync:
    """TICKET-072: lore is embedded into the per-save store, retrievable on its
    own, excluded from the narrative query, idempotent and rewind-proof."""

    def test_sync_lore_query_returns_entry_ids(self, vm: VectorMemory) -> None:
        n = vm.sync_lore("save1", [
            {"entry_id": "coup", "text": "The Coup of Highport toppled the throne."},
            {"entry_id": "house", "text": "House Arodan, an old noble family."},
        ])
        assert n == 2
        hits = vm.query("save1", "Highport throne", k=5, chunk_type="lore")
        assert hits, "lore query should return the embedded entries"
        assert {h["entry_id"] for h in hits} == {"coup", "house"}
        assert all(h["chunk_type"] == "lore" for h in hits)

    def test_lore_excluded_from_narrative_query(self, vm: VectorMemory) -> None:
        vm.embed_chunk("save1", 1, "The hero crossed the bridge.")
        vm.sync_lore("save1", [{"entry_id": "coup", "text": "The Coup of Highport."}])
        narrative = vm.query("save1", "hero bridge Highport", k=5, exclude_chunk_type="lore")
        assert narrative and all(h["chunk_type"] != "lore" for h in narrative)
        lore = vm.query("save1", "hero bridge Highport", k=5, chunk_type="lore")
        assert lore and all(h["chunk_type"] == "lore" for h in lore)

    def test_sync_lore_is_idempotent(self, vm: VectorMemory) -> None:
        entries = [
            {"entry_id": "coup", "text": "The Coup of Highport."},
            {"entry_id": "house", "text": "House Arodan."},
        ]
        vm.sync_lore("save1", entries)
        vm.sync_lore("save1", entries)  # re-sync must not duplicate
        hits = vm.query("save1", "Highport Arodan", k=10, chunk_type="lore")
        assert sorted(h["entry_id"] for h in hits) == ["coup", "house"]

    def test_lore_survives_rollback(self, vm: VectorMemory) -> None:
        vm.embed_chunk("save1", 7, "A future narrative chunk.")
        vm.sync_lore("save1", [{"entry_id": "coup", "text": "The Coup of Highport."}])
        vm.rollback("save1", target_turn_id=3)  # lore is at turn 0 → kept
        hits = vm.query("save1", "Highport", k=5, chunk_type="lore")
        assert [h["entry_id"] for h in hits] == ["coup"]


# ---------------------------------------------------------------------------
# BM25 index cache (TICKET-078)
# ---------------------------------------------------------------------------

class TestBM25Cache:
    def test_reuses_index_on_unchanged_corpus(self, vm: VectorMemory) -> None:
        """A stable corpus (e.g. lore) builds its BM25 index once, then reuses it."""
        vm.sync_lore("save1", [
            {"entry_id": "coup", "text": "The Coup of Highport toppled the king."},
            {"entry_id": "house", "text": "House Arodan rules the north."},
        ])
        from axiom.retrieval import lexical
        with patch.object(lexical, "build_bm25", wraps=lexical.build_bm25) as spy:
            vm.query("save1", "Highport king", k=5, chunk_type="lore")
            vm.query("save1", "Arodan north", k=5, chunk_type="lore")
            assert spy.call_count == 1  # built once, reused on the second query

    def test_rebuilds_when_corpus_changes(self, vm: VectorMemory) -> None:
        """Embedding a new chunk changes the id-set → the index is rebuilt."""
        vm.embed_chunk("save1", 1, "The hero crossed the bridge.")
        from axiom.retrieval import lexical
        with patch.object(lexical, "build_bm25", wraps=lexical.build_bm25) as spy:
            vm.query("save1", "hero bridge", k=5, exclude_chunk_type="lore")
            vm.embed_chunk("save1", 2, "The hero met a stranger.")
            vm.query("save1", "hero stranger", k=5, exclude_chunk_type="lore")
            assert spy.call_count == 2  # corpus grew → fresh index each time


def test_a_store_of_the_former_model_opens_without_it(tmp_path, monkeypatch) -> None:
    """Games started before keep their memories, and PyTorch is not loaded for them."""
    from chromadb.utils import embedding_functions as chroma

    rebuilt: list = []

    class Former(_FakeEmbeddingFn):
        def __init__(self, *_a, **_k): pass
        def __call__(self, input): return [[1.0] + [0.0] * 383 for _ in input]  # noqa: A002
        name = staticmethod(lambda: "sentence_transformer")
        get_config = lambda self: {"model_name": "all-MiniLM-L6-v2"}
        build_from_config = staticmethod(lambda config: rebuilt.append(config) or Former())

    folder = str(tmp_path / "chroma")
    monkeypatch.setitem(chroma.known_embedding_functions, "sentence_transformer", Former)
    chromadb.PersistentClient(path=folder).create_collection(_COLLECTION_NAME, embedding_function=Former()).upsert(
        ids=["s:1:narrative:0"], documents=["The dagger sleeps under the oak."],
        metadatas=[{"save_id": "s", "turn_id": 1, "chunk_type": "narrative"}])
    chromadb.api.client.SharedSystemClient.clear_system_cache()
    rebuilt.clear()
    store = VectorMemory(persist_dir=folder)
    assert store.query("s", "dagger")[0]["turn_id"] == 1 and not rebuilt
    store.update_turn_narrative("s", 1, "The dagger is gone.")
    assert store._collection.count() == 1


class TestKeywordsAlone:
    """What a small computer uses, and everyone until the search model is there."""

    @pytest.mark.parametrize("told, asked", [
        ("L'épée est cachée sous le chêne.", "Ou est mon epee ?"),
        ("伯爵夫人は木の実を食べると死ぬ。", "木の実の料理を出す"),
        ("强盗的暗号是红月亮。", "我说出暗号"),
        ("Пароль воров — рыжая луна.", "Я называю пароль"),
        ("도둑들의 암호는 붉은 달이다.", "암호는 무엇인가"),
    ])
    def test_every_language_finds_its_words(self, tmp_path, told, asked) -> None:
        store = VectorMemory(persist_dir=str(tmp_path / "chroma"))
        store.update_turn_narrative("s", 1, "Rien ne bouge. 静かな夜。 静静的夜。 Тихая ночь. 조용한 밤.")
        store.update_turn_narrative("s", 2, told)
        found = store.query("s", asked, k=1)
        assert found and found[0]["turn_id"] == 2

    def test_the_first_memory_is_already_found(self, tmp_path) -> None:
        store = VectorMemory(persist_dir=str(tmp_path / "chroma"))
        store.update_turn_narrative("s", 1, "The dragon sleeps.")
        assert store.query("s", "dragon")
