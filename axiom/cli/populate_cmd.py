"""axiom.cli.populate_cmd — sous-commande `populate` (authoring LLM headless).

Câblage CLI fin : la logique vit dans `axiom.populate` (migration B3). Comme le
GUI, le résultat atterrit dans le `.db` ET dans la source texte d'un
univers-dossier (TICKET-027). Nécessite un backend LLM configuré.
"""

from __future__ import annotations

import argparse
import sys

TARGET_CHOICES = ("all", "meta", "stats", "entities", "rules", "events", "lore", "map")


def add_populate_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("universe", help="Universe (.db / source folder / .axiom).")
    parser.add_argument(
        "--target", "-t",
        action="append",
        choices=TARGET_CHOICES,
        required=True,
        help="What to generate (repeatable: -t entities -t lore; 'all' for everything).",
    )
    parser.add_argument(
        "--text",
        help="Free-form instruction (custom mode) — otherwise inferred from existing lore.",
    )


def run_populate(args: argparse.Namespace) -> int:
    from axiom.backends.base import LLMConnectionError
    from axiom.cli.play import _resolve_playable_db
    from axiom.populate import POPULATE_ORDER, POPULATE_TARGETS, ordered_targets

    db = _resolve_playable_db(args.universe)
    if db is None:
        print(f"Universe not found: {args.universe}", file=sys.stderr)
        return 2

    mode = "custom" if args.text else "auto"
    for target in POPULATE_ORDER if "all" in args.target else ordered_targets(args.target):
        try:
            result = POPULATE_TARGETS[target](
                db, mode, args.text, on_status=lambda msg: print(f"  {msg}"))
        except LLMConnectionError as exc:
            print(f"LLM error ({target}): {exc}", file=sys.stderr)
            return 1
        print(f"{target} : {result}")
    return 0
