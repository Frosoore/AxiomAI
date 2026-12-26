# Install Axiom and connect an AI

Axiom runs on your own computer: Windows, macOS or Linux. Two things are needed: Axiom itself, and an AI that tells the
story. Allow about twenty minutes, most of it spent waiting.

:::{note}
The 1.0 beta has not been tried on Windows yet. If something blocks you, [tell us](https://github.com/Frosoore/AxiomAI/issues): it will be fixed first.
:::

## Install

### 1. Python

Axiom needs Python 3.11, 3.12, 3.13 or 3.14. It does not work with 3.15 yet: on python.org, choose 3.14 in the list. Several
versions can be installed side by side.

- __Windows__: download it from [python.org](https://www.python.org/downloads/) and, on the first screen of the installer,
  tick “Add python.exe to PATH”.
- __MacOS__: download it from [python.org](https://www.python.org/downloads/), or `brew install python`.
- __Linux__ (Ubuntu, Debian…): `sudo apt install python3 python3-pip python3-venv libxcb-cursor0`

### 2. Axiom

On [the page of the project](https://github.com/Frosoore/AxiomAI), press “Code”, then “Download ZIP”, and unzip the file
where you like. If you use git: `git clone https://github.com/Frosoore/AxiomAI.git`.

### 3. Start

- __Windows__: double-click on `run.bat` in the folder.
- __MacOS and Linux__: open a terminal in the folder and type `bash run.sh`.

The first start installs everything Axiom needs: several minutes, about 1 GB. The next ones are quick.

You would rather play in your browser? `bash run.sh --web` (Windows: `run.bat --web`) opens the same game there, with the
same worlds and the same games. `--cli` plays in the terminal.

## Connect an AI

Axiom does not contain an AI: you choose it. Open the settings and pick one of the two ways.

| | Online | On your computer |
| --- | --- | --- |
| Price | A few cents per game, sometimes free | Free |
| Machine | Any | A recent graphics card, or a lot of memory and patience |
| Your stories | Are sent to the service you chose | Never leave your computer |
| To begin | The easiest | A little longer |

### Online

1. Choose a service: Google Gemini, Anthropic Claude, OpenAI, OpenRouter, Venice or Fireworks. Any other service that
   works like OpenAI is fine too: give its address in the page of the local AI.
2. Create a key on its website. A key is a long password that lets Axiom talk to the service. Do not give it to anybody.
3. Paste it in Axiom, choose a model, press **Test Connection**, then **Save**.

As an example, one of our forty-turn games with a small online model used about 900,000 tokens (the unit in which these
services count text) and cost about 13 cents. A large model can cost ten to fifty times more: set a spending limit on the website of the service.

### On your computer

The simplest is [Ollama](https://ollama.com):

1. Install it, then type `ollama pull llama3.2` in a terminal. This model needs about 4 GB of free memory.
2. Start Axiom: there is nothing to set. Press **Test Connection** to be sure.

LM Studio, llama.cpp and KoboldCpp work too. Give their address in Axiom: often `http://localhost:1234/v1`,
`http://localhost:8080/v1` and `http://localhost:5001/v1`.

:::{warning}
Load the model with a __context__ of at least 16,384 tokens. It is how much text the AI can read at once; with less, it
forgets the beginning of the story. This is set in the program of the AI, not in Axiom.
:::

A small model tells a passable story, but often counts wrongly and forgets instructions. If the result disappoints
you, try an online model before judging Axiom.

## Where your files are

| | Windows | macOS and Linux |
| --- | --- | --- |
| Worlds, games, mods | `AxiomAI` in your user folder | `~/AxiomAI` |
| Settings and keys | `%APPDATA%\AxiomAI` | `~/.config/AxiomAI` |

To back everything up, copy the first folder. The second holds your keys: do not share it.

## Update, remove

- __Update__: download the project again and unzip it in a new folder, or `git pull`. Your worlds and your games are
  elsewhere: they are kept.
- **Remove**: delete the folder of Axiom, then, if you no longer want your games, the two folders above.

Next: [play](play.md).
