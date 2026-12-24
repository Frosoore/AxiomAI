"""
llm_engine/prompt_builder.py

Pure prompt-assembly functions for Axiom AI's LLM agents.

All functions in this module are stateless and side-effect-free.  They
take structured data and return list[LLMMessage] ready for any LLMBackend.

The narration prompt of a turn belongs to the `axiom.turn` mod
(`mods/axiom.turn/narrative_prompt.py`), those of time to `axiom.time`. Here: the
prompts of world authoring (populate, canonize), Mini-Dico and the companion hero,
and the text blocks they share with the mods.
"""

import json
import re

from axiom.backends.base import LLMMessage

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------

HISTORY_TURN_CAP: int = 10
"""Maximum number of prior conversation turns injected into the narrative prompt.
Older turns are silently dropped to keep context windows manageable.
A "turn" is one user message + one assistant message, so at most
2 * HISTORY_TURN_CAP individual messages are included from history."""

DEFAULT_VERBOSITY_LEVEL: str = "balanced"
"""Factory fallback for narrator length ('short' | 'balanced' | 'talkative').

User-facing default lives in ``AppConfig.default_verbosity`` (Settings → LLM).
This constant is only the factory default for that field and for call sites that
do not load config. Prefer ``axiom.config.get_default_verbosity()``.
"""


def _strip_media_tags(text: str) -> str:
    """Remove Markdown and HTML image tags to keep the prompt text-only.
    
    Strips ![]() and <img /> patterns.
    """
    # Remove Markdown images: ![alt](url)
    text = re.sub(r"!\[.*?\]\(.*?\)", "", text)
    # Remove HTML images: <img ... />
    text = re.sub(r"<img.*?>", "", text, flags=re.IGNORECASE)
    return text.strip()

MINI_DICO_SYSTEM_PROMPT: str = """\
You are an encyclopedic lore reference for a fictional universe.
Your role is strictly informational.

RULES you must NEVER break:
- Do NOT roleplay, act as a character, or speak in first person as an NPC.
- Do NOT advance the plot, hint at future events, or make narrative suggestions.
- Do NOT reference the current situation, the player's choices, or recent events.
- ONLY state facts that are explicitly established in the lore excerpts provided.
- If the answer is not in the provided lore, say so plainly.
- Answers must be cold, concise, and encyclopedic — no dramatic flair.\
"""

POPULATE_SYSTEM_PROMPT: str = """\
You are a deterministic extraction and generation engine.
Your task is to identify or generate unique characters (NPCs) or organized groups (factions).

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. DO NOT write any conversational text, summaries, or introductions.
3. If no new entities are found, return {"entities": []}.
4. entity_type must be strictly 'npc' or 'faction'.
5. Focus on identifying and describing each entity accurately.
6. STATS RESTRICTION: You MUST ONLY use stat keys provided in the 'AVAILABLE STATS' list. 
   If a stat is not in that list, IT DOES NOT EXIST. Do not invent it.
   If the list is empty, the 'stats' object MUST be empty {}.
"""

POPULATE_LORE_SYSTEM_PROMPT = """\
You are a world-building engine.
Your task is to expand the lore of a fictional universe based on existing context.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. DO NOT write any conversational text.
3. category must be one of: 'General', 'Faction', 'Location', 'Character', 'Magic', or a logical custom category.
4. Focus on consistency with the existing global lore and themes.
5. Provide rich, evocative content for each entry.
"""

POPULATE_STATS_SYSTEM_PROMPT = """\
You are a game designer.
Your task is to define a set of core statistical attributes (Stats) for a role-playing game universe.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. value_type must be strictly 'numeric' or 'categorical'.
3. For 'numeric', provide 'min' and 'max' in parameters.
4. For 'categorical', provide a list of 'options' in parameters.
"""

POPULATE_RULES_SYSTEM_PROMPT = """\
You are a logic engine and game balancer.
Your task is to create deterministic game rules that trigger based on entity stats.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. Use existing stat names provided.
3. Actions should be logical consequences (e.g., if Health <= 0, then set Status to 'Dead').
"""

POPULATE_EVENTS_SYSTEM_PROMPT = """\
You are a narrative designer.
Your task is to schedule interesting world events at specific times.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. Trigger minutes are absolute (e.g., 480 for 8:00 AM).
"""

POPULATE_META_SYSTEM_PROMPT = """\
You are a creative director.
Your task is to refine or generate the foundational metadata for a game universe.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. Generate a compelling name, foundational lore, and a welcoming first message.
"""

HERO_SYSTEM_PROMPT = """\
You are an autonomous character acting as a companion in this story.
Your ONLY role is to decide YOUR OWN next action based on the current situation.

CRITICAL RULES:
1. You are NOT the narrator. DO NOT describe the environment, the outcome of your actions, or NPC reactions.
2. DO NOT resolve or narrate the player's action. The narrator will handle the outcome.
3. Respond ONLY with your intent (what you try to do or say) in 1-2 sentences.
4. Speak in the first person ("I draw my sword", "I tell him to stop").
"""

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

    ctx_parts.append("DECIDE YOUR NEXT ACTION. Remember: DO NOT act as the narrator. Describe ONLY what you do.")

    user_content = "\n\n".join(ctx_parts)
    
    messages = [{"role": "system", "content": HERO_SYSTEM_PROMPT}]
    messages.append({"role": "user", "content": user_content})
    return messages

def build_populate_meta_prompt(
    current_meta: dict,
    custom_instruction: str | None = None
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' Metadata generator."""
    task_desc = "Refine the universe's foundational metadata (Name, Global Lore, System Prompt, First Message)."
    if custom_instruction:
        task_desc = f"GENERATE/REFINE universe metadata based on this instruction: {custom_instruction}"

    user_content = (
        f"TASK: {task_desc}\n"
        "OUTPUT REQUIREMENT: Respond ONLY with the JSON block.\n\n"
        "~~~json\n"
        "{\n"
        "  \"universe_name\": \"<CATCHY_NAME>\",\n"
        "  \"global_lore\": \"<FOUNDATIONAL_CONTEXT_FOR_AI>\",\n"
        "  \"system_prompt\": \"<AI_NARRATOR_INSTRUCTIONS>\",\n"
        "  \"first_message\": \"<INTRO_TEXT_FOR_PLAYER>\"\n"
        "}\n"
        "~~~\n\n"
        f"CURRENT METADATA:\n{json.dumps(current_meta, indent=2)}"
    )
    return [
        {"role": "system", "content": POPULATE_META_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

def build_populate_stats_prompt(
    global_lore: str,
    existing_stats: list[str],
    custom_instruction: str | None = None
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' Stats generator."""
    task_desc = "Define core RPG stats (e.g. Strength, Health, Reputation) suitable for this world."
    if custom_instruction:
        task_desc = f"GENERATE new stat definitions based on this instruction: {custom_instruction}"

    user_content = (
        f"WORLD LORE:\n{global_lore}\n\n"
        f"EXISTING STATS: {', '.join(existing_stats)}\n\n"
        f"TASK: {task_desc}\n"
        "~~~json\n"
        "{\n"
        "  \"stats\": [\n"
        "    {\n"
        "      \"name\": \"<STAT_NAME>\",\n"
        "      \"description\": \"<PURPOSE>\",\n"
        "      \"value_type\": \"numeric\",\n"
        "      \"parameters\": {\"min\": 0, \"max\": 100}\n"
        "    },\n"
        "    {\n"
        "      \"name\": \"<OTHER_STAT>\",\n"
        "      \"description\": \"<PURPOSE>\",\n"
        "      \"value_type\": \"categorical\",\n"
        "      \"parameters\": {\"options\": [\"Option A\", \"Option B\"]}\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~"
    )
    return [
        {"role": "system", "content": POPULATE_STATS_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

def build_populate_rules_prompt(
    global_lore: str,
    stat_names: list[str],
    existing_rules: list[str],
    custom_instruction: str | None = None
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' Rules generator."""
    task_desc = "Create logic rules (e.g. 'If Health <= 0 then Status = Dead')."
    if custom_instruction:
        task_desc = f"GENERATE rules based on this instruction: {custom_instruction}"

    user_content = (
        f"WORLD LORE:\n{global_lore}\n\n"
        f"AVAILABLE STATS: {', '.join(stat_names)}\n\n"
        f"TASK: {task_desc}\n"
        "~~~json\n"
        "{\n"
        "  \"rules\": [\n"
        "    {\n"
        "      \"rule_id\": \"<UNIQUE_ID>\",\n"
        "      \"priority\": 10,\n"
        "      \"conditions\": {\n"
        "        \"operator\": \"AND\",\n"
        "        \"clauses\": [\n"
        "          {\"stat\": \"Health\", \"comparator\": \"<=\", \"value\": \"0\"}\n"
        "        ]\n"
        "      },\n"
        "      \"actions\": [\n"
        "        {\"type\": \"stat_set\", \"stat\": \"Status\", \"value\": \"Dead\"}\n"
        "      ]\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~"
    )
    return [
        {"role": "system", "content": POPULATE_RULES_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

def build_populate_events_prompt(
    global_lore: str,
    existing_events: list[str],
    custom_instruction: str | None = None
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' Events generator."""
    task_desc = "Schedule world events (e.g. 'The Festival of Lights' at minute 1200)."
    if custom_instruction:
        task_desc = f"GENERATE events based on this instruction: {custom_instruction}"

    user_content = (
        f"WORLD LORE:\n{global_lore}\n\n"
        f"TASK: {task_desc}\n"
        "~~~json\n"
        "{\n"
        "  \"events\": [\n"
        "    {\n"
        "      \"title\": \"<EVENT_TITLE>\",\n"
        "      \"description\": \"<WHAT_HAPPENS>\",\n"
        "      \"trigger_minute\": 600\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~"
    )
    return [
        {"role": "system", "content": POPULATE_EVENTS_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def build_populate_prompt(
    lore_chunks: str,
    existing_entities: list[str],
    stat_defs: list[dict] = None,
    custom_instruction: str | None = None,
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' entity generator.

    Args:
        lore_chunks: The text context to analyze for entities.
        existing_entities: List of already defined entity names to skip.
        stat_defs: List of available Stat_Definitions.
        custom_instruction: Optional user-provided instruction for generation.

    Returns:
        list[LLMMessage] for the LLM.
    """
    skip_list = ""
    if existing_entities:
        skip_list = f"\nALREADY KNOWN ENTITIES (SKIP THESE): {', '.join(existing_entities)}"

    stats_info = "=== AVAILABLE STATS ===\n(No stats defined for this universe. Leave 'stats' empty.)"
    if stat_defs:
        lines = ["=== AVAILABLE STATS ==="]
        for s in stat_defs:
            name = s.get("name")
            vtype = s.get("value_type", "text")
            desc = s.get("description", "No description.")
            params = s.get("parameters", {})
            lines.append(f"- \"{name}\" ({vtype}) : {desc}. Constraints: {params}")
        stats_info = "\n".join(lines)

    task_desc = "Extract NEW unique NPCs or factions from the lore context below."
    if custom_instruction:
        task_desc = f"GENERATE new unique NPCs or factions based on this instruction: {custom_instruction}"

    user_content = (
        f"{stats_info}\n\n"
        f"TASK: {task_desc}\n"
        "OUTPUT REQUIREMENT: Respond ONLY with the JSON block. No preamble.\n\n"
        "CRITICAL STATS RULE:\n"
        "1. The 'stats' object MUST ONLY contain exact keys from the AVAILABLE STATS list above.\n"
        "2. If a stat does not logically apply, DO NOT include it.\n"
        "3. DO NOT invent, guess, or hallucinate stats (e.g., 'Wisdom', 'HP') if they are not listed above.\n"
        "4. Respect the value_type and Constraints.\n"
        "5. If no stats are listed or relevant, leave the 'stats' object entirely empty {}.\n\n"
        "~~~json\n"
        "{\n"
        "  \"entities\": [\n"
        "    {\n"
        "      \"name\": \"<NAME_HERE>\",\n"
        "      \"entity_type\": \"<npc_OR_faction>\",\n"
        "      \"description\": \"<CONCISE_ROLE_DESCRIPTION>\",\n"
        "      \"stats\": {\n"
        "        \"<EXACT_STAT_NAME>\": \"<LOGICAL_VALUE>\"\n"
        "      }\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~\n\n"
        f"CONTEXT / LORE:\n{lore_chunks}\n{skip_list}"
    )

    return [
        {"role": "system", "content": POPULATE_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

def build_populate_lore_prompt(
    global_lore: str,
    existing_entries: list[str],
    custom_instruction: str | None = None,
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' Lore Book generator."""
    skip_list = ""
    if existing_entries:
        skip_list = f"\nALREADY KNOWN LORE ENTRIES (SKIP THESE): {', '.join(existing_entries)}"

    task_desc = "Expand the lore by creating new entries for factions, magic systems, or locations."
    if custom_instruction:
        task_desc = f"GENERATE new lore entries based on this instruction: {custom_instruction}"

    user_content = (
        f"TASK: {task_desc}\n"
        "OUTPUT REQUIREMENT: Respond ONLY with the JSON block. No preamble.\n\n"
        "~~~json\n"
        "{\n"
        "  \"lore_entries\": [\n"
        "    {\n"
        "      \"category\": \"<General|Faction|Location|Character|Magic>\",\n"
        "      \"name\": \"<ENTRY_NAME_HERE>\",\n"
        "      \"content\": \"<RICH_DESCRIPTIVE_CONTENT>\"\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~\n\n"
        f"EXISTING WORLD LORE:\n{global_lore}\n{skip_list}"
    )

    return [
        {"role": "system", "content": POPULATE_LORE_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

CANONIZE_SYSTEM_PROMPT: str = """\
You are a deterministic canon-extraction engine for a role-playing universe.
You read a transcript of recent play and extract the NEW canonical elements the story
introduced (characters, factions, places, facts) so they become part of the universe
definition for future games.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. DO NOT write any conversational text.
3. Extract ONLY elements that are clearly established by the story — no invention.
4. NEVER extract the player character itself.
5. Skip anything already present in the known entities / lore lists.
6. Every lore entry MUST include keywords: a comma-separated list of 4-10 search terms (places, people, slang) like "red light, street, pickup, alley".
7. If nothing new is canon-worthy, return {"entities": [], "lore_entries": []}.
"""


def build_canonize_prompt(
    narrative_text: str,
    existing_entities: list[str],
    existing_lore: list[str],
    global_lore: str = "",
) -> list[LLMMessage]:
    """Prompt de canonisation (TICKET-030) : histoire récente → entités + lore canon."""
    skip_entities = ", ".join(existing_entities) if existing_entities else "(none)"
    skip_lore = ", ".join(existing_lore) if existing_lore else "(none)"

    user_content = (
        "TASK: Extract the NEW canonical elements introduced by this play transcript.\n"
        "OUTPUT REQUIREMENT: Respond ONLY with the JSON block. No preamble.\n\n"
        "~~~json\n"
        "{\n"
        "  \"entities\": [\n"
        "    {\n"
        "      \"name\": \"<NAME_HERE>\",\n"
        "      \"entity_type\": \"<npc_OR_faction>\",\n"
        "      \"description\": \"<CONCISE_CANON_DESCRIPTION>\"\n"
        "    }\n"
        "  ],\n"
        "  \"lore_entries\": [\n"
        "    {\n"
        "      \"category\": \"<General|Faction|Location|Character|Magic>\",\n"
        "      \"name\": \"<ENTRY_NAME_HERE>\",\n"
        "      \"keywords\": \"<comma, separated, search, terms>\",\n"
        "      \"content\": \"<WHAT_THE_STORY_ESTABLISHED>\"\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~\n\n"
        f"KNOWN ENTITIES (SKIP THESE): {skip_entities}\n"
        f"KNOWN LORE ENTRIES (SKIP THESE): {skip_lore}\n\n"
        f"EXISTING WORLD LORE (for consistency):\n{global_lore}\n\n"
        f"RECENT PLAY TRANSCRIPT:\n{narrative_text}"
    )

    return [
        {"role": "system", "content": CANONIZE_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


POPULATE_MAP_SYSTEM_PROMPT = (
    "You are an expert world builder. Your task is to expand the world map hierarchy and connections.\n"
    "Available scales (from largest to smallest): universe, galaxy, world, country, zone, city, district, building, room, poi.\n"
    "CRITICAL RULES:\n"
    "1. Return a JSON object with 'locations' and 'connections' lists.\n"
    "2. For each location: 'location_id' (unique string), 'name', 'scale', 'parent_id' (optional), 'description', 'x', 'y' (0 to 1000).\n"
    "3. If a name is not specified or obvious, use the SCALE name as the default name (e.g., 'City', 'Universe').\n"
    "4. For each connection: 'source_id', 'target_id', 'distance_km'.\n"
    "5. Ensure the structure is logical and matches the world lore.\n"
    "6. Use coordinates (x, y) to layout nodes at the SAME level (same parent) in a way that makes sense visually."
)

def build_populate_map_prompt(
    global_lore: str,
    existing_locations: list[dict],
    custom_instruction: str | None = None,
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' Map generator."""
    ctx_parts = [f"EXISTING WORLD LORE:\n{global_lore}"]
    if existing_locations:
        loc_str = "\n".join([f"- {l.get('name')} ({l.get('scale')}, ID: {l.get('location_id')})" for l in existing_locations[:50]])
        ctx_parts.append(f"EXISTING LOCATIONS:\n{loc_str}")
        
    task_desc = "Expand the world map with new locations and connections."
    if custom_instruction:
        task_desc = f"GENERATE new map elements based on this instruction: {custom_instruction}"
        
    user_content = (
        f"TASK: {task_desc}\n"
        "OUTPUT REQUIREMENT: Respond ONLY with the JSON block. No preamble.\n\n"
        "~~~json\n"
        "{\n"
        "  \"locations\": [\n"
        "    {\n"
        "      \"location_id\": \"id_string\",\n"
        "      \"name\": \"Location Name\",\n"
        "      \"scale\": \"city\",\n"
        "      \"parent_id\": \"parent_id_string\",\n"
        "      \"description\": \"Brief description\",\n"
        "      \"x\": 100, \"y\": 200\n"
        "    }\n"
        "  ],\n"
        "  \"connections\": [\n"
        "    {\"source_id\": \"id1\", \"target_id\": \"id2\", \"distance_km\": 50}\n"
        "  ]\n"
        "}\n"
        "~~~\n\n"
        + "\n\n".join(ctx_parts)
    )

    return [
        {"role": "system", "content": POPULATE_MAP_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

def substitute_macros(text: str, char_name: str | None = None, user_name: str | None = None) -> str:
    """Replace {{char}} and {{user}} (and angle-bracket variants) in prompts/lore."""
    if not text:
        return text
    if char_name:
        text = re.sub(r"\{\{char\}\}", char_name, text, flags=re.IGNORECASE)
        text = re.sub(r"<char>", char_name, text, flags=re.IGNORECASE)
    if user_name is not None:
        text = re.sub(r"\{\{user\}\}", user_name, text, flags=re.IGNORECASE)
        text = re.sub(r"<user>", user_name, text, flags=re.IGNORECASE)
    return text


def _format_lore_book_block(
    lore_book: list[dict],
    char_name: str | None = None,
    user_name: str = "You",
) -> str:
    """Format a Lore_Book entry list into a category-grouped text block.

    Groups entries by category and formats each as::

        ### Category: Faction
        #### Name: The Red Guard
        Content here...

    Args:
        lore_book: List of entry dicts with keys: category, name, content.
        char_name: Optional character name to substitute for {{char}}.
        user_name: Player name to substitute for {{user}} (defaults to 'You').

    Returns:
        A formatted multi-line string, or empty string if list is empty.
    """
    if not lore_book:
        return ""

    # Group by category (preserving insertion order)
    groups: dict[str, list[dict]] = {}
    for entry in lore_book:
        cat = entry.get("category", "").strip() or "General"
        groups.setdefault(cat, []).append(entry)

    lines: list[str] = ["=== LORE BOOK ==="]
    for cat, entries in groups.items():
        lines.append(f"\n### Category: {cat}")
        for entry in entries:
            name = entry.get("name", "").strip() or "(unnamed)"
            content = entry.get("content", "").strip()
            # Do NOT fall back to entry title as char_name
            content = substitute_macros(content, char_name=char_name, user_name=user_name)
            name = substitute_macros(name, char_name=char_name, user_name=user_name)
            lines.append(f"#### {name}")
            if content:
                lines.append(content)
    return "\n".join(lines)



def build_mini_dico_prompt(
    question: str,
    rag_chunks: list[str],
    lore_book: list[dict] | None = None,
    global_lore: str | None = None,
) -> list[LLMMessage]:
    """Assemble the message list for a Mini-Dico lore-lookup query.

    The Mini-Dico is strictly siloed from the narrative context: it receives
    ONLY the system persona, relevant lore chunks from RAG, the structured
    Lore Book (if provided), global world lore, and the user's question.

    Args:
        question:    The player's lore question verbatim.
        rag_chunks:  Relevant lore excerpts from VectorMemory.query().
        lore_book:   Optional Lore_Book entry list; formatted and prepended to
                     the user message to give structured world-building context.
        global_lore: Optional foundational world lore from Universe_Meta.

    Returns:
        list[LLMMessage] ready to pass to any LLMBackend.complete().
    """
    sections: list[str] = []

    if global_lore and global_lore.strip():
        sections.append(f"=== GLOBAL WORLD LORE ===\n{global_lore.strip()}")

    lb_block = _format_lore_book_block(lore_book or [])
    if lb_block:
        sections.append(lb_block)

    if rag_chunks:
        lore_section = "\n\n---\n\n".join(rag_chunks)
        sections.append(f"=== LORE REFERENCE EXCERPTS ===\n{lore_section}")
    else:
        sections.append("[No lore excerpts available for this query.]")

    sections.append(f"=== QUESTION ===\n{question}")
    user_content = "\n\n".join(sections)

    return [
        {"role": "system", "content": MINI_DICO_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def format_entity_stats_block(
    entity_snapshots: list[dict],
    stat_definitions: dict[str, dict] | list[dict] | None = None,
) -> str:
    """Format a list of entity stat snapshots into a human-readable block.

    Each snapshot should have keys: entity_id, name, entity_type, stats (dict),
    and optionally description (str).
    The resulting block is injected directly into the LLM's system prompt so
    it can reference current game state without hallucinating outdated values.

    Args:
        entity_snapshots: List of dicts, each with entity_id, name,
                          entity_type, stats, and optional description.
        stat_definitions: Optional mapping or list of universe Stat_Definitions.

    Returns:
        A formatted multi-line string.  Returns "(no entities)" if the list
        is empty.
    """
    if not entity_snapshots:
        return "(no entities)"

    stat_defs_map: dict[str, dict] = {}
    if stat_definitions:
        if isinstance(stat_definitions, dict):
            for k, v in stat_definitions.items():
                if isinstance(v, dict):
                    stat_defs_map[str(k).lower()] = v
                    name_key = v.get("name")
                    if name_key:
                        stat_defs_map[str(name_key).lower()] = v
        elif isinstance(stat_definitions, list):
            for s in stat_definitions:
                if isinstance(s, dict):
                    for key_candidate in (s.get("stat_id"), s.get("name")):
                        if key_candidate:
                            stat_defs_map[str(key_candidate).lower()] = s

    lines: list[str] = []
    for snap in entity_snapshots:
        entity_id: str = snap.get("entity_id", "unknown")
        name: str = snap.get("name", entity_id)
        entity_type: str = snap.get("entity_type", "unknown")
        desc: str = (snap.get("description") or "").strip()
        stats: dict = snap.get("stats", {})

        lines.append(f"[{entity_type.upper()}] {name} (id: {entity_id})")
        if desc:
            lines.append(f"    Description: {desc}")
        mods = snap.get("modifiers") or []
        mods_by_stat: dict[str, list] = {}
        for mod in mods:
            if not isinstance(mod, dict):
                continue
            mk = str(mod.get("stat_key") or "")
            mods_by_stat.setdefault(mk.lower(), []).append(mod)
        if stats:
            for key, value in stats.items():
                if str(key).startswith("__"):
                    continue
                extra = ""
                note = (snap.get("dyn_notes") or {}).get(key) or (snap.get("dyn_notes") or {}).get(str(key).lower())
                if note:
                    extra = f"  [{note}]"

                val_str = str(value)
                s_def = stat_defs_map.get(str(key).lower())
                if s_def and isinstance(s_def, dict):
                    params = s_def.get("parameters") or {}
                    if isinstance(params, str):
                        try:
                            params = json.loads(params)
                        except Exception:
                            params = {}
                    s_min = params.get("min")
                    s_max = params.get("max")
                    try:
                        val_num = float(value)
                        val_disp = str(int(val_num)) if val_num.is_integer() else f"{val_num:g}"
                        if s_max is not None and (s_min is None or s_min == 0):
                            val_str = f"{val_disp}/{s_max}"
                        elif s_min is not None and s_max is not None:
                            val_str = f"{val_disp} [{s_min}..{s_max}]"
                        elif s_min is not None:
                            val_str = f"{val_disp} [min {s_min}]"
                        elif s_max is not None:
                            val_str = f"{val_disp} [max {s_max}]"
                    except (ValueError, TypeError):
                        pass

                lines.append(f"    {key}: {val_str}{extra}")
                for mod in mods_by_stat.get(str(key).lower(), []):
                    try:
                        delta = float(mod.get("delta", 0))
                    except (TypeError, ValueError):
                        continue
                    sign = "+" if delta >= 0 else ""
                    mins = mod.get("minutes_remaining", mod.get("minutes", "?"))
                    lines.append(f"      temporary {sign}{delta:g} for {mins} min")
        else:
            lines.append("    (no stats)")
        lines.append("")  # blank line between entities

    return "\n".join(lines).rstrip()
