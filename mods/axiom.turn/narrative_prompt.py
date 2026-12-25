"""mods/axiom.turn/narrative_prompt.py

Assembly of the narration prompt of a turn (narrator rules, lore, state, history,
intents). Stateless functions; blocks shared with the other agents (lore book,
entity stats, macros) stay in `axiom.prompts`.
"""

import json
import re

from axiom.textfmt import guess_language
from axiom.backends.base import LLMMessage
from axiom.kernel.patcher import patchable
from axiom.prompts import (
    DEFAULT_VERBOSITY_LEVEL,
    HISTORY_TURN_CAP,
    _format_lore_book_block,
    _strip_media_tags,
    substitute_macros,
)
from axiom.shortcuts import SHORTCUTS
from axiom.world_map import told_duration
from mods.axiom.turn.prose import last_sentence, marked, without_repeats, worn_phrases

NARRATIVE_TOOL_CALL_SCHEMA: str = """\
At the end of your response, append exactly one fenced JSON block using ~~~json.
Allowed game_state_tag values: 'exploration', 'combat', 'dialogue', 'tension'.

CRITICAL RULES:
1. FACTIONS: Adjust dialogue based on entity 'Reputation' or 'Alliance'.
2. CONTINUITY: Advance the scene based on the actors' intents. Do not repeat their exact words.

~~~json
{
  "state_changes": [{"entity_id": "...", "stat_key": "...", "delta": 0, "value": "..."}],
  "narrative_events": ["event_id"],
  "scene_pace": "deliberate",
  "game_state_tag": "exploration"
}
~~~
\
"""


# Past answers shown to the narrator with their data block: all of them. As soon as one has
# none, models start forgetting it (seen on a game of 40 turns).
SHOWN_DATA_BLOCKS = HISTORY_TURN_CAP
#: Of these, the last ones as they were given; the older ones without their notes nor their empty fields.
WHOLE_BLOCKS = 4


@patchable("mods.axiom.turn.narrative_prompt:build_narrative_prompt")
def build_narrative_prompt(
    universe_system_prompt: str,
    entity_stats_block: str,
    rag_chunks: list[str],
    history: list[LLMMessage],
    intents: dict[str, str],
    pending_correction: str | None = None,
    global_lore: str | None = None,
    player_persona: str | None = None,
    lore_book: list[dict] | None = None,
    verbosity_level: str = DEFAULT_VERBOSITY_LEVEL,
    current_time_str: str | None = None,
    scheduled_events: list[dict] | None = None,
    spatial_context: dict | None = None,
    mode: str = "Normal",
    hero_entity_id: str | None = None,
    local_character_names: list[str] | None = None,
    basic_prompt: str | None = None,
    negative_prompt: str | None = None,
    tool_call_schema: str | None = None,
    data_blocks: dict[int, dict] | None = None,
    char_name: str | None = None,
    user_name: str | None = None,
    setup_answers: list[dict] | dict[str, str] | None = None,
    stat_definitions: dict[str, dict] | list[dict] | None = None,
    one_character: bool = True,
    fate: str = "",
) -> list[LLMMessage]:
    """Assemble the full message list for a narrative gameplay turn.

    Structure (in order):
      1. system  — universe prompt + optional global_lore + optional lore_book
                   block + optional player_persona + optional setup_answers +
                   optional stat_definitions + entity stats + tool-call
                   instructions + verbosity rules
      2. user/assistant pairs — capped prior history (newest HISTORY_TURN_CAP turns)
      3. system  — pending correction (only if not None)
      4. user    — the actors' intents for this tick (with optional RAG context prepended)

    Args:
        universe_system_prompt: The universe's foundational system prompt.
        entity_stats_block:     Formatted current entity stats string.
        rag_chunks:             Relevant narrative memory chunks for this turn.
        history:                Prior conversation as list[LLMMessage].
        intents:                Dict mapping actor entity_id to their intent text.
        pending_correction:     Hidden correction message for the Correction Loop.
        global_lore:            Optional global lore text from Universe_Meta.
        player_persona:         Optional player background text.
        lore_book:              Optional list of Lore_Book entry dicts; formatted
                                as a category-grouped block under global_lore.
        verbosity_level:        'short', 'balanced', or 'talkative'.
        current_time_str:       Optional formatted time string (e.g. Day 1, 08:00 (Morning)).
        scheduled_events:       Optional list of triggered world events to incorporate.
        spatial_context:        Optional dict with breadcrumb, description, and neighbors.
        mode:                   Game mode ('Normal', 'Hardcore', 'Companion', 'Multiplayer').
        hero_entity_id:         The entity ID of the Hero (if applicable).
        local_character_names:  List of names of all characters present in the scene.
        basic_prompt:           Custom user instructions to append to the system prompt.
        setup_answers:          Optional list or dict of Story Setup questions & answers.
        stat_definitions:       Optional mapping or list of universe Stat_Definitions.
        one_character:          The universe is about ``char_name`` (a character card). False for a
                                world with many entities: its lore is nobody's identity.
        fate:                   How the action ends if its outcome is open (drawn by the engine).

    Returns:
        list[LLMMessage] ready to pass to any LLMBackend.complete().
    """
    messages: list[LLMMessage] = []

    if basic_prompt is None:
        try:
            from axiom.config import load_config
            cfg = load_config()
            basic_prompt = getattr(cfg, "basic_prompt", "")
        except Exception:
            basic_prompt = ""

    basic_prompt = basic_prompt.strip()
    if basic_prompt:
        universe_system_prompt = f"{universe_system_prompt}\n\n{basic_prompt}"

    if negative_prompt is None:
        try:
            from axiom.config import load_config
            cfg = load_config()
            negative_prompt = getattr(cfg, "negative_prompt", "")
        except Exception:
            negative_prompt = ""

    negative_prompt = negative_prompt.strip()
    if negative_prompt:
        universe_system_prompt = f"{universe_system_prompt}\n\nNegative instructions (DO NOT do the following):\n{negative_prompt}"

    # 1. Primary system prompt
    if not char_name:
        if hero_entity_id:
            char_name = hero_entity_id
        elif local_character_names:
            non_players = [n for n in local_character_names if n.lower() not in ("you", "player")]
            if non_players:
                char_name = non_players[0]
        elif entity_stats_block:
            for line in entity_stats_block.splitlines():
                line = line.strip()
                if ":" in line and not line.startswith("["):
                    candidate = line.split(":", 1)[0].strip()
                    if candidate.lower() not in ("you", "player", "status", "inventory"):
                        char_name = candidate
                        break
        if not char_name and lore_book:
            for entry in lore_book:
                cat = (entry.get("category") or "").strip().lower()
                if cat in ("example messages", "character", "characters", "persona"):
                    entry_name = (entry.get("name") or "").strip()
                    if entry_name and entry_name.lower() not in ("you", "player", "schedule"):
                        char_name = entry_name
                        break

    actual_user_name = user_name or "You"
    if char_name:
        universe_system_prompt = substitute_macros(universe_system_prompt, char_name=char_name, user_name=actual_user_name)

    parts = [universe_system_prompt]
    clean_lore = substitute_macros((global_lore or "").strip(), char_name=char_name, user_name=actual_user_name)
    if not one_character:
        char_name = None

    if clean_lore:
        lore_header = f"MAIN CHARACTER IDENTITY & LORE ({char_name}):" if char_name else ("MAIN CHARACTER & WORLD LORE:" if one_character else "WORLD LORE:")
        parts.append(f"{lore_header}\n{clean_lore}")

    # Consolidate core narrative rules
    actor_ids = list(intents.keys()) if intents else ["player"]
    actors_str = ", ".join(actor_ids)
    player_id = next((aid for aid in intents.keys() if aid != hero_entity_id), "player") if intents else "player"

    identity_rule = f"- Identity: You are the world's narrator. You control the NPCs, primarily portraying {char_name}." if char_name else "- Identity: You are the world's narrator and you control the NPCs."
    rules = [
        "NARRATOR RULES:",
        "- Formatting: Format all narrative actions and descriptions inside *asterisks* and all spoken dialogue inside \"double quotes\".",
        identity_rule,
        "- Epistemic Boundary: NPCs only know what they have directly perceived or learned in the scene. Hidden identities, secrets, and background lore remain completely unknown to them unless explicitly revealed in the dialogue or events. A new character gets a name of its own, never one that the lore already gives to somebody.",
    ]

    if mode == "Multiplayer":
        rules.append(f"- Protagonists: The human players are {actors_str}. Narrate their actions in the THIRD person using their names. NEVER use 'You' to address a single player, and NEVER merge two players into one person.")
        rules.append("- Storytelling: Describe the outcome of the players' actions and how the world and NPCs react. NPCs MUST actively perform actions requested by the players to drive the scene forward.")
        rules.append(f"- Agency Limits: NEVER invent NEW actions, decisions, or dialogue for {actors_str}. Stop when it is their turn to act.")
    elif mode == "Companion" and hero_entity_id:
        rules.append(f"- Protagonist: '{player_id}' is the Human Player. Always address them as 'You'.")
        rules.append(f"- Companion: '{hero_entity_id}' is the Player's AI Companion. They are a DISTINCT character. Narrate {hero_entity_id}'s actions and dialogue in the third person. DO NOT merge them with the Player.")
        rules.append(f"- Storytelling & Agency: Assume '{player_id}' has already performed their stated action. Describe {hero_entity_id}'s actions, the outcome, and how the NPCs react. CRITICAL PACING: Step-by-step realism. NPCs must react only to the EXACT current action. NEVER resolve multi-step conditions or future promises in advance. If a condition requires two separate physical actions, perform ONLY the first action and STOP. Wait for the player's next input before proceeding to the outcome. NEVER invent new actions, decisions, or dialogue for '{player_id}'. Stop when it is '{player_id}'s turn to act.")
    else:
        rules.append(f"- Protagonist: '{player_id}' is the Human Player. Always address them as 'You' and center the narrative around their actions.")
        rules.append(f"- Storytelling & Agency: Assume '{player_id}' has ALREADY performed their stated action. Start IMMEDIATELY with the NPC's reaction and the environment's description. CRITICAL PACING: Step-by-step realism. NPCs must react only to the EXACT current action. NEVER resolve multi-step conditions or future promises in advance. If a condition requires two separate physical actions, perform ONLY the first action and STOP. Wait for the player's next input before proceeding to the outcome. NEVER write new dialogue or internal decisions for 'You' ({player_id}). Stop as soon as it is '{player_id}'s turn to reply.")

    if local_character_names and len(local_character_names) >= 2:
        formatted_names = [("You" if n.lower() == "player" else n) for n in local_character_names]
        if len(formatted_names) >= 3:
            names_str = ", ".join(formatted_names[:-1]) + ", and " + formatted_names[-1]
            rules.append(f"- Group Awareness: {names_str} are all present together in the same location. When NPCs react or speak, they must address the entire group of {len(formatted_names)} characters together. DO NOT refer to them as 'you two' or ignore any members of the group.")
        else:
            names_str = " and ".join(formatted_names)
            rules.append(f"- Group Awareness: {names_str} are present together. Address them as a pair, not as a single person.")

    len_map = {
        "short": "CONCISE (2 sentences).",
        "balanced": "MODERATE (1-2 paragraphs).",
        "talkative": "ELABORATE and detailed."
    }
    rules.append(f"- Length: {len_map.get(verbosity_level.lower(), 'MODERATE')}")
    parts.append("\n".join(rules))

    if lore_book:
        lb_block = _format_lore_book_block(lore_book, char_name=char_name, user_name=actual_user_name)
        if lb_block:
            parts.append(lb_block)
    if player_persona and player_persona.strip():
        parts.append(f"CHARACTER BACKGROUND:\n{player_persona.strip()}")

    if setup_answers:
        setup_block = format_story_setup_block(setup_answers)
        if setup_block:
            parts.append(setup_block)

    if stat_definitions:
        stat_defs_block = format_stat_definitions_block(stat_definitions)
        if stat_defs_block:
            parts.append(stat_defs_block)

    time_header = f"TIME: {current_time_str}\n" if current_time_str else ""
    parts.append(f"CURRENT STATE:\n{time_header}{entity_stats_block}")

    if spatial_context:
        sc_lines = [f"LOCATION: {spatial_context.get('breadcrumb', 'Unknown')}"]
        desc = spatial_context.get("description")
        if desc:
            sc_lines.append(f"Description: {desc}")
        
        neighbors = spatial_context.get("neighbors", [])
        if neighbors:
            sc_lines.append(
                "Available connected routes (must move to these nodes; on arrival set the Location stat to the exact ID):"
            )
            for n in neighbors:
                walk = f", about {told_duration(n['minutes'])}" if n.get("minutes") else ""
                sc_lines.append(f"- {n['name']} (ID: {n['location_id']}, {n['distance_km']} km{walk})")
        
        known = spatial_context.get("known_places", [])
        if known:
            sc_lines.append(
                "Other places of the map. When the player reaches one of them, or a spot inside it (its station, a room "
                "of it), set Location to its exact ID; invent an ID only for a place that is in none of them:"
            )
            sc_lines.extend(f"- {n['name']} (ID: {n['location_id']})" for n in known)

        parts.append("\n".join(sc_lines))

    if scheduled_events:
        event_lines = ["WORLD EVENTS TRIGGERED:"]
        for ev in scheduled_events:
            title = ev.get("title", "Event")
            desc = ev.get("description", "")
            event_lines.append(f"- {title}: {desc}")
        event_lines.append("Incorporate these events into your response immediately.")
        parts.append("\n".join(event_lines))

    answer_format = tool_call_schema if tool_call_schema is not None else NARRATIVE_TOOL_CALL_SCHEMA
    parts.append(answer_format)

    system_content = "\n\n".join(parts)
    messages.append({"role": "system", "content": system_content})

    # 2. Capped history (user/assistant pairs only; extra system messages dropped)
    conversation_turns = _extract_conversation_turns(history)
    capped = conversation_turns[-HISTORY_TURN_CAP:]
    capped, recent = _clean_answers(capped)
    for age, turn_pair in zip(range(len(capped), 0, -1), capped):
        if "~~~json" in answer_format and age <= SHOWN_DATA_BLOCKS and turn_pair[-1]["role"] == "assistant":
            told = turn_pair[-1]
            turn_pair = [*turn_pair[:-1], {**told, "content": told["content"] + _past_block((data_blocks or {}).get(age), answer_format, age)}]
        messages.extend(turn_pair)

    # 3. Pending correction (injected as system message before user input)
    if pending_correction is not None:
        messages.append({"role": "system", "content": pending_correction})

    # 4. User message with optional RAG context
    final_user_content = ""
    if rag_chunks:
        rag_section = "\n\n".join(f"[MEMORY]: {chunk}" for chunk in rag_chunks)
        final_user_content += f"{rag_section}\n\n---\n\n"

    intents_str = "\n".join(f"[{actor_id}] INTENT: {intent}" for actor_id, intent in intents.items())
    final_user_content += f"[SIMULTANEOUS ACTIONS FOR THIS TICK]\n{intents_str}"

    messages.append({"role": "user", "content": final_user_content})

    # Phase 11: Final behavior instruction (Recency Bias)
    # This system message is appended AFTER the user message to force compliance.
    group_reminder = ""
    if local_character_names and len(local_character_names) >= 3:
        formatted_names = [("You" if n.lower() == "player" else n) for n in local_character_names]
        names_str = ", ".join(formatted_names[:-1]) + ", and " + formatted_names[-1]
        group_reminder = f" Note that {names_str} are ALL present in the scene together; NPCs must address the entire group of {len(formatted_names)} characters (DO NOT ignore any members or refer to them as 'you two')."

    if mode == "Multiplayer":
        remind_actors = f"Assume the players' actions have ALREADY happened. Respond immediately with the NPCs' actions, dialogue, and the outcome. NPCs MUST actively perform actions requested by the players to drive the scene forward. NEVER invent new dialogue or decisions for {actors_str}. Stop when it is their turn to act."
    elif mode == "Companion" and hero_entity_id:
        remind_actors = f"Assume the player's action has ALREADY happened. Tell what {hero_entity_id} does in the THIRD person, by name: the words of their INTENT are in the first person, never copy that (no 'I' for {hero_entity_id} outside of dialogue). Start your response IMMEDIATELY with {hero_entity_id}'s actions, the NPC's reaction, and the outcome. CRITICAL PACING: Step-by-step realism. NPCs must react only to the EXACT current action. NEVER resolve multi-step conditions or future promises in advance. If a condition requires two separate physical actions, perform ONLY the first action and STOP. Wait for the player's next input before proceeding to the outcome. NEVER write new dialogue or internal decisions for 'You' ({player_id}). Stop as soon as it is {player_id}'s turn to reply."
    else:
        remind_actors = f"Assume the player's action has ALREADY happened. Respond immediately with the NPCs' actions, dialogue, and the outcome. CRITICAL PACING: Step-by-step realism. NPCs must react only to the EXACT current action. NEVER resolve multi-step conditions or future promises in advance. If a condition requires two separate physical actions, perform ONLY the first action and STOP. Wait for the player's next input before proceeding to the outcome. NEVER write new dialogue or internal decisions for 'You' ({player_id}), and stop as soon as it is {player_id}'s turn to reply."

    len_desc = {
        "short": "VERY SHORT (2 sentences)",
        "balanced": "BALANCED (1-2 paragraphs)",
        "talkative": "DETAILED and descriptive"
    }
    cur_len = len_desc.get(verbosity_level.lower(), len_desc[DEFAULT_VERBOSITY_LEVEL])

    # In the player's message: models hardly follow what comes after it, or far above it.
    messages[-1]["content"] += _answer_note(mode, hero_entity_id, cur_len.capitalize(), "~~~json" in answer_format, fate, recent)

    if scheduled_events:
        messages[-1]["content"] += (
            "\n\n(HAPPENING NOW, whatever was said or expected before. The player lives it or learns it in THIS answer, told as a "
            "scene and not as a passing hint: "
            + " / ".join(f"{ev.get('title', 'Event')}: {ev.get('description', '')}" for ev in scheduled_events) + ")"
        )

    language = _player_language(intents, capped, hero_entity_id)
    language_rule = (
        f"LANGUAGE: the player writes in {language}. Write the WHOLE story in {language}, narration and dialogue, "
        "even if everything above is in another language, and never comment on it. "
    ) if language else ""
    if language:  # said twice: models follow the language of the long text above
        address = f' The narration calls the player "{_french_address(capped)}", never by name.' if language == "French" and mode != "Multiplayer" else ""
        messages[-1]["content"] += f"\n\n(Narration and dialogue in {language}.{address})"
    final_instr = f"CRITICAL REMINDER: {language_rule}Response must be {cur_len}. {remind_actors} Format all narrative actions and descriptions inside *asterisks* and all spoken dialogue inside \"double quotes\".{group_reminder}"
    if "~~~json" in answer_format:
        final_instr += (
            " AFTER the story, ALWAYS end your answer with the ~~~json block described in your instructions, about THIS "
            "turn only: "
            + ("every object taken, bought, given, used up or lost in inventory_changes, " if "inventory_changes" in answer_format else "")
            + "every arrival in Location, every payment or wound in state_changes; empty lists for what did not change. Without it the "
            "game records nothing."
        )
    messages.append({"role": "system", "content": final_instr})

    return messages


def format_stat_definitions_block(stat_definitions: dict[str, dict] | list[dict]) -> str:
    """Format universe stat definitions into a concise reference block."""
    if not stat_definitions:
        return ""
    items = list(stat_definitions.values()) if isinstance(stat_definitions, dict) else list(stat_definitions)
    items = list({id(s): s for s in items}.values())  # the mapping holds each stat under its id AND its name
    lines = ["DEFINED STATS & SCALES:"]
    for s in items:
        if not isinstance(s, dict):
            continue
        name = s.get("name") or s.get("stat_id")
        if not name:
            continue
        desc = (s.get("description") or "").strip()
        params = s.get("parameters") or {}
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except Exception:
                params = {}
        s_min = params.get("min")
        s_max = params.get("max")
        scale_str = ""
        if s_min is not None and s_max is not None:
            scale_str = f" [{s_min}..{s_max}]"
        elif s_min is not None:
            scale_str = f" [min {s_min}]"
        elif s_max is not None:
            scale_str = f" [max {s_max}]"
        elif s.get("value_type") == "categorical" and params.get("options"):
            scale_str = f" [one of: {', '.join(map(str, params['options']))}]"

        desc_part = f": {desc}" if desc else ""
        lines.append(f"- {name}{scale_str}{desc_part}")

    if len(lines) <= 1:
        return ""
    lines.append("(When updating stats in your state update, respect these defined stat names, scales, and boundaries. Do not invent non-existent stats.)")
    return "\n".join(lines)


def format_story_setup_block(setup_answers: list[dict] | dict[str, str]) -> str:
    """Format Story Setup questions and answers into a system prompt section."""
    if not setup_answers:
        return ""
    lines = [
        "STORY SETUP & PREMISES:",
        "The following background and choices were established at the start of the adventure:"
    ]
    if isinstance(setup_answers, list):
        for item in setup_answers:
            if not isinstance(item, dict):
                continue
            q = item.get("question") or item.get("id") or "Setup"
            a = item.get("answer") or ""
            if a:
                lines.append(f"- {q}: {a}")
    elif isinstance(setup_answers, dict):
        for q, a in setup_answers.items():
            if a:
                lines.append(f"- {q}: {a}")
    if len(lines) <= 2:
        return ""
    lines.append("Honor and weave these established background elements and motivations into the narrative.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _clean_answers(turns: list[list[LLMMessage]]) -> tuple[list[list[LLMMessage]], list[str]]:
    """The turns with their answers as the narrator should imitate them; the last answers as told."""
    told = [(t, i) for t, turn in enumerate(turns) for i, m in enumerate(turn) if m["role"] == "assistant"]
    texts = [turns[t][i]["content"] for t, i in told]
    turns = [list(turn) for turn in turns]
    for (t, i), text in zip(told, without_repeats(texts)):
        turns[t][i] = {**turns[t][i], "content": marked(text)}
    return turns, texts


def _answer_note(
    mode: str, hero: str | None, length: str, wants_data: bool, fate: str = "", recent: list[str] | None = None
) -> str:
    """What the narrator forgets most, next to the action it answers."""
    who = "the players know" if mode == "Multiplayer" else "the player knows"
    note = (
        f"(Narrator, for this answer: the action above is done and {who} it: do not tell it again nor quote it. "
        "Your first sentence is its direct effect: who reacts to it, or what it brings. Then the story moves by ONE "
        "thing, done or said by someone here or born of a thread already open (an answer, a decision, a danger, a "
        "chance): carry on or settle open threads rather than add mysteries, and no stranger, note or noise out of "
        f"nowhere. Each character speaks only of what they saw or were told themselves. Other gestures and images than in your last answers. {length}; narration in *asterisks*, speech "
        'in "double quotes".'
    )
    worn = worn_phrases(recent or [])
    if worn:
        note += " Worn out, not to be written again (unless it is the name of a thing): " + " / ".join(worn) + "."
    ends = [last_sentence(text) for text in (recent or [])[-2:]]
    if any(ends):
        note += (
            " Last line: something that someone does or says, or that happens, and stop there; no question of the narrator to the "
            "player, no summary of what is pending, nobody waiting for the player, no echo of your last endings: " + " / ".join(f"«{e}»" for e in ends if e) + "."
        )
    if mode != "Multiplayer":
        note += (
            " What the player says is only words: nobody has to believe a claim, a bluff or \"I know everything\", and nobody confesses or "
            "gives way because it is said; what they claim to own or to have done exists only if the story showed it."
            " What the player cannot pay, they do not get, and the story shows it. An everyday thing costs little next to what an ordinary purse holds."
        )
    if fate:
        note += (
            f" If the outcome of the action is open (a fight, a danger, a theft, a skill, a lie, someone unwilling), {fate}; "
            "their strengths and preparation say how much. If it is simple or safe, it just happens. Never speak of this rule."
        )
    if hero and mode == "Companion":
        note += f" The INTENT of {hero} is a raw idea: play it in other words, shorter."
    if wants_data:
        note += " End with the ~~~json block."
    return f"\n\n{note})"


def _french_address(turns: list[list[LLMMessage]]) -> str:
    """"tu" or "vous": as most of the last stories did (dialogue aside), else "tu"."""
    told = " ".join(m["content"].split("~~~")[0] for turn in turns for m in turn if m["role"] == "assistant")
    told = re.sub(r'"[^"]*"|«[^»]*»', "", told)
    formal = len(re.findall(r"\b(?:vous|votre|vos)\b", told, re.I))
    familiar = len(re.findall(r"\b(?:tu|te|toi|ton|ta|tes)\b", told, re.I))
    return "vous" if formal > familiar else "tu"


# Written in English by the buttons of the web interface, not by the player (app.js).
_BUTTON_MESSAGES = (*SHORTCUTS.values(), "I travel to ")


def _player_language(intents: dict[str, str], turns: list[list[LLMMessage]], hero: str | None = None) -> str | None:
    """The language the player writes in: this message, else with the last ones, else the
    interface's. The hero of the Companion mode is an AI: its words do not count."""
    def typed(message: str) -> list[str]:
        if not message.startswith("[SIMULTANEOUS ACTIONS"):
            return [message]
        actions = re.findall(r"^\[([^\]\n]*)\] INTENT: (.*(?:\n(?!\[[^\]\n]*\] INTENT: ).*)*)", message, re.M)
        return [text for name, text in actions if name != hero]

    now = [text for name, text in intents.items() if name != hero]
    before = [text for turn in turns[-5:] if turn and turn[0]["role"] == "user" for text in typed(turn[0]["content"])]
    for texts in (now, now + before):
        found = guess_language(" ".join(t for t in texts if not t.startswith(_BUTTON_MESSAGES)))
        if found:
            return found
    from axiom.config import load_config
    names = {"fr": "French", "es": "Spanish", "de": "German", "it": "Italian", "pt": "Portuguese",
             "ru": "Russian", "ja": "Japanese", "ko": "Korean", "zh": "Chinese"}
    return names.get(getattr(load_config(), "language", "en"))


def _past_block(data: dict | None, answer_format: str = "", age: int = 1) -> str:
    """The data block as the narrator wrote it after a past answer. Models imitate their
    past answers: shown without their block, they stop giving it."""
    if not data:  # turn 0, or a turn played before the blocks were kept
        data = {"state_changes": [], "inventory_changes": [], "elapsed_minutes": 2, "game_state_tag": "exploration"}
        data = {k: v for k, v in data.items() if not answer_format or k in answer_format}
    if age > WHOLE_BLOCKS:  # the notes are in the lore, the rest in the state of the game
        data = {k: v for k, v in data.items() if v not in ([], "", {}) and k != "session_lore" or k in ("state_changes", "inventory_changes")}
    text = json.dumps(data, ensure_ascii=False)
    if len(text) > 1500:  # long notes: they are in the lore already
        text = json.dumps({**data, "session_lore": []}, ensure_ascii=False)
    return f"\n\n~~~json\n{text}\n~~~"


def _extract_conversation_turns(
    history: list[LLMMessage],
) -> list[list[LLMMessage]]:
    """Group a flat message list into (user, assistant) turn pairs.

    System messages in the history are dropped — they are not part of the
    conversation turns injected into the prompt (the primary system message
    is constructed separately by build_narrative_prompt).

    Args:
        history: Flat list of LLMMessages from prior turns.

    Returns:
        List of [user_msg, assistant_msg] pairs.  Unpaired trailing user
        messages are included as single-element sublists.
    """
    turns: list[list[LLMMessage]] = []
    current_pair: list[LLMMessage] = []

    for msg in history:
        if msg["role"] == "system":
            continue  # prior system messages are not replayed
        
        # Phase 10: Multi-player consistency. Prepend name to content for the LLM
        # so it knows exactly who said what in a multi-turn history.
        processed_msg = dict(msg)
        
        # Phase 11: Systematic cleaning. Strip media tags from history.
        clean_content = _strip_media_tags(msg["content"])
        
        if msg.get("name") and not clean_content.startswith(f"[{msg['name']}]:"):
            processed_msg["content"] = f"[{msg['name']}]: {clean_content}"
        else:
            processed_msg["content"] = clean_content

        if msg["role"] == "user":
            if current_pair:
                turns.append(current_pair)
            current_pair = [processed_msg]
        elif msg["role"] == "assistant":
            current_pair.append(processed_msg)
            turns.append(current_pair)
            current_pair = []

    if current_pair:
        turns.append(current_pair)

    return turns
