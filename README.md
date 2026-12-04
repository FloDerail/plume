# Plume — dictée vocale locale pour Linux

**Plume** transforme votre voix en texte, **dans n'importe quelle fenêtre**, et
prononce la phrase qu'il vient d'écrire. Tout se passe sur votre machine :
aucun service en ligne, aucune clé d'API, aucun audio envoyé quelque part.

```
vous parlez  →  Vosk (local)  →  texte  →  écrit dans la fenêtre active
                                        →  lu à voix haute
```

## Ce que Plume fait

| Fonction | Détail |
|---|---|
| Dictée | capture micro (`arecord`), transcription **locale** avec Vosk (modèle français), arrêt automatique au silence |
| Écriture | insertion AT-SPI dans le champ qui a réellement le focus, puis frappes clavier `ydotool` là où AT-SPI ne voit rien (terminaux, Chromium) |
| Accents | la disposition réelle est lue (`xmodmap`), donc `é è ç à ù ê â ë` arrivent correctement en AZERTY |
| Parole | la transcription est prononcée (speech-dispatcher), avec la langue, le débit et le volume configurés |
| Ponctuation | les mots prononcés deviennent des signes : « virgule », « point », « point d'interrogation », « nouvelle ligne »… |
| Bulle | une pastille discrète en bas au centre pendant l'écoute, avec la transcription en direct |
| Interface | `plume gui` : fenêtre de réglages GTK4/libadwaita (Dictée, Voix, Raccourci, État), enregistrement immédiat, boutons « Tester la voix » et « Tester l'écriture » |
| Réglages | `plume settings`, plus de 20 réglages (seuil de silence, plafond, ponctuation, voix, bulle, injection clavier) |
| Raccourci | `plume shortcut` : propose des combinaisons libres, vérifie que GNOME les capture vraiment |

## Installation

```bash
git clone https://github.com/FloDerail/plume && cd plume
./install.sh              # installe dans le répertoire personnel, sans root
./install.sh --dry-run    # montre chaque action avant de la faire
```

`install.sh` crée `~/.config/plume`, `~/.local/share/plume`,
`~/.local/state/plume`, un lien `~/.local/bin/plume`, l'entrée de menu et le
raccourci clavier. Aucun service permanent n'est nécessaire : Plume ne s'exécute
que pendant la dictée.

### Reconnaissance vocale (Vosk, local)

```bash
python3 -m venv ~/.local/share/plume/venv
~/.local/share/plume/venv/bin/pip install vosk
mkdir -p ~/.local/share/plume/models
# modèle français ~50 Mio, à décompresser dans ce dossier :
#   https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip
```

`plume state` indique ce qui manque, sans rien installer à votre place.

## Commandes

```bash
plume                     # aide
plume state               # micro, moteur, écriture, voix, raccourci
plume dictate             # dicter maintenant (écrit + parle)
plume dictate --no-speak  # écrire sans prononcer
plume text "bonjour virgule ça va point d'interrogation"   # tester la ponctuation
plume voice-test          # tester la voix
plume shortcut --auto     # choisir une combinaison réellement capturable
plume settings            # tous les réglages
plume gui                 # interface graphique de réglages
```

L'interface graphique s'ouvre aussi par le menu Applications → **Plume** (ou
« Réglages de Plume »). Chaque changement y est écrit immédiatement dans
`~/.config/plume/config.toml`, exactement comme avec `plume settings`, et une
valeur refusée est annulée à l'écran : rien n'est jamais imposé en silence.

Raccourci installé par défaut : **Super + F9** (remplaçable dans la page Raccourci de
l'interface graphique ou avec `plume shortcut --set "Super + H"`).

## Où le texte arrive réellement

| Application | Écriture |
|---|---|
| Éditeurs GTK (Text Editor, gedit…), champs GTK | oui, insertion au curseur |
| Firefox | oui si un champ a le focus |
| Chrome, Chromium, Opera, Brave, Electron | après « Global accessibility mode » (`chrome://accessibility`), sinon frappes clavier |
| Terminaux, éditeurs sans AT-SPI | frappes clavier `ydotool` (nécessite le paquet + `scripts/setup-ydotool.sh`) |
| Windows de Plume lui-même | **jamais** |

## Accès clavier (ydotool)

Pour écrire dans les terminaux et dans Chromium sans accessibilité, Plume a
besoin de `ydotool`, qui frappe de vraies touches :

```bash
sudo apt install ydotool
sudo bash scripts/setup-ydotool.sh          # règle udev « uaccess », révocable
sudo bash scripts/setup-ydotool.sh --revert # pour tout retirer
plume inject "test éàç" --delay 5           # vérifier, puis cliquer dans la cible
```

Aucun `sudo` permanent n'est accordé : l'accès vient d'une règle udev limitée à
l'utilisateur de la session locale.

## Sécurité et vie privée

- Aucun contenu audio ni texte n'est transmis : la transcription est locale.
- Jamais d'écriture dans une fenêtre devinée : seule la fenêtre active est visée.
- Jamais de contenu de document, d'URL ou de mot de passe journalisé.
- La dictée n'écrit pas dans un champ de mot de passe de manière silencieuse :
  `ydotool` frappe là où vous avez le focus, comme votre clavier.
- `dictation.keyboard_injection = false` désactive les frappes clavier.

## Ce que Plume ne fait pas

Il ne surveille pas la mémoire, le GPU ou le disque : c'est le rôle de
[Vigie](https://github.com/FloDerail/vigie), avec lequel il vit très bien. Les deux sont indépendants.

## Tests

```bash
PYTHONPATH=. python3 -m unittest discover -s tests -v   # 58 tests
```

Licence GPL-3.0.
