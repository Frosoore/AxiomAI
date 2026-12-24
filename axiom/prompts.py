"""
llm_engine/prompt_builder.py

Pure prompt-assembly functions for Axiom AI's LLM agents.

All functions in this module are stateless and side-effect-free.  They
take structured data and return list[LLMMessage] ready for any LLMBackend.

The narration prompt of a turn belongs to the `axiom.turn` mod
(`mods/axiom.turn/narrative_prompt.py`), those of time to `axiom.time`. Here: the
prompts of world authoring (populate, canonize) and Mini-Dico, and the text blocks they share with the mods.
"""

import json
import re

from axiom.backends.base import LLMMessage

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------

HISTORY_TURN_CAP: int = 20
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
- You are read by the PLAYER, who has not found the secrets yet. What the lore calls secret, hidden, unknown to the \
public or known to a few (a true identity, a hidden motive, what someone conceals, the cause of a mystery) is never told \
nor hinted at: give what people of this world commonly know, and to a question about a secret answer that it is not known.
  Exception: what stands under "Learnt in play", which the player already knows.
- Answers must be cold, concise, and encyclopedic — no dramatic flair.\
"""

_POPULATE_COMMON = """\
LANGUAGE: write every name, title and text in the language of the instruction, else of the world lore.
COHERENCE: reuse the names, places and facts of the universe exactly as written; never contradict them, \
never give a second name to something that has one."""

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
7. One entry per person: an alias, a true name or a title of someone already known is not a new character. Only \
who can be met today: not the dead, not a pact, a place or an event.
"""

POPULATE_LORE_SYSTEM_PROMPT = """\
You are a world-building engine.
Your task is to expand the lore of a fictional universe based on existing context.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. DO NOT write any conversational text.
3. category must be one of: 'General', 'Faction', 'Location', 'Character', 'Magic', or a logical custom category.
4. Focus on consistency with the existing global lore and themes.
5. Content: 60 to 120 words of facts a narrator can play with (who, where, what they want, what is hidden), \
not atmosphere.
6. 4 to 6 entries, on different subjects, starting with what the lore names without explaining it.
"""

POPULATE_STATS_SYSTEM_PROMPT = """\
You are a game designer.
Your task is to define a set of core statistical attributes (Stats) for a role-playing game universe.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. value_type must be strictly 'numeric' or 'categorical'.
3. For 'numeric', provide 'min' and 'max' in parameters.
4. For 'categorical', provide a list of 'options' in parameters.
5. Every stat is kept separately for EACH character, the player first: choose what one person has, feels or \
owns, not the state of the world, and never something about one named person.
6. The narrator wounds, tires and pays the player: unless the world has no use for it, include the physical \
condition (0 = dying) and the money, counted in the currency of the world (min 0, no max).
7. 4 to 6 stats in all, existing ones included, each one likely to move during play and without overlap. \
Return an empty list when nothing is missing.
"""

POPULATE_RULES_SYSTEM_PROMPT = """\
You are a logic engine and game balancer.
Your task is to create deterministic game rules that trigger based on entity stats.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. Use existing stat names provided.
3. A clause compares a stat with a value of ITS OWN scale. A stat with options accepts only == or !=, \
with one of its options.
4. A rule is checked after each turn, and acts again as long as its conditions hold: a "stat_change" is \
repeated every turn, so keep it small.
5. "set_status" writes a short label on the character, and "back_to" is the label \
it takes once the conditions no longer hold (the ordinary state).
6. A rule marks a threshold that play may reach later, never the ordinary state of a character at the start. \
Two rules must not trigger each other.
7. 3 to 6 rules, each on a turning point the player will feel. \
Never lower the very stat whose fall fires the rule.
"""

POPULATE_EVENTS_SYSTEM_PROMPT = """\
You are a narrative designer.
Your task is to schedule interesting world events at specific times.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. trigger_minute counts the minutes since the story started (1440 per day), NOT the hour of the clock: \
work it out from the clock of the start.
3. The player is free, may be anywhere and may have changed everything: an event is something the world does \
on its own (weather, arrivals, news, deadlines, moves of a faction). Never write what the player does, sees or \
where they are, nor a scene that needs a given character to be in a given place.
4. Spread them: a first one within a few hours, two or three in the first three days, the others over the \
following two weeks, each raising the stakes. 4 to 6 events.
"""

POPULATE_META_SYSTEM_PROMPT = """\
You are a creative director.
Your task is to refine or generate the foundational metadata for a game universe.

CRITICAL RULES:
1. Respond ONLY with a ~~~json ... ~~~ fenced block.
2. universe_name: keep the current name, unless the instruction asks for another one.
3. global_lore: the facts the whole game rests on (place, time, powers, what is at stake, what is hidden). \
Name the two to four people or groups that matter. Keep every fact already written.
4. The player's character is a free person whose name the player chooses: never name them, never make \
them one of the characters of the lore.
5. first_message: 80 to 150 words, to "you", in a precise place at a precise hour; something happens that \
calls for an answer, and it stops there, without deciding anything for the player.
6. start_time: the hour of that first message, as "HH:MM".
"""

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
        "  \"first_message\": \"<INTRO_TEXT_FOR_PLAYER>\",\n"
        "  \"start_time\": \"<HH:MM>\"\n"
        "}\n"
        "~~~\n\n"
        f"CURRENT METADATA:\n{json.dumps(current_meta, indent=2, ensure_ascii=False)}"
    )
    return [
        {"role": "system", "content": f"{POPULATE_META_SYSTEM_PROMPT}\n{_POPULATE_COMMON}"},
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
        {"role": "system", "content": f"{POPULATE_STATS_SYSTEM_PROMPT}\n{_POPULATE_COMMON}"},
        {"role": "user", "content": user_content},
    ]

def build_populate_rules_prompt(
    global_lore: str,
    stat_names: list[str],
    existing_rules: list[str],
    custom_instruction: str | None = None
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' Rules generator."""
    task_desc = "Create the rules of this world."
    if custom_instruction:
        task_desc = f"GENERATE rules based on this instruction: {custom_instruction}"

    user_content = (
        f"WORLD LORE:\n{global_lore}\n\n"
        "AVAILABLE STATS:\n" + "\n".join(stat_names) + "\n\n"
        + ("EXISTING RULES (do not repeat them):\n" + "\n".join(existing_rules) + "\n\n" if existing_rules else "") +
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
        "          {\"stat\": \"<EXACT_STAT_NAME>\", \"comparator\": \"<=\", \"value\": 20}\n"
        "        ]\n"
        "      },\n"
        "      \"actions\": [\n"
        "        {\"type\": \"set_status\", \"stat\": \"Condition\", \"value\": \"<SHORT_LABEL>\", \"back_to\": \"<ORDINARY_LABEL>\"},\n"
        "        {\"type\": \"stat_change\", \"stat\": \"<EXACT_STAT_NAME>\", \"delta\": -2}\n"
        "      ]\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~"
    )
    return [
        {"role": "system", "content": f"{POPULATE_RULES_SYSTEM_PROMPT}\n{_POPULATE_COMMON}"},
        {"role": "user", "content": user_content},
    ]

def build_populate_events_prompt(
    global_lore: str,
    existing_events: list[str],
    custom_instruction: str | None = None
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' Events generator."""
    task_desc = "Schedule world events."
    if custom_instruction:
        task_desc = f"GENERATE events based on this instruction: {custom_instruction}"

    user_content = (
        f"WORLD LORE:\n{global_lore}\n\n"
        + ("EVENTS ALREADY PLANNED (do not repeat them):\n" + "\n".join(existing_events) + "\n\n" if existing_events else "") +
        f"TASK: {task_desc}\n"
        "~~~json\n"
        "{\n"
        "  \"events\": [\n"
        "    {\n"
        "      \"title\": \"<EVENT_TITLE>\",\n"
        "      \"description\": \"<WHAT_HAPPENS>\",\n"
        "      \"trigger_minute\": <NUMBER>\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~"
    )
    return [
        {"role": "system", "content": f"{POPULATE_EVENTS_SYSTEM_PROMPT}\n{_POPULATE_COMMON}"},
        {"role": "user", "content": user_content},
    ]


def build_populate_prompt(
    lore_chunks: str,
    existing_entities: list[str],
    stat_defs: list[dict] = None,
    custom_instruction: str | None = None,
    places: dict[str, str] | None = None,
) -> list[LLMMessage]:
    """Assemble the prompt for the 'Populate' entity generator.

    Args:
        lore_chunks: The text context to analyze for entities.
        existing_entities: List of already defined entity names to skip.
        stat_defs: List of available Stat_Definitions.
        custom_instruction: Optional user-provided instruction for generation.
        places: Places of the map (id -> name), where a character can be.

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
        task_desc = (
            "GENERATE the characters (NPCs) and factions of this world. The LORE and the LORE BOOK of the context name "
            "people and groups who do not exist in the game yet: create EACH of them first, under that very name, the "
            "leading ones included. Then add others until the player has 4 to 8 people to meet, each with something "
            f"they want and something they hide. Based on this instruction: {custom_instruction}"
        )

    where = ""
    if places:
        stats_info += "\n\n=== PLACES (id: name) ===\n" + "\n".join(f"- {i}: {n}" for i, n in list(places.items())[:60])
        where = "      \"location_id\": \"<ID OF THE PLACE WHERE THIS CHARACTER USUALLY IS, FROM PLACES>\",\n"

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
        f"{where}"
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
        {"role": "system", "content": f"{POPULATE_SYSTEM_PROMPT}\n{_POPULATE_COMMON}"},
        {"role": "user", "content": user_content},
    ]

def build_populate_player_prompt(world: str, stat_lines: list[str], wants_place: bool) -> list[LLMMessage]:
    """The place and the stats the player's character starts with."""
    place = '  "location_id": "<ID FROM PLACES>",\n' if wants_place else ""
    stats = "STATS TO FILL:\n" + "\n".join(stat_lines) + "\n\n" if stat_lines else ""
    return [
        {"role": "system", "content": (
            "You set the starting point of the player's character in a role-playing game.\n"
            "1. Respond ONLY with a ~~~json ... ~~~ fenced block.\n"
            "2. location_id: the most precise place where the opening of the story happens.\n"
            "3. stats: one value for EACH stat to fill, inside its scale. The character is an ordinary person in good "
            "shape: health and calm high, but room to lose and to gain everywhere; what the story builds up (fear, "
            "suspicion, progress, renown) starts low. The opening of the story wins when it says otherwise."
        )},
        {"role": "user", "content": (
            f"{world}\n\n{stats}~~~json\n{{\n{place}"
            '  "stats": {"<EXACT_STAT_NAME>": "<VALUE>"}\n}\n~~~'
        )},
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
        "      \"keywords\": \"<3 to 6 words a player would use to speak of it, separated by commas>\",\n"
        "      \"content\": \"<RICH_DESCRIPTIVE_CONTENT>\"\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "~~~\n\n"
        f"EXISTING WORLD LORE:\n{global_lore}\n{skip_list}"
    )

    return [
        {"role": "system", "content": f"{POPULATE_LORE_SYSTEM_PROMPT}\n{_POPULATE_COMMON}"},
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
    "6. The player walks from place to place by the connections: every place must be reachable from the others.\n"
    "7. The map is where the story is PLAYED: include the place of the opening and the ones the lore and the lore book name, "
    "then 6 to 12 places in all, mostly at the scale one can walk to. At most one or two larger ones above them.\n"
    "8. Use coordinates (x, y) to layout nodes at the SAME level (same parent) in a way that makes sense visually."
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
        {"role": "system", "content": f"{POPULATE_MAP_SYSTEM_PROMPT}\n{_POPULATE_COMMON}"},
        {"role": "user", "content": user_content},
    ]

def substitute_macros(text: str, char_name: str | None = None, user_name: str | None = None) -> str:
    """Replace {{char}} and {{user}} (and angle-bracket variants) in prompts/lore."""
    if not text:
        return text
    if char_name:
        text = re.sub(r"\{\{char\}\}", lambda _m: char_name, text, flags=re.IGNORECASE)
        text = re.sub(r"<char>", lambda _m: char_name, text, flags=re.IGNORECASE)
    if user_name is not None:
        text = re.sub(r"\{\{user\}\}", lambda _m: user_name, text, flags=re.IGNORECASE)
        text = re.sub(r"<user>", lambda _m: user_name, text, flags=re.IGNORECASE)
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

    sections.append(
        f"=== QUESTION ===\n{question}\n\n(First sort what you are about to say: leave out every part the lore calls secret, "
        "hidden, forgotten, unknown to the public, on no map or known to a few, and do not say that you left something out.)"
    )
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
