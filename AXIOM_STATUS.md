# Axiom Status

> **What this is.** A running, human-readable history of the project: what we **do**, what we
> **fix**, what we **implement**, and what we **break**, in plain language. The
> detailed record of finished work is [`maintenance/DONE.md`](maintenance/DONE.md).
>
> **🔴 The rule: update this file on every commit.** Whoever commits (a human, or an AI assistant
> like Claude / Gemini) adds **one entry at the top** of the log below, in the same change. A commit
> that touches code without a matching Axiom Status line is incomplete. Keep entries short and
> honest, including when something regressed or is still broken.
>
> **Stage of the project:** 🟧 **early alpha** (not beta). Expect rough edges and breaking changes.

---

## How to add an entry (for a human or an LLM)

Prepend a new bullet at the very top of the **Log** section, newest first, in this shape:

```
- **YYYY-MM-DD** · `<scope>` · <type>: <one-line, plain-language description>.
```

- `<scope>`: the area touched: `engine`, `ui`, `cli`, `docs`, `site`, `tests`, `ci`, `build`…
- `<type>`: one of: **add** · **fix** · **change** · **remove** · **break** · **chore**.
- Keep it to one line. If it matters to a player or a tester, say so in plain words.
- Once a month, distil the entries since the previous month into a summary on the
  **Dev updates** page (`landing/dev-updates.html`); that page is the public, monthly view of
  this same history.

---

## Log

<!-- Newest first. Add your line directly under this comment on every commit. -->

- **2026-12-26** · `run.sh`, `run.bat` · fix: Python 3.15 is refused with an explanation (onnxruntime does not exist for it yet); on Linux and macOS another installed Python is used instead; a virtual environment without pip is made again.
- **2026-12-26** · `docs` · change: one language per page: README in English and `README.fr.md` in French; `ARCHITECTURE.md` is now in English like the rest of the developer pages.
- **2026-12-26** · `docs` · change: the installation page says that the beta has not been tried on Windows yet; installers planned for after the release (`TICKET-176`).
- **2026-12-25** · `release`/`site`/`docs` · add: Axiom 1.0 beta (`1.0.0b1`), the Christmas Update: four blog posts, December dev log, new roadmap, an animated GIF, a hat on the logo, a ready PyPI package and announcement texts; open tickets cleaned up.
- **2026-12-25** · `install`/`ui`/`ci` · fix: the long memory works again on a new install (`tokenizers` 1.0 broke it); the window opens on a Linux without sound libraries; the checks on GitHub can pass again.
- **2026-12-25** · `mods, docs` · feat: mod stores anybody can host and add by address (window, browser, terminal); documentation split in two sites, application and engine.
- **2026-12-25** · `docs`/`ui` · remove: six files nobody used any more (two windows, a duplicate guide, an outdated licence draft, `Task.md`, `Changelog.md`).
- **2026-12-25** · `docs` · add: a manual for players and creators, in English and French, with three complete mods to copy; short README, new screenshots.
- **2026-12-25** · `mods`/`ui` · fix: a mistake in a hand-written mod is said when Axiom opens; a long place name no longer cuts the right column; going back to someone goes where they are.
- **2026-12-25** · `ui`/`site` · add: seven separate tutorials that follow the real application; everything on screen is translated in the ten languages.
- **2026-12-25** · `engine`/`docs` · fix: the "world tension" slider of the studio had no effect; list of the features to rework, and measures of what the application weighs.
- **2026-12-25** · `engine`/`mods`/`ui`/`content` · feat: hostile review by four reviewers and its fixes — counts that follow the story better, choice of difficulty for risky actions, "go on / evening / next morning / end" shortcuts, shipped worlds shown in the player's language, mods installed and removed from the application, "Check my world" in the studio.
- **2026-12-24** · `engine`/`mods`/`content` · feat: every part played and improved by its own reviewer — web rebuilt, simpler desktop, three new universes and a richer Myria, records checked against the story, actions that can fail, local AIs that read the whole turn, plain AI errors, saves that survive anything tried, playable survival; long memory on by default online.
- **2026-12-24** · `engine`/`mods` · feat: measured with a real AI and improved — story-so-far memory (200 turns), narrator instructions next to the action, clock/news/events/health that follow the story, `populate` gives playable universes, objects no longer doubled.
- **2026-12-24** · `engine`/`mods` · fix: hostile review of the real-AI work (14 defects) and real games of 30-40 turns — memory reads the player and finds old facts again, Companion hero remembers, data block rarely forgotten, local AIs never go through a proxy.
- **2026-12-24** · `engine`/`mods` · fix: whole game played with five real AIs — forgotten data block asked again, player's language, carried objects, online temperature and reasoning models, Mini-Dico; `axiom.testing.mod_fakes` for the tests of mods.
- **2026-12-24** · `mods` · fix: played with a real AI — the narrator is reminded of the data block (turns were not recorded), JSON Schema output fields of mods are shown as examples.
- **2026-12-24** · `mods`/`engine` · fix: AI mod creator tried with a real AI — longer answers, the AI corrects its own mods (web, desktop, CLI), dice results and web panels of mods work; network proxy honoured; new default Fireworks model.
- **2026-12-24** · `engine`/`mods` · feat: mods without code can bring characters, places, objects and dated events (`data/`), in any universe; the narrator now knows the objects written by a universe or a mod.
- **2026-12-24** · `mods`/`web` · refactor: the web interface lives in its mod — server in `mods/axiom.ui.web/server.py`, pages in `static/`; `main_web.py` is now just the launcher (same command). Web and desktop interfaces now pass `axiom mod test`.
- **2026-12-24** · `docs`/`tests` · docs: hostile review, part 5 — wrong commands and examples fixed, the docs site builds again without warnings, hollow tests made to fail when the code is broken.
- **2026-12-24** · `mods`/`tools`/`web` · fix: hostile review, part 4 — real mod updates, honest enable/disable messages, archives reused, failed imports cleaned, bag contents and calendar on the desktop, web form and map fixes.
- **2026-12-24** · `engine`/`mods`/`ui` · fix: hostile review, part 3 — the story is no longer cut or replaced by the player's message, Stop works with every provider, regeneration knows the world, items can leave a bag, non-Latin item names work.
- **2026-12-24** · `engine`/`ui`/`web` · fix: hostile review, part 2 — a rewind during a turn, a failed message edit, a second tab or an unreadable settings file no longer damage a game; hardcore death works on desktop; a shared universe can no longer read other files of the disk.
- **2026-12-24** · `engine`/`ui`/`web` · fix: hostile review, part 1 — saving, packing or naming a universe no longer loses content or saves.
- **2026-12-24** · `mods`/`ui` · add: AI mod creator in the desktop app; a mod created there or in the web app starts at once, no restart.
- **2026-12-24** · `mods`/`ui`/`engine` · add: the first launch asks which mods to use (everything, a bare chat, or one by one), also `axiom mods preset`; fix: a rule no longer fires for a character that lacks the stat it tests.
- **2026-12-24** · `mods`/`engine` · feat: mods without code — lore, gauges, rules and narrator instructions in text files, added to every game (`axiom mod new --type content`).
- **2026-12-24** · `mods`/`engine`/`ui` · fix: every game has a player character (Myria: 100 health, 100 focus, 50 coin); shared API keys removed; the AI is chosen explicitly in the desktop settings; only the last 10 rewind copies are kept.
- **2026-12-24** · `docs` · change: mod docs checked against the code and the vision; resolved tickets moved to `DONE.md`, unmet promises listed (TICKET-152 to 156).
- **2026-12-24** · `mods`/`engine` · fix: an item put in a nested container no longer duplicates it; living memory follows edited texts; golden test made of played turns only.
- **2026-12-24** · `mods`/`engine` · feat: the exported pip package carries three basic mods and plays a turn on its own (TICKET-126).
- **2026-12-24** · `mods`/`engine`/`ui` · fix: hostile review of the day (fallback mods kept, save not locked by a mod's table, faulty companion mod turned off, rewind copies never overwritten).
- **2026-12-24** · `cli`/`mods` · change: `axiom mod test` plays a short scripted game with the mod, then checks a copy and a rewind (`C3`).
- **2026-12-24** · `ui`/`mods` · change: Qt sidebar and settings tabs come from the mods (`TICKET-124`); fix: "Browse models" no longer crashes; fix: Studio texts that stayed in English (`TICKET-107`, `TICKET-061`).
- **2026-12-24** · `mods`/`engine` · change: `[schema]` in `mod.toml` (`TICKET-113`); a universe can recommend mods with `[mods]` (`TICKET-127`).
- **2026-12-24** · `engine`/`cli`/`docs` · fix: a rewind from the command line now makes a backup first (`TICKET-120`); reloading a mod keeps the patches of the others (`TICKET-147`); API docs no longer list moved modules (`TICKET-146`).
- **2026-12-24** · `engine`/`mods` · change: mods can keep typed events and derive a state from them (`ctx.journal`, `TICKET-132`); fix: rewriting a past turn now reads the mods' values of that time.
- **2026-12-24** · `engine`/`mods`/`ui`/`web` · change: a mod can be enabled without relaunching (`enable_mod_hot`, `TICKET-134`); mods with patches or raw code still wait for the next launch.
- **2026-12-24** · `engine`/`mods`/`ui`/`web` · change: mods are told when a game is edited outside a turn (`axiom.session:on_narrative_edited`, `on_state_edited`, `TICKET-133`); fix: switching a variant now updates the semantic memory.
- **2026-12-24** · `engine`/`mods` · change: `axiom/kernel/` no longer knows LLMs or role-playing (`TurnStepContext`/`TurnResult` in `axiom/turn_contract.py`); the AI mod creator is the mod `axiom.mod_creator` (`TICKET-111`).
- **2026-12-24** · `engine`/`mods` · change: mods create their own tables (`create` in `[storage]`, `TICKET-136`); fix: items of an old save no longer come back after the player dropped them all.
- **2026-12-24** · `engine`/`mods`/`ui` · change: Companion mode is now a mod (`axiom.companion`); any mod can play a character through the hook `axiom.kernel:collect_intents` (`TICKET-145`).
- **2026-12-24** · `engine`/`mods`/`tests` · fix: regenerating a turn no longer shows the AI what that turn already gave (items, memories); text after a `{...}` is no longer cut; an empty AI answer no longer replaces the text; tests pass in any order (`TICKET-129/138/148/149`).
- **2026-12-24** · `engine`/`mods`/`tests`/`docs` · change: any mod can now declare itself as a fallback in `mod.toml` (`fallback_for`); the kernel no longer names `axiom.minimal_chat` (`TICKET-128`). Also fixed after a hostile review: only one turn mod writes a regenerated variant, wrong results never reach the save, clearer errors.
- **2026-12-24** · `engine`/`mods`/`tests`/`docs` · change: the game turn left the kernel — arbitrator, narration prompt and variant regeneration now live in `mods/axiom.turn/`; any turn mod can provide its own regeneration (hook `axiom.kernel:regenerate_step`). Mods patching `axiom.prompts:build_narrative_prompt` must target `mods.axiom.turn.narrative_prompt:build_narrative_prompt`.
- **2026-12-22** · `engine`/`mods`/`ui`/`web`/`tests`/`docs` · fix: code-first audit & fixes (Lots 17–20, `TICKET-131/135/137/138/139–144`) — fixed `llm_creator.generate_mod` (`resp.tool_call`), Qt Hardcore death (`_vector_worker`) & Claude settings test/browse, eliminated ChromaDB FD leak (`VectorMemory.close()`, bounded LRU `RagService`, `conftest.py` cleanup — 0 `Errno 24`), hardened WAL snapshots (`conn.backup`), living memory soft-delete/rewind/pending flush, inventory cycle guards/container remove/fork defs, `Session.fork`+`load`, `regenerate.py` (`TurnWriteBatch`/epoch/`in_chat`), `compile.py` hook `SAVEPOINT`s, kernel/patcher/resolver/loader/store/mods (`PUBLIC_SLOTS`, SemVer pre-release, `custom_rules`, `illustrations` atomic rename), Web confinement/locks/409 & Qt/golden harness fixes; verified 1,470/1,470 passing across all 3 CI batches (`test_audit_fixes_lot17_to_lot20.py` 19/19).

- **2026-12-18** · `engine`/`mods`/`ui`/`web`/`tests`/`docs` · fix: code-first audit & fixes (Lots 12–15) — fixed 8 direct HEAD crashes (`registry.purge_mod`, `savestore`, `Session.load`, `living_memory`, `axiom mod dev`, `loader` patch order), hardened OpenAI/Claude/Gemini providers, Golden Step oracle, snapshot invalidation, `axiom.dev` kernel decoupling, RAG `focus_terms`, streaming regeneration, `inventory`/`time`/`Chronicler` isolation & atomicity, confined 15+ Web API routes (HTTP 403) + fixed `/api/universes/import` & Web/Qt stability, hardened kernel/importer/safe-mode/store/packaging, and verified 1,445/1,445 tests passing across all 3 CI batches (`test_audit_fixes_lot12_to_lot15.py` 14/14).

- **2026-12-05** · `engine`/`mods`/`ui`/`web`/`tests`/`docs` · fix: ruthless 4-stream code-first audit & fixes (Lots 8–11) — fixed all 7 critical bugs (nested SQLite commit/Chronicler, `core.stat_dynamics` modifier double-counting & FK guard, Web path confinement HTTP 403, `.axiomsave` path-traversal & temp cleanup, Studio `Stat_Type_Links`/`Lore_Book.keywords` preservation, canonical mod `instruction` field), hardened kernel/patcher/resolver/store/persistence/rules, unified official mod singletons & Gemini/ComfyUI/inventory/time/living-memory/Qt/Web guards, replaced broken/tautological tests with real HTTP/symlink/LLM tests (`test_audit_fixes_lot8_to_lot10.py` 12/12), hardened CI/`conftest.py`/`export_engine.py`, and aligned all docs.
- **2026-12-05** · `engine`/`mods`/`ui`/`web`/`tests` · fix: deep code-first audit of the `mods` branch (Lots 4–7) — fixed kernel loader/safe-mode/patcher/tester/store edge cases, cross-save epoch guards, atomic mod migrations (`SAVEPOINT`), Zip Slip protection, `EventSourcer.state_at` + snapshot fidelity, `core.stat_dynamics`/`axiom.inventory`/`axiom.world`/`axiom.providers`/`axiom.help_system` bugs, Web production 403/500 endpoints (`/api/mods/apply`, `/api/creator/convert`, `/api/store/install`), Qt dynamic Creator tabs & aux worker errors, strengthened Golden Step & regression tests, and aligned all docs with actual code.
- **2026-10-03** · `engine` · fix: mods branch review + first correction pass (hermetic tests and CI, kernel loader/patches/creator fixes, fork keeps living memory, LLM errors surface again, correction loop restored); unvalidated licence clause removed; real status in `maintenance/Mods/ETAT_REEL.md`. Site: September dev log + blog post "Axiom is getting mods".
- **2026-09-22** · `site` · change: Dev updates for July (quiet month) and a note on August's regressions; removed the expired tester banner; new blog post "Quiet, but stable".

- **2026-09-22** · `engine` · fix: rewinding a game now puts the inventory back as it was at that turn (items gained, lost or moved later are undone; bags keep their contents). Viewing or forking a save at a past turn shows that turn's items too. Turns played before this update can't be restored.

- **2026-09-22** · `web` · fix: the Temporary-stat editor in the web Creator Studio is now fully translated (10 languages). Known bug documented: rewinding a game does not undo inventory changes (TICKET-095).

- **2026-09-22** · `engine`/`web`/`ui` · fix: follow-up tickets. Narrator default back to balanced; web UI escapes LLM text everywhere and the local web server refuses cross-site requests; rewinding a save view now shows the lore and buffs of that turn (inventory still current, needs a schema change); startup no longer blocks Wayland users missing libxcb-cursor.

- **2026-09-22** · `engine`/`ui`/`web` · fix: QA of the post-June commits. Desktop window opens again (wheel guard no longer deadlocks Qt audio), bundled Myria compiles on a fresh install (no more "FOREIGN KEY constraint failed"), CI translations complete, Hub universe export works again, web canonize no longer trusts client paths, first XSS escapes in the web UI. Open follow-ups: TICKET-093→098.

- **2026-08-13** · `ui` · change: Creator Stats table is a summary again (name, type, lasting/temp badge). Edit opens a full panel; crash/extend only show for buildup meters.
- **2026-08-13** · `engine` · change: Adding a stat classifies it from name + optional note via a fixed form (temporary? kind? fast vs slow). User notes are kept; empty notes may get a short description.
- **2026-08-13** · `engine` · add: Temporary is a per-stat profile (heal / buildup / duration). Creator checkbox + Infer, or classify on first play. The engine ticks healing and peak/crash; the narrator only reports events.
- **2026-08-13** · `engine` · add: Temporary stats (`modifiers`) tick with in-game time — overlays on the base, cleared by event. Play sidebar shows the remaining minutes.
- **2026-08-13** · `ui` · fix: Save editor entity stats were bound to lowercase `stat_id` so Apply worked in-game but re-Edit showed the old numbers. Lookup and write now follow the authored key.
- **2026-08-13** · `ui` · add: Narrator **Continue** (skip a player action). Chat Edit/Regenerate restyled so they stay readable on player and narrator bubbles.
- **2026-08-13** · `ui` · fix: Hub Edit failed to load older saves; resolve now takes the save file path and falls back to `saves/*/save_<id>.db`.
- **2026-08-13** · `engine` · fix: Hub listed zero saves after pull — entity-type migrate issued BEGIN inside an open transaction; `load_saves` then swallowed the error. Listing now survives a failed migrate.
- **2026-08-13** · `engine` · fix: Opening a month-old save after a pull migrates it in place (inventory + session lore + one-time `.pre-migrate.bak`). A failed migrate still opens the file — nothing is deleted.
- **2026-08-13** · `docs` · chore: Status, changelog, Task.md, save/universe guides, and web-continuation docs catch up to the structured save editor, typed stats, session lore, and nested inventory.
- **2026-08-13** · `tests` · change: Web tests that leaked a custom playthrough now use Myria names and lore (`ysolde_brask`, the Usurper).
- **2026-08-13** · `ui` · add: Web save editor is tabbed (entities / nested inventory / session lore / Advanced TOML). Creator types are extendable; stats can be linked to types. Play inventory is a tree; “Lore used this turn” shows why a book fired.
- **2026-08-13** · `engine` · add: Session_Lore (save-only, survives world refresh), Entity_Types + Stat_Type_Links, nested Item_Instances (entity / location / container). Canonize `scope=save` no longer writes the world lore book.
- **2026-08-13** · `engine` · fix: Inventory auto-creates unknown items (no catalog required). Canonize preview is a picker with colored diffs; apply defaults to this save so new games stay clean.
- **2026-08-13** · `engine` · fix: Tabletop stats now overlay Entity_Stats (authored values) with play changes, and map LLM aliases like `player`/`x` onto `x`/`y`. Web header uses the full chat width.
- **2026-08-13** · `ui` · add: Web Slices 2–4 — Setup 3-tab lobby, .axiomsave pack/unpack, Hub export + file pickers, Creator Studio depth, hover doc tooltips, first-launch tour, integrity check.
- **2026-08-13** · `ui` · add: Web Slice 1 — tabletop chrome (verbosity, canonize, rewind list, Hub), SSE token streaming with real cancel, per-provider settings keys, named player entity location.
- **2026-06-23** · `site` · add: Blog post "We asked an AI to tear Axiom apart" (Arbitrator + competitive audit write-up); refreshed the Dev-page roadmap (new Arbitrator-reliability and cost-controls items, NPC item narrowed to the actor model since memory shipped).
- **2026-06-21** · `chore` · change: Renamed the author pseudonym `17h59` to `Pinpanicaille` across the tree (NOTICE, README, docs, landing site, Myria credit).
- **2026-06-21** · `ui` · fix: `retranslate_tooltips` no longer crashes on language change when a documented widget's C++ object was already deleted (CI 3.12 flake); guard + prune via `shiboken6.isValid`.
- **2026-06-21** · `site` · add: Blog post "Under the hood: how saves and universes work"; moved the save/universe QC item to Done on the roadmap and logged it in the June dev update.
- **2026-06-21** · `engine` · fix: `fired_turn_id` is preserved when exporting (`extract_save`/`.axiomsave`) and forking a save, so rewind can still un-fire scheduled events; added a guard test against save copy-list vs schema drift.
- **2026-06-20** · `ui` · fix: Player message editor now correctly rolls back VectorMemory semantic database and cleans up illustration assets.
- **2026-06-20** · `ui` · fix: Aligned memory and database user_input turn IDs to prevent complete history deletion during message rollbacks.
- **2026-06-16** · `site` · add: Created `AXIOM_STATUS.md` and the monthly **Dev updates** page; added an early-alpha tester banner, a feature-request form and Discord links to the landing site.
- **2026-06-16** · `docs` · change: Reframed the project status from “beta” to **early alpha** across the website and README.
