# When something is wrong

First reflex: **Help** menu, then **Diagnostic…**. It checks everything and says what to fix. Its report can be shared: it
holds neither your keys nor your stories.

## The AI does not answer

Press **Test Connection** in the settings. The message gives the cause; most often:

| Cause | What to do |
| --- | --- |
| Wrong key | Copy it again from the website of the service, without a space |
| No credit left, or limit reached | Top up, wait, or choose another model |
| The local AI is closed | Start Ollama or LM Studio, then try again |
| Unknown model | Choose it in the list instead of typing its name |

Your turn is not lost: once the AI is back, **Try again** plays it.

## The story

- __It forgets what happened.__ Check that **Memory** is turned on in the settings. With a local AI, load the model with
  at least 16,384 tokens of context.
- __It counts wrongly, or ignores your instructions.__ A better model changes almost everything. In the meantime, untick
  what is wrong under the answer.
- __It answers in the wrong language.__ Choose your language in the settings, then start a new game. Some small models
  only speak English well.
- __It decides for you.__ Undo the turn and write more precisely. If it happens often, add an instruction: “never decide
  what my character says or does”.

## It is slow or expensive

Choose the **Light** profile: far less text is sent each turn. With a local AI, take a smaller model. The first turn of a
game is always the slowest.

## Axiom does not start

- __“Python not found”__: install Python, and on Windows tick “Add python.exe to PATH”. Then open a new window.
- __It closes at once on Windows__: open the folder, type `cmd` in the address bar, then `run.bat`: the message stays
  on the screen.
- __On Linux, an error mentions “xcb”__: `sudo apt install libxcb-cursor0`.
- __It stopped starting after you added a mod__: recovery mode loads none of the added mods.
  `bash run.sh --safe-mode` (Windows: `run.bat --safe-mode`), then turn the mod off.
- __The browser page does not open__: `bash run.sh --web 8010` uses another door.

## Do not lose anything

Copy the folder `AxiomAI` of your home folder: your worlds, your games and your mods are there. Before a risky choice in a
game, duplicate it from the list of games.

## Ask for help

On [Discord](https://discord.gg/ttyjqvX3tp), or on [GitHub](https://github.com/Frosoore/AxiomAI/issues). Say what you did, what you
expected and what happened, and attach the report of the diagnostic. Never share your keys.
