<p align="center">
  <img src="flatpak/fr.plume.Plume.svg" width="128" alt="Plume">
</p>

# Plume

**La dictée vocale qui écrit partout, et qui reste chez vous.**
Logiciel libre par **[Florian Dérail](https://florianderail.fr)**.
*Local voice dictation for Linux: speak, and the text appears in any window.*

🇬🇧 **English: [README.en.md](README.en.md)** ·
📖 **Commandes et réglages : [docs/COMMANDES.md](docs/COMMANDES.md)** ·
🔧 **Détails techniques : [docs/TECHNIQUE.md](docs/TECHNIQUE.md)**

> *« Je voulais dicter mes courriels comme sur mon téléphone, sans que ma voix
> parte chez un géant du cloud. Alors Plume transcrit sur la machine. »*

Appuyez sur **Super + F9**, parlez, taisez-vous : la phrase s'écrit dans le champ
où vous êtes, puis Plume vous la relit. Une bulle discrète affiche ce qui est
compris, en direct.

La reconnaissance vocale tourne **sur votre ordinateur**. Aucun compte, aucune
clé, aucun abonnement, et votre voix ne part nulle part.

## Ce que ça change au quotidien

- **Vous dictez au lieu de taper**, dans le courriel, le document, le terminal ou
  le champ d'un site web — pas seulement dans une application dédiée.
- **Vous vous arrêtez, ça s'arrête.** Une seconde de silence termine la dictée :
  aucune touche à presser, aucune limite de durée imposée.
- **Vous entendez ce qui a été écrit**, si vous le souhaitez, ce qui évite les
  surprises dans un texte long.
- **Vous gardez vos accents.** `é è ç à ù ê â ë` arrivent correctement en AZERTY,
  quelle que soit la technique d'écriture utilisée.
- **Vous ponctuez en parlant** : « virgule », « point », « point d'interrogation »,
  « point d'exclamation », « nouvelle ligne ».
- **Vous vous trompez, vous annulez** : le texte de la dernière dictée se retire
  d'un clic (`plume undo`), sans le sélectionner à la souris.

## Fonctionnalités

**La dictée**

- Raccourci **Super + F9** (modifiable : `plume shortcut --set "Ctrl+Alt+D"`, ou
  depuis la fenêtre de réglages).
- Arrêt automatique au silence, seuil réglable, plafond de durée optionnel.
- **Ponctuation dictée** et mise en forme légère (majuscule en début de phrase).
- **Dictionnaire personnel** : les mots que la reconnaissance entend mal
  (« drif » pour Drift, un prénom, du jargon) sont corrigés automatiquement,
  mot entier et majuscules ignorées.
- **Annuler la dernière dictée** (`plume undo`) : le texte inséré est retiré en
  rejouant des retours arrière, avec confirmation et limite de temps.
- **Écriture partout** : éditeurs GTK, LibreOffice, navigateurs, terminaux,
  champs de formulaires.
- **Lecture à voix haute** de la phrase, avec la langue, le débit et le volume
  choisis.

**La discrétion**

- Rien ne tourne au repos : Plume ne s'active que pendant la dictée, quelques
  secondes à la fois. Aucun service permanent.
- Une **bulle** en bas au centre de l'écran principal indique l'écoute, sans
  voler le focus ni gêner le travail en cours.
- Rien n'est archivé : la dernière phrase reste notée quelques minutes, dans un
  fichier lisible par vous seul, uniquement pour pouvoir l'annuler — puis elle
  est effacée.

**Les réglages, sans fichier à éditer**

- Une vraie **fenêtre de réglages** en français : dictée, voix, raccourci, état
  des composants.
- Boutons de contrôle : **tester la voix**, **tester l'écriture** (compte à
  rebours avant d'écrire dans la fenêtre visée), **dicter maintenant**.
- Plus de vingt réglages accessibles aussi en ligne de commande (`plume settings`).

**Trois façons d'écrire, pour n'échouer nulle part**

Plume essaie dans l'ordre le meilleur moyen disponible : l'**accessibilité GTK**
(insertion propre au curseur), le **portail GNOME** (sans aucun accès privilégié,
la voie de Wayland et du Flatpak), puis un **vrai clavier virtuel** pour les
terminaux et les applications qui n'exposent rien. Vous n'avez rien à choisir.

## Mistral et Claude, si vous le voulez

Plume marche sans réseau. Deux services en ligne existent, **désactivés par
défaut**, et chacun ne s'active que sur votre demande explicite :

| Service | Ce qui sort de la machine | Ce que ça apporte |
|---|---|---|
| Moteur **Mistral Voxtral** | l'**audio** de la dictée, envoyé à `api.mistral.ai` | une transcription nettement plus précise que le petit modèle local (~0,003 $/minute) |
| **Relecture** du texte (Mistral ou Claude, API) | le **texte seul**, jamais l'audio | ponctuation, majuscules, « euh » et répétitions retirés |
| **Relecture par un assistant déjà connecté** (`cli`) | le **texte seul**, à votre abonnement | la même chose, **sans clé et sans API payante à l'usage** |

La relecture `cli` se contente de l'outil que vous utilisez déjà : **Claude Code**
(`claude`), **Mistral Vibe** (`vibe`) ou **Gemini CLI** (`gemini`). Plume envoie le
texte à son entrée standard, récupère la réponse, vérifie qu'elle ressemble bien
au texte dicté et refuse tout message d'erreur ou de quota. Si le premier
assistant est à court de quota, **le suivant prend le relais** sans rien changer
de votre côté.

```bash
plume settings --set dictation.cleanup=cli      # premier assistant installé
PLUME_CLEANUP_CLI=vibe plume dictate           # ou choisir explicitement
plume text "bonjour euh je teste" --cleanup    # essayer sans micro
```

Les CLI ne savent pas transcrire l'audio : pour la dictée elle-même, c'est le
moteur local (Vosk, whisper.cpp) ou l'API Mistral.

```bash
plume key --set mistral      # enregistre la clé (saisie invisible)
plume key --test mistral     # essai réel, pour vérifier
plume settings --set dictation.engine=mistral      # dictée par Mistral
plume settings --set dictation.cleanup=claude      # relecture par Claude
plume dictate --no-cleanup   # une fois, sans relecture
plume key --forget mistral   # oublier la clé
```

La clé est lue d'abord dans `MISTRAL_API_KEY` / `ANTHROPIC_API_KEY`, puis dans le
trousseau GNOME (`secret-tool`), et à défaut dans `~/.config/plume/cloud.toml` en
0600 — jamais dans la configuration de Plume, jamais affichée. Si le réseau
manque, la clé est refusée ou la réponse est vide, Plume revient au moteur local
sans rien perdre de votre dictée.

Deux limites à connaître : **Claude ne transcrit pas l'audio** (l'API Anthropic
n'accepte pas de son) — il ne peut que relire le texte ; et la **version Flatpak
n'a aucun accès réseau**, donc ces deux services n'y fonctionnent pas. Pour les
utiliser, gardez l'installation dans votre dossier personnel.

## Vos données restent chez vous

- La transcription se fait en local (Vosk), **hors ligne**.
- Le texte va dans la fenêtre active, et nulle part ailleurs.
- Pas de télémétrie, pas de compte, pas de clé d'API, pas de serveur.
- Internet ne sert qu'une fois, pour télécharger le modèle de reconnaissance
  vocale (50 Mio).

## Installation

Prérequis (déjà présents sur Zorin OS 18 / Ubuntu 24.04) : Python 3.11+,
GTK 4 + libadwaita, PyGObject, PipeWire ou PulseAudio, speech-dispatcher pour la
voix.

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 speech-dispatcher
```

Récupérer et installer, entièrement dans votre dossier personnel :

```bash
git clone https://github.com/FloDerail/plume.git && cd plume
./install.sh --dry-run     # voir ce qui serait modifié
./install.sh               # installer : commande `plume`, menu, raccourci
plume state                # ce qui est prêt, ce qui manque
```

Puis la reconnaissance vocale, une seule fois :

```bash
python3 -m venv ~/.local/share/plume/venv
~/.local/share/plume/venv/bin/pip install vosk
mkdir -p ~/.local/share/plume/models
# décompresser ici vosk-model-small-fr-0.22 :
#   https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip
```

`plume state` dit précisément ce qui manque, sans jamais installer à votre place.
Au premier usage, GNOME peut demander l'autorisation d'écrire au clavier
(`plume portal --authorize`) : acceptez une fois, elle est mémorisée.

**Flatpak** (facultatif, pour un bac à sable) :

```bash
sudo apt install flatpak-builder
flatpak install --user flathub org.gnome.Platform//51 org.gnome.Sdk//51
scripts/build-flatpak.sh
flatpak run fr.plume.Plume gui
```

Trois choses changent dans le bac à sable, et le paquet les gère seul :

1. **l'écriture passe par le portail GNOME** — l'accessibilité y est fermée aux
   autres applications : autorisez une fois avec `flatpak run fr.plume.Plume
   portal --authorize` ;
2. **le modèle de reconnaissance vocale** doit être placé dans le dossier privé
   de l'application : `~/.var/app/fr.plume.Plume/data/plume/models/` ;
3. **la lecture à voix haute** utilise speech-dispatcher de votre machine, via
   `flatpak-spawn --host` (le runtime ne l'embarque pas).

## Utilisation

```bash
plume gui                 # la fenêtre de réglages et d'état
plume dictate             # dicter maintenant
plume state               # micro, moteur, écriture, voix, raccourci
plume portal              # l'autorisation d'écriture (portail GNOME)
plume settings            # tous les réglages
plume undo                # retirer la dernière dictée
plume dictionary          # dictionnaire personnel (mots mal entendus)
```

Chaque commande, option et clé de configuration est décrite dans
**[docs/COMMANDES.md](docs/COMMANDES.md)**.

## Si quelque chose ne va pas

**La bulle affiche ma phrase, mais rien ne s'écrit.**
La transcription fonctionne : c'est l'écriture qui est bloquée dans cette
application. `plume state` indique lequel des trois moyens est disponible. Dans un
navigateur Chromium, activez « Global accessibility mode » (`chrome://accessibility`).

**Le raccourci ne répond pas.**
GNOME a pu perdre la main sur la combinaison : `plume shortcut --diagnose`, puis
`plume shortcut --auto` pour en choisir une réellement libre.

**Rien ne se passe du tout.**
`plume state` : micro détecté ? modèle Vosk présent ? voix disponible ? Chaque
ligne indique la commande exacte à lancer.

## Contribuer

Les retours d'usage sont les bienvenus, en particulier les applications où
l'écriture échoue : indiquez le nom du logiciel et la sortie de `plume state` dans
une [issue](https://github.com/FloDerail/plume/issues). Aucun contenu dicté n'est
enregistré par Plume.

## Auteur

Plume est créé et maintenu par **Florian Dérail** — 🌐
[florianderail.fr](https://florianderail.fr) · GitHub
[@FloDerail](https://github.com/FloDerail).

## Licence

Logiciel libre : © 2026 Florian Dérail, sous licence **GPL-3.0-or-later**.
Voir [LICENSE](LICENSE).
