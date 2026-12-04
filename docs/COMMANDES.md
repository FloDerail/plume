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

### Voix

| Clé | Défaut | Rôle |
|---|---|---|
| `voice.enabled` | `false` | prononcer les phrases (les dictées sont lues si `dictation.speak_transcript` est actif) |
| `voice.min_severity` | `critical` | gravité minimale des annonces |
| `voice.rate` | `0` | débit de parole |
| `voice.volume` | `-10` | volume |
| `voice.cooldown_seconds` | `120` | délai minimal entre deux annonces |
| `voice.max_per_hour` | `6` | quota horaire |

## Fichiers

| Chemin | Contenu |
|---|---|
| `~/.config/plume/config.toml` | réglages |
| `~/.config/plume/portal_token` | autorisation du portail (lisible par vous seul, 0600) |
| `~/.local/share/plume/models/` | modèle de reconnaissance vocale |
| `~/.local/share/plume/venv/` | environnement Python de Vosk |
| `~/.local/state/plume/` | journaux de dictée |

## Dépannage express

| Symptôme | À essayer |
|---|---|
| rien ne s'écrit, mais la bulle affiche la phrase | `plume state`, puis `plume portal --authorize` |
| le raccourci ne répond pas | `plume shortcut --diagnose`, puis `plume shortcut --auto` |
| pas de son | `plume voice-test`, vérifier speech-dispatcher |
| accents faux ou caractères bizarres | `plume state` (disposition lue ?), tester `plume inject "éàç" --delay 5` |
| le micro n'est pas trouvé | `plume state`, vérifier PipeWire/PulseAudio |
