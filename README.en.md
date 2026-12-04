<p align="center">
  <img src="flatpak/fr.plume.Plume.svg" width="128" alt="Plume">
</p>

# Plume

**Voice dictation that types everywhere, and stays on your machine.**
Free and open source software by **[Florian Dérail](https://florianderail.fr)**.
*Plume is French for “feather”.*

🇫🇷 **Français : [README.md](README.md)** ·
📖 **Commands and settings : [docs/COMMANDES.md](docs/COMMANDES.md)** ·
🔧 **Technical details : [docs/TECHNIQUE.en.md](docs/TECHNIQUE.en.md)**

> *“I wanted to dictate my emails like I do on my phone, without my voice going
> to a cloud giant. So Plume transcribes on the machine.”*

Press **Super + F9**, speak, stop: the sentence is typed into the field you are
in, then Plume reads it back to you. A small bubble shows what was understood,
live.

Speech recognition runs **on your computer**. No account, no key, no
subscription — and your voice never leaves the machine.

## What it changes, day to day

- **You dictate instead of typing** — in an email, a document, a terminal or a web
  form, not only inside one dedicated app.
- **You stop, it stops.** One second of silence ends the dictation: no key to
  press, no imposed time limit.
- **You hear what was written**, if you want to, which avoids surprises in a long
  text.
- **Your accents survive.** `é è ç à ù ê â ë` land correctly on AZERTY, whatever
  writing channel is used.
- **You punctuate by speaking**: “virgule”, “point”, “point d'interrogation”,
  “nouvelle ligne”.
- **Mistake? Undo it.** The last dictation is removed in one call
  (`plume undo`), no mouse selection needed.

## Features

**The dictation**

- **Super + F9** shortcut (changeable: `plume shortcut --set "Ctrl+Alt+D"` or from
  the settings window).
- Automatic stop on silence, adjustable threshold, optional duration cap.
- Dictated punctuation and light formatting (capital at the start of a sentence).
- **Personal dictionary**: words the recogniser mishears (“drif” for Drift, a
  name, jargon) are fixed automatically, whole word, case ignored.
- **Types everywhere**: GTK editors, LibreOffice, browsers, terminals, web fields.
- **Reads the sentence aloud** with the language, rate and volume you chose.

**Discretion**

- Nothing runs when idle: Plume only works during a dictation, a few seconds at a
  time. No permanent service.
- A **bubble** at the bottom centre of the main screen shows the listening state,
  without stealing focus.
- Nothing archived: the last sentence is noted for a few minutes, in a file only
  you can read, purely so it can be undone — then erased.

**Settings, with no file to edit**

- A real **settings window** (French UI): dictation, voice, shortcut, component
  status.
- Control buttons: **test the voice**, **test typing** (countdown before writing
  into the target window), **dictate now**.
- More than twenty settings, also available from the command line
  (`plume settings`).

**Three writing channels, so it never gets stuck**

Plume tries the best available channel in order: **GTK accessibility** (clean
insertion at the caret), the **GNOME portal** (no privileged access — the Wayland
and Flatpak route), then a **real virtual keyboard** for terminals and
applications that expose nothing. You have nothing to choose.

## Mistral and Claude, if you want them

Plume works offline. Two online services exist, **off by default**, each enabled
only when you ask:

| Service | What leaves the machine | What it brings |
|---|---|---|
| **Mistral Voxtral** engine | the dictation **audio**, sent to `api.mistral.ai` | much better accuracy than the small local model (~$0.003/minute) |
| **Cleanup** of the text (Mistral or Claude API) | the **text only**, never the audio | punctuation, capitals, “euh” and repetitions removed |
| **Cleanup by an already-connected assistant** (`cli`) | the **text only**, to your existing subscription | same result, **no key, no pay-per-use API** |

The `cli` cleanup uses the tool you already have: **Claude Code** (`claude`),
**Mistral Vibe** (`vibe`) or **Gemini CLI** (`gemini`). Plume feeds the text to its
standard input, reads the answer back, checks that it still resembles the
dictation, and refuses any error or quota message.

```bash
plume settings --set dictation.cleanup=cli
PLUME_CLEANUP_CLI=vibe plume dictate
```

CLIs cannot transcribe audio: for the dictation itself, it is the local engine
(Vosk, whisper.cpp) or the Mistral API.

```bash
plume key --set mistral
plume key --test mistral
plume settings --set dictation.engine=mistral
plume settings --set dictation.cleanup=claude
plume key --forget mistral
```

The key is read from `MISTRAL_API_KEY` / `ANTHROPIC_API_KEY`, then from the GNOME
keyring, and as a last resort from `~/.config/plume/cloud.toml` in 0600 — never in
Plume's configuration, never printed. No network, refused key or empty answer: the
local engine takes over, nothing is lost.

Two limits: **Claude cannot transcribe audio** (the Anthropic API takes no sound),
so it only rewrites text; and the **Flatpak has no network access at all**, so
neither service works there.

## Your data stays with you

- Transcription happens locally (Vosk), **offline**.
- The text goes to the active window and nowhere else.
- No telemetry, no account, no API key, no server.
- The network is used once, to download the speech model (50 MB).

## Install

Requirements (already present on Zorin OS 18 / Ubuntu 24.04): Python 3.11+, GTK 4
+ libadwaita, PyGObject, PipeWire or PulseAudio, speech-dispatcher for speech.

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 speech-dispatcher
```

Get the code and install, entirely inside your home folder:

```bash
git clone https://github.com/FloDerail/plume.git && cd plume
./install.sh --dry-run     # show what would change
./install.sh               # install: `plume` command, menu entry, shortcut
plume state                # what is ready, what is missing
```

Then the speech model, once:

```bash
python3 -m venv ~/.local/share/plume/venv
~/.local/share/plume/venv/bin/pip install vosk
mkdir -p ~/.local/share/plume/models
# unpack vosk-model-small-fr-0.22 (or any Vosk model) here
```

On first use GNOME may ask permission to type (`plume portal --authorize`): accept
once, it is remembered.

**Flatpak** (optional, sandboxed):

```bash
sudo apt install flatpak-builder
flatpak install --user flathub org.gnome.Platform//51 org.gnome.Sdk//51
scripts/build-flatpak.sh
flatpak run fr.plume.Plume gui
```

Three things differ in the sandbox, and the package handles them itself: typing
goes through the **GNOME portal** (allow it once with `flatpak run fr.plume.Plume
portal --authorize`), the **speech model** must live in
`~/.var/app/fr.plume.Plume/data/plume/models/`, and **speech output** uses your
machine's speech-dispatcher through `flatpak-spawn --host`.

## Usage

```bash
plume gui                 # settings and status window
plume dictate             # dictate now
plume state               # microphone, engine, typing, voice, shortcut
plume portal              # typing permission (GNOME portal)
plume settings            # every setting
plume undo                # remove the last dictation
plume dictionary          # personal dictionary (misheard words)
```

Every command, option and configuration key is described in
**[docs/COMMANDES.md](docs/COMMANDES.md)** (in French).

## If something goes wrong

**The bubble shows my sentence but nothing is typed.**
Transcription works; typing is blocked in that application. `plume state` shows
which of the three channels is available. In a Chromium browser, enable “Global
accessibility mode” (`chrome://accessibility`).

**The shortcut does nothing.** GNOME may have lost the combination:
`plume shortcut --diagnose`, then `plume shortcut --auto` to pick a free one.

**Nothing happens at all.** Run `plume state`: microphone? model? voice? Each line
tells you the exact command to run.

## Contributing

Usage reports are welcome, especially applications where typing fails: give the
program name and the output of `plume state` in an
[issue](https://github.com/FloDerail/plume/issues). Plume never records dictated
content.

## Author

Plume is created and maintained by **Florian Dérail** — 🌐
[florianderail.fr](https://florianderail.fr) · GitHub
[@FloDerail](https://github.com/FloDerail).

## License

Free and open source software: © 2026 Florian Dérail, released under
**GPL-3.0-or-later**. See [LICENSE](LICENSE).
