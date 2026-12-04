# Plume — commandes et réglages

Toutes les commandes s'utilisent depuis un terminal. `plume` seul affiche l'aide.

## Commandes

| Commande | Ce qu'elle fait |
|---|---|
| `plume` | affiche l'aide |
| `plume gui` | ouvre la fenêtre de réglages et d'état |
| `plume dictate` | dicte maintenant : écrit dans la fenêtre active, puis prononce |
| `plume state` | état complet : micro, moteur, écriture, voix, raccourci |
| `plume portal` | état de l'autorisation d'écriture par le portail GNOME |
| `plume text "…"` | nettoie un texte comme le ferait une dictée (ponctuation, majuscules) |
| `plume voice-test` | prononce une phrase de contrôle |
| `plume voice-on` / `voice-off` | active ou coupe les annonces vocales |
| `plume shortcut` | affiche le raccourci installé |
| `plume settings` | affiche tous les réglages |
| `plume undo` | retire le texte de la dernière dictée (demande confirmation) |
| `plume dictionary` | dictionnaire personnel : lister, ajouter, retirer |
| `plume key` | clés d'accès Mistral / Claude : état, enregistrement, essai |
| `plume inject "…"` | écrit un texte au clavier, pour tester une application |

## Options des commandes principales

```bash
plume dictate --seconds 30      # plafond de 30 s (0 = illimité)
plume dictate --no-speak        # écrire sans prononcer
plume dictate --no-type         # prononcer sans écrire
plume dictate --target          # montrer le champ qui recevrait le texte
plume dictate --state           # état de préparation de la dictée

plume shortcut --suggestions    # combinaisons libres proposées
plume shortcut --check "Super + H"   # vérifier qu'une combinaison est libre
plume shortcut --set "Ctrl+Alt+D"    # installer une combinaison
plume shortcut --auto           # en choisir une réellement capturable
plume shortcut --diagnose       # pourquoi GNOME ne capte pas la touche
plume shortcut --remove         # retirer le raccourci

plume portal --authorize        # demander et mémoriser l'autorisation
plume portal --type "test"      # essayer d'écrire, sans dicter
plume portal --forget           # oublier l'autorisation

plume settings --set dictation.silence_seconds=1.5 dictation.speak_transcript=false
plume settings --json           # sortie lisible par un script

plume undo                      # affiche la dernière dictée et demande confirmation
plume undo --show               # afficher sans rien retirer
plume undo --yes                # retirer sans demander (script)

plume dictionary                        # lister les règles
plume dictionary --add "drif=Drift"     # corriger un mot mal entendu
plume dictionary --remove drif          # retirer une règle

plume key                       # état des clés et du moteur choisi
plume key --set mistral         # enregistrer (saisie invisible)
plume key --test mistral        # essai réel de la clé
plume key --forget mistral      # oublier
```

## Réglages

Ils s'écrivent dans `~/.config/plume/config.toml` et se modifient aussi depuis
`plume gui`.

### Dictée

| Clé | Défaut | Rôle |
|---|---|---|
| `dictation.type_into_field` | `true` | écrire le texte dans le champ actif |
| `dictation.speak_transcript` | `true` | prononcer la phrase après l'avoir écrite |
| `dictation.silence_seconds` | `1.2` | silence qui termine la dictée |
| `dictation.start_timeout_seconds` | `8` | attente de la première parole |
| `dictation.max_seconds` | `0` | plafond de durée (0 = illimité) |
| `dictation.punctuate` | `true` | majuscule en début de phrase, espacement |
| `dictation.spoken_punctuation` | `true` | « virgule », « point » deviennent des signes |
| `dictation.keyboard_injection` | `true` | écrire au clavier là où l'accessibilité ne voit rien |
| `dictation.portal_injection` | `false` | passer d'abord par le portail GNOME (automatique en Flatpak) |
| `dictation.bubble` | `true` | bulle d'état pendant l'écoute |
| `dictation.bubble_anchor` | `bas` | position de la bulle (`bas` ou `haut`) |
| `dictation.then_ask` | `false` | poser une question à l'assistant IA après la dictée |

### Moteur et services en ligne

| Clé | Défaut | Rôle |
|---|---|---|
| `dictation.engine` | `vosk` | `vosk`, `whisper.cpp`, `openai-whisper` (hors ligne) ou `mistral` (en ligne) |
| `dictation.cleanup` | `none` | `none`, `cli` (assistant déjà connecté, sans clé), `mistral` ou `claude` (API) |

`cli` utilise un assistant déjà connecté sur la machine : `claude` (Claude Code),
`vibe` (Mistral Vibe) ou `gemini` (Gemini CLI). Le texte passe par leur entrée
standard, les CLI installés sont essayés l'un après l'autre (un quota épuisé passe
au suivant), et `PLUME_CLEANUP_CLI=gemini` force un choix unique.
Le dictionnaire personnel s'applique **avant** la relecture : « drif » devient
« Drift », puis le modèle ne fait que la ponctuation. Une réponse sans rapport avec le texte, ou un message de quota, est refusée.
Les CLI ne transcrivent pas l'audio : pour la dictée elle-même, il faut le moteur
local ou l'API Mistral.

Seul `mistral` en moteur envoie l'audio ailleurs. La clé d'accès n'est pas un
réglage : elle vient de `MISTRAL_API_KEY` / `ANTHROPIC_API_KEY`, du trousseau
GNOME, ou de `~/.config/plume/cloud.toml` (0600). La version Flatpak n'a pas
d'accès réseau : ces deux services y sont indisponibles.

### Voix

| Clé | Défaut | Rôle |
|---|---|---|
| `voice.enabled` | `false` | prononcer les phrases (les dictées sont lues si `dictation.speak_transcript` est actif) |
| `voice.min_severity` | `critical` | gravité minimale des annonces |
| `voice.rate` | `0` | débit de parole |
| `voice.volume` | `-10` | volume |
| `voice.cooldown_seconds` | `120` | délai minimal entre deux annonces |
| `voice.max_per_hour` | `6` | quota horaire |

## Dernière dictée et annulation

Plume note la dernière insertion (texte, longueur, heure, canal) dans
`~/.local/state/plume/last_dictation.json`, en 0600, pour pouvoir la retirer :

- `plume undo` affiche la phrase et demande confirmation ;
- au-delà de 10 minutes, l'annulation est refusée (le curseur a pu bouger) ;
- au-delà de 500 caractères, elle est refusée aussi (trop de retours arrière) ;
- la note est effacée dès qu'elle a servi, et remplacée par la dictée suivante.

Dans la fenêtre de réglages, la page **Dictée** propose « Annuler la dernière
dictée », avec une confirmation.

## Dictionnaire personnel

`~/.config/plume/dictionnaire.toml` corrige les mots que la reconnaissance
entend mal, après transcription :

```toml
[remplacements]
"drif" = "Drift"
"vosk" = "Vosk"
"jean" = "Jean"
```

Règles appliquées : **mot entier** (« drif » ne touche pas « driftwood »),
**majuscules ignorées** (« Drif », « DRIF »), expressions les plus longues
d'abord (« point com » avant « point »), 200 règles au maximum. L'édition se fait
aussi dans la page **Dictée** de la fenêtre de réglages.

## Fichiers

| Chemin | Contenu |
|---|---|
| `~/.config/plume/config.toml` | réglages |
| `~/.config/plume/portal_token` | autorisation du portail (lisible par vous seul, 0600) |
| `~/.local/share/plume/models/` | modèle de reconnaissance vocale |
| `~/.local/share/plume/venv/` | environnement Python de Vosk |
| `~/.local/state/plume/` | journaux de dictée |
| `~/.local/state/plume/last_dictation.json` | dernière dictée, pour l'annulation (0600) |
| `~/.local/state/plume/dictation.lock` | verrou : une seule dictée à la fois |
| `~/.config/plume/dictionnaire.toml` | dictionnaire personnel |
| `~/.config/plume/cloud.toml` | clés Mistral / Claude, en 0600 (si pas de trousseau) |

## Dépannage express

| Symptôme | À essayer |
|---|---|
| rien ne s'écrit, mais la bulle affiche la phrase | `plume state`, puis `plume portal --authorize` |
| le raccourci ne répond pas | `plume shortcut --diagnose`, puis `plume shortcut --auto` |
| pas de son | `plume voice-test`, vérifier speech-dispatcher |
| accents faux ou caractères bizarres | `plume state` (disposition lue ?), tester `plume inject "éàç" --delay 5` |
| le micro n'est pas trouvé | `plume state`, vérifier PipeWire/PulseAudio |
| une dictée ne démarre pas | une autre est peut-être en cours (verrou) : attendez sa fin |
| un mot revient toujours mal orthographié | `plume dictionary --add "entendu=écrit"` |
| « aucune clé mistral » alors que le moteur est réglé | `plume key --set mistral`, puis `plume key --test mistral` |
| la relecture ne change rien | elle est facultative : `plume key --test claude` dit pourquoi |
