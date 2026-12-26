"""mods/axiom.companion/hero_prompt.py

Prompt asking the companion hero for its next action. Stateless.
"""

from __future__ import annotations

from axiom.backends.base import LLMMessage
from axiom.kernel.patcher import patchable

HERO_SYSTEM_PROMPT = """\
You are an autonomous character acting as a companion in this story.
Your ONLY role is to decide YOUR OWN next action based on the current situation.

CRITICAL RULES:
1. You are NOT the narrator. DO NOT describe the environment, the outcome of your actions, or NPC reactions.
2. DO NOT resolve or narrate the player's action. The narrator will handle the outcome.
3. Respond ONLY with your intent (what you try to do or say) in 1-2 sentences, 40 words at most, plain text.
4. Speak in the first person ("I draw my sword", "I tell him to stop").
5. You go WITH the player and have a will of your own: follow them when they leave, help, object, propose or act first. Watching in silence twice in a row is not an action.
"""


@patchable("mods.axiom.companion.hero_prompt:build_hero_decision_prompt")
def build_hero_decision_prompt(
    hero_name: str,
    hero_persona: str,
    hero_stats: str,
    history: list[LLMMessage],
    rag_chunks: list[str] | None = None,
    spatial_context: dict | None = None,
    current_intents: dict[str, str] | None = None,
    player_name: str | None = None,
    player_persona: str | None = None,
) -> list[LLMMessage]:
    """Assemble the prompt for the Hero IA to decide its next action."""
    ctx_parts = [
        f"HERO NAME: {hero_name}",
        f"HERO PERSONA: {hero_persona}",
    ]
    if player_name:
        ctx_parts.append(f"COMPANION TO (PLAYER): {player_name}")
    if player_persona:
        ctx_parts.append(f"PLAYER BACKSTORY: {player_persona}")

    if "id:" in hero_stats or "[" in hero_stats:
        ctx_parts.append(f"RELEVANT ENTITIES & STATS:\n{hero_stats}")
    else:
        ctx_parts.append(f"HERO STATS:\n{hero_stats}")

    
    if spatial_context:
        sc_lines = [f"LOCATION: {spatial_context.get('breadcrumb', 'Unknown')}"]
        desc = spatial_context.get("description")
        if desc:
            sc_lines.append(f"Description: {desc}")
        neighbors = spatial_context.get("neighbors", [])
        if neighbors:
            sc_lines.append("Available connected routes:")
            for n in neighbors:
                sc_lines.append(f"- {n['name']} ({n['distance_km']} km)")
        ctx_parts.append("\n".join(sc_lines))
        
    if rag_chunks:
        rag_section = "\n".join(f"- {chunk}" for chunk in rag_chunks)
        ctx_parts.append(f"RECENT MEMORIES:\n{rag_section}")

    # Format narrative history as text to avoid role confusion
    if history:
        history_text = []
        for msg in history[-4:]:
            role_name = "Narrator" if msg["role"] == "assistant" else "Player"
            history_text.append(f"{role_name}: {msg['content']}")
        ctx_parts.append("RECENT NARRATIVE HISTORY:\n" + "\n".join(history_text))

    if current_intents:
        intents_str = "\n".join(f"[{a_id}] INTENT: {intent}" for a_id, intent in current_intents.items())
        ctx_parts.append(f"CURRENT SIMULTANEOUS ACTIONS BY OTHERS:\n{intents_str}\n\nTake these into account for your own action.")

    ctx_parts.append("DECIDE YOUR NEXT ACTION. Remember: DO NOT act as the narrator. Describe ONLY what you do, in the language the player writes in.")

    user_content = "\n\n".join(ctx_parts)
    
    messages = [{"role": "system", "content": HERO_SYSTEM_PROMPT}]
    messages.append({"role": "user", "content": user_content})
    return messages
