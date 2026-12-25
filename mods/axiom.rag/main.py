"""mods/axiom.rag/main.py

Official mod: axiom.rag (Semantic Vector Memory via ChromaDB)
Provides:
1. Local semantic memory store backed by ChromaDB and offline embeddings.
2. Slot contribution to axiom.turn:prompt_sections (injects relevant past memories into LLM prompt).
3. Hook axiom.step:after_step (embeds generated narrative prose into ChromaDB post-commit).
4. External storage registration (rewind after the SQL commit) via ctx.register_storage.
5. Service 'rag' registration for engine and session queries.
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import weakref
from typing import Any

from axiom.kernel.context import ModContext
from axiom.logger import logger
from axiom.options import SLOT as OPTIONS
from axiom.memory import VectorMemory, open_vector_memory


class RagService:
    """Public service exposed by axiom.rag."""

    _MAX_CACHED_INSTANCES = 16

    def __init__(self, base_dir: Path | str | None = None) -> None:
        self._base_dir = Path(base_dir) if base_dir is not None else None
        self._instances: "OrderedDict[str, VectorMemory]" = OrderedDict()
        # Memory of the running session for a save: the turn indexes into it and a
        # rewind/fork rolls back that same instance. Weak: a closed session's
        # memory is not kept alive by the service.
        self._session_memories: "weakref.WeakValueDictionary[str, VectorMemory]" = (
            weakref.WeakValueDictionary()
        )

    @property
    def base_dir(self) -> Path:
        if self._base_dir is not None:
            return self._base_dir
        try:
            from axiom import paths
            return paths.get_vector_dir()
        except Exception:
            return Path.home() / ".local" / "share" / "axiom_ai" / "vectors"

    @base_dir.setter
    def base_dir(self, val: Path | str | None) -> None:
        self._base_dir = Path(val) if val is not None else None

    def set_vector_memory(self, save_id: str, vm: VectorMemory) -> None:
        """Use the session's vector memory for this save (instead of the service's own)."""
        self._session_memories[str(save_id)] = vm

    def get_vector_memory(self, save_id: str, base_dir: Path | str | None = None) -> VectorMemory:
        if base_dir is None:
            vm = self._session_memories.get(str(save_id))
            if vm is not None:
                return vm
        target_base = Path(base_dir) if base_dir is not None else self.base_dir
        cache_key = f"{target_base}:{save_id}"
        if cache_key in self._instances:
            self._instances.move_to_end(cache_key)
            return self._instances[cache_key]
        vm = open_vector_memory(str(target_base / save_id))
        self._instances[cache_key] = vm
        while len(self._instances) > self._MAX_CACHED_INSTANCES:
            _old_key, old_vm = self._instances.popitem(last=False)
            if not any(s_vm is old_vm for s_vm in list(self._session_memories.values())):
                old_vm.close()
        return vm

    def evict(self, save_id: str) -> None:
        """Close and remove any cached VectorMemory handles for ``save_id``."""
        sid = str(save_id)
        sess_vm = self._session_memories.pop(sid, None)
        suffix = f":{sid}"
        for k in [key for key in list(self._instances.keys()) if key.endswith(suffix)]:
            vm = self._instances.pop(k, None)
            if vm is not None:
                vm.close()
        if sess_vm is not None:
            sess_vm.close()

    def close_all(self) -> None:
        """Close and clear all cached VectorMemory instances."""
        for vm in list(self._instances.values()):
            vm.close()
        self._instances.clear()
        for vm in list(self._session_memories.values()):
            vm.close()
        self._session_memories.clear()

    def query(
        self,
        save_id: str,
        query_text: str,
        k: int = 3,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        vm = self.get_vector_memory(save_id)
        return vm.query(save_id, query_text, k=k, **kwargs)

    def embed_chunk(
        self,
        save_id: str,
        chunk_id: Any,
        text: str,
        chunk_type: str = "narrative",
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> str:
        vm = self.get_vector_memory(save_id)
        # Handle chunk_id being turn_id or identifier
        turn_id = int(chunk_id) if isinstance(chunk_id, int) or (isinstance(chunk_id, str) and chunk_id.isdigit()) else 0
        return vm.embed_chunk(
            save_id,
            turn_id,
            text,
            chunk_type=chunk_type,
            metadata_extra=metadata,
            **kwargs,
        )

    def _has_existing_store(self, save_id: str) -> bool:
        if str(save_id) in self._session_memories:
            return True
        if f"{self.base_dir}:{save_id}" in self._instances:
            return True
        return (self.base_dir / str(save_id)).is_dir()

    def rollback(self, save_id: str, target_turn_id: int) -> int:
        if not self._has_existing_store(save_id):
            return 0
        vm = self.get_vector_memory(save_id)
        return vm.rollback(save_id, target_turn_id)

    def fork(self, src_save_id: str, dst_save_id: str, at_turn: int) -> int:
        """Give a forked save the source's memories up to the fork point."""
        if not self._has_existing_store(src_save_id):
            return 0
        src = self.get_vector_memory(src_save_id)
        dst = self.get_vector_memory(dst_save_id)
        return src.copy_to(dst, src_save_id, dst_save_id, at_turn)


_RAG_SERVICE: RagService | None = None


def get_rag_service() -> RagService:
    global _RAG_SERVICE
    try:
        from mods.axiom.rag import storage as _rag_storage
        if _rag_storage._SERVICE_HOLDER[0] is not None:
            _RAG_SERVICE = _rag_storage._SERVICE_HOLDER[0]
            return _RAG_SERVICE
        if _RAG_SERVICE is None:
            _RAG_SERVICE = RagService()
        _rag_storage._SERVICE_HOLDER[0] = _RAG_SERVICE
        return _RAG_SERVICE
    except Exception:
        if _RAG_SERVICE is None:
            _RAG_SERVICE = RagService()
        return _RAG_SERVICE


def build_rag_prompt_section(ctx: Any, mod_ctx: ModContext | None = None) -> dict[str, Any] | None:
    """Slot handler for axiom.turn:prompt_sections (priority 20, position system)."""
    # Avoid double memory injection when living memory mode is active alongside
    # the axiom.living_memory mod (which owns distilled recall in living mode).
    try:
        from axiom.config import load_config, memory_mode_is_living
        if memory_mode_is_living(load_config()):
            if mod_ctx is not None:
                if mod_ctx.get_service("living_memory") is not None:
                    return None
            else:
                from axiom.kernel.registry import get_active_registry
                reg = get_active_registry()
                if reg is not None and reg.has_service("living_memory"):
                    return None
    except Exception:
        pass

    save_id = getattr(ctx, "save_id", "")
    query_text = getattr(ctx, "combined_intents_text", "")
    if not save_id or not query_text:
        return None

    history_list = getattr(ctx, "history", None) or []
    history_turn_count = len(history_list) // 2
    turn_id = getattr(ctx, "turn_id", 0)
    max_turn_id = max(0, turn_id - history_turn_count - 1)

    rag_chunks = list(getattr(ctx, "rag_chunks", []) or [])
    if not rag_chunks and not getattr(ctx, "rag_queried", False):
        try:
            svc = get_rag_service()
            vm = getattr(ctx, "vector_memory", None)
            if vm is not None:
                svc.set_vector_memory(save_id, vm)
                results = vm.query(save_id, query_text, k=3, max_turn_id=max_turn_id, exclude_chunk_type="lore")
            else:
                results = svc.query(save_id, query_text, k=3, max_turn_id=max_turn_id, exclude_chunk_type="lore")
            rag_chunks = [
                r["text"] if isinstance(r, dict) and "text" in r else str(r)
                for r in results
                if not (isinstance(r, dict) and r.get("chunk_type") == "lore")
            ]
            if hasattr(ctx, "rag_chunks") and rag_chunks:
                ctx.rag_chunks.extend(rag_chunks)
        except Exception as exc:
            logger.debug("[axiom.rag] Query failed: %s", exc)
            return None

    # Filter out chunks already present in conversation history
    history_contents = {
        m.get("content", "").strip()
        for m in history_list
        if isinstance(m, dict) and m.get("content")
    }
    filtered_chunks = []
    for c in rag_chunks:
        c_str = str(c).strip()
        if not c_str:
            continue
        if any(c_str in h or (len(h) > 30 and h in c_str) or (len(c_str) > 30 and c_str[:50] in h) for h in history_contents if h):
            continue
        filtered_chunks.append(c_str)

    if not filtered_chunks:
        return None

    formatted_memories = "\n".join(f"- {c}" for c in filtered_chunks)
    if not formatted_memories.strip():
        return None

    return {
        "position": "system",
        "text": f"RELEVANT MEMORIES (RAG):\n{formatted_memories}",
        "priority": 20,
        "depth": 2,
    }


def on_after_step(ctx: Any) -> None:
    """Hook: axiom.step:after_step.
    Vectorizes the generated narrative prose and indexes it into ChromaDB post-commit.
    """
    save_id = getattr(ctx, "save_id", "")
    turn_id = getattr(ctx, "turn_id", 0)
    narrative = getattr(ctx, "narrative_text", "") or ""
    if not save_id or not narrative.strip():
        return

    svc = get_rag_service()
    vm = getattr(ctx, "vector_memory", None)
    if vm is not None:
        svc.set_vector_memory(save_id, vm)

    def _embed() -> None:
        try:
            target_vm = getattr(ctx, "vector_memory", None) or svc.get_vector_memory(save_id)
            # Replaces what a replayed turn had left, never adds to it (TICKET-100).
            target_vm.update_turn_narrative(save_id, turn_id, narrative)
        except Exception as exc:
            logger.warning("[axiom.rag] Narrative embedding failed: %s", exc)

    if hasattr(ctx, "write_batch") and hasattr(ctx.write_batch, "post_commit_callbacks"):
        ctx.write_batch.post_commit_callbacks.append(_embed)
    else:
        _embed()


def on_narrative_edited(edit: Any) -> None:
    """Hook: axiom.session:on_narrative_edited. The memory keeps the text the player sees."""
    svc = get_rag_service()
    if not svc._has_existing_store(edit.save_id):
        return
    try:
        svc.get_vector_memory(edit.save_id).update_turn_narrative(edit.save_id, edit.turn_id, edit.text)
    except Exception as exc:
        logger.warning("[axiom.rag] Memory not updated after an edit: %s", exc)


def init(ctx: ModContext) -> None:
    """Entry point for axiom.rag mod."""
    svc = get_rag_service()
    ctx.register_service("rag", svc)
    ctx.contribute_slot(OPTIONS, {
        "name": "semantic", "title": "Search memories by meaning", "saves": ["memory"], "normal": True, "light": False,
        "loses": "Past turns are found by their words only; about 150 MB of memory less. Changes at the next start.",
    })

    # Register prompt section contribution
    ctx.contribute_slot("axiom.turn:prompt_sections", lambda turn_ctx: build_rag_prompt_section(turn_ctx, ctx))

    # Register turn hook
    ctx.register_hook("axiom.step:after_step", on_after_step)
    ctx.register_hook("axiom.session:on_narrative_edited", on_narrative_edited)

    # External store: rolled back by the engine after the SQL rewind is
    # committed; unregistered when the mod is disabled.
    ctx.register_storage(
        "vector_store",
        rewind_callback=lambda conn, sid, t: svc.rollback(sid, t),
        fork_callback=lambda conn, src, dst, t: svc.fork(src, dst, t),
    )

    def _cleanup() -> None:
        global _RAG_SERVICE
        svc.close_all()
        if _RAG_SERVICE is svc:
            _RAG_SERVICE = None
        try:
            from mods.axiom.rag import storage as _rag_storage
            if _rag_storage._SERVICE_HOLDER and _rag_storage._SERVICE_HOLDER[0] is svc:
                _rag_storage._SERVICE_HOLDER[0] = None
        except Exception:
            pass

    ctx.on_cleanup(_cleanup)
