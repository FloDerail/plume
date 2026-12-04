# Plume — local voice dictation for Linux

**Plume** turns your voice into text **in any window**, then reads the sentence
back to you. Everything stays on your machine: no cloud service, no API key, no
audio ever uploaded.

```
you speak  →  Vosk (local)  →  text  →  typed into the focused window
                                     →  spoken aloud
```

## Features

| Feature | Detail |
|---|---|
| Dictation | microphone capture, **local** Vosk transcription (French model), stops on silence |
| Typing | AT-SPI insertion into the real focused field, then `ydotool` keystrokes where AT-SPI sees nothing (terminals, Chromium) |
| Accents | the real keymap is read (`xmodmap`), so `é è ç à ù ê â ë` land correctly on AZERTY |
| Speech | the transcript is spoken (speech-dispatcher) with your language, rate and volume |
| Punctuation | spoken words become signs: “virgule”, “point”, “point d'interrogation”, “nouvelle ligne” |
| Bubble | a small overlay at the bottom centre while listening, with live transcription |
| Shortcut | `plume shortcut` suggests free combinations and checks that GNOME really grabs them |
| GUI | `plume gui`: a GTK4/libadwaita settings window (Dictation, Voice, Shortcut, Status) with instant saving and “Test voice” / “Test typing” buttons |

## Install

```bash
git clone https://github.com/FloDerail/plume && cd plume
./install.sh --dry-run   # show every change first
./install.sh             # user-level install, no root
```

Then, for local speech recognition (Vosk, ~50 MB French model):

```bash
python3 -m venv ~/.local/share/plume/venv
~/.local/share/plume/venv/bin/pip install vosk
# download vosk-model-small-fr-0.22 into ~/.local/share/plume/models/
```

`plume state` tells you what is missing and never installs anything itself.

## Commands

```bash
plume state               # mic, engine, typing, voice, shortcut
plume dictate             # dictate now: types and speaks
plume text "bonjour virgule ça va point d'interrogation"
plume shortcut --auto     # pick a combination GNOME actually grabs
plume settings            # all settings
plume gui                 # graphical settings window
```

Default shortcut: **Super + F9**.

## Privacy

Local transcription only. Text goes to the focused window and nowhere else.
Nothing about documents, URLs or passwords is ever logged. Plume does not
monitor RAM, GPU or disk: that is [Vigie](https://github.com/FloDerail/vigie)'s job.

License GPL-3.0.
