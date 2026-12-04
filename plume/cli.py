"""Ligne de commande de Plume : dicter, écrire, prononcer, régler.

Plume ne surveille rien : il prend la parole, la transcrit localement (Vosk),
écrit la phrase dans la fenêtre active et la prononce. Ces commandes sont
pensées pour être appelées par un raccourci clavier, jamais par un script
distant.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__, delivery, dictation, injection, paths
from .config import load_config
from .util import run, which


def _load():
    return load_config()


# --- dictée ---------------------------------------------------------------
def cmd_dictate(args: argparse.Namespace) -> int:
    """Dicte, écrit dans la fenêtre active et lit la phrase."""
    config = _load()
    state = dictation.describe_state(config)

    if args.state:
        from .hud import describe as describe_hud

        print(f"Capture micro : {state['capture'] or 'aucune'}")
        print(f"Moteurs       : {', '.join(state['engines']) or 'aucun'}")
        print(f"Arrêt         : au silence ({float(config.get('dictation.silence_seconds', 1.2)):g} s)")
        print(f"Plafond       : {float(config.get('dictation.max_seconds', 0) or 0):.0f} s (0 = illimité)")
        print(f"Bulle         : {describe_hud(config)['mode']}")
        print(f"Prêt          : {'oui' if state['ready'] else 'non'}")
        if state["hint"]:
            print()
            print(state["hint"])
        return 0

    if args.target:
        from .typing import environment_ok, find_target

        target, _node = find_target()
        print(f"Fenêtre active : {target.window or '—'}")
        print(f"Champ ciblé    : {target.label}")
        print(f"Détail         : {target.detail}")
        ready, detail = environment_ok()
        print(f"Écriture directe : {'oui' if ready else 'non'} — {detail}")
        return 0 if target.found else 1

    if not state["ready"]:
        print(state["hint"])
        return 1

    silence = float(config.get("dictation.silence_seconds", 1.2) or 1.2)
    limit = float(args.seconds) if args.seconds is not None else float(config.get("dictation.max_seconds", 0) or 0)
    ceiling = f", plafond {limit:.0f} s" if limit > 0 else ""
    print(f"Parlez maintenant… (arrêt après {silence:g} s de silence{ceiling})")

    from . import lock

    guard = lock.DictationLock()
    if not guard.acquire():
        print(guard.detail)
        return 1
    try:
        engine_name = args.engine or str(config.get("dictation.engine", "") or "")
        result = dictation.dictate(seconds=args.seconds, config=config, engine_name=engine_name)
    finally:
        guard.release()
    if not result.ok:
        print(f"Échec ({result.engine}) : {result.detail}")
        return 1

    print(f"\nTranscription ({result.engine}, {result.seconds:.1f} s) :")
    print(f"  {result.text}")

    text = result.text
    mode = "none" if args.no_cleanup else str(config.get("dictation.cleanup", "none") or "none")
    if mode not in {"none", ""}:
        from . import cloud

        cleaned_ok, cleaned = cloud.cleanup(text, config, mode)
        if cleaned_ok:
            print(f"Relecture ({mode}) : {len(text)} → {len(cleaned)} caractères")
            text = cleaned
        else:
            print(f"Relecture ignorée : {cleaned}")

    write = bool(config.get("dictation.type_into_field", True)) and not args.no_type
    speak = False if args.no_speak else None
    delivered = delivery.deliver(text, config, write=write, speak=speak)
    if write:
        print(f"Écriture dans le champ actif : {delivered.write_detail}")
    if delivered.speak_detail:
        print(f"Lecture vocale : {delivered.speak_detail}")

    if not args.no_notify and bool(config.get("dictation.notify", True)):
        body = "Texte inséré dans le champ actif." if delivered.written else text[:180]
        run(
            ["notify-send", "--app-name", "Plume", "--urgency", "low",
             "--icon", "audio-input-microphone-symbolic", "Plume", body],
            timeout=5,
        )
    return 0


# --- écriture au clavier ---------------------------------------------------
def cmd_inject(args: argparse.Namespace) -> int:
    """Écrit un texte au clavier dans la fenêtre focalisée (vérification)."""
    ok, detail = injection.available()
    if not ok:
        print(detail)
        return 1
    if args.delay > 0:
        print(f"Frappe dans {args.delay} s — cliquez dans la fenêtre cible…")
        time.sleep(args.delay)
    typed, typed_detail = injection.type_text(args.text)
    print(f"Clavier : {typed_detail}")
    return 0 if typed else 1


# --- texte -----------------------------------------------------------------
def cmd_text(args: argparse.Namespace) -> int:
    """Nettoie un texte comme le ferait une dictée (ponctuation, majuscules)."""
    config = _load()
    cleaned = dictation.clean_transcript(
        args.text,
        bool(config.get("dictation.punctuate", True)),
        bool(config.get("dictation.spoken_punctuation", True)),
    )
    if args.cleanup:
        from . import cloud

        mode = args.cleanup if args.cleanup != "config" else str(config.get("dictation.cleanup", "none"))
        ok, result = cloud.cleanup(cleaned, config, mode)
        if ok:
            print(f"Relecture ({mode}) :")
            cleaned = result
        else:
            print(f"Relecture ignorée : {result}")
    if args.speak:
        from .notifications.voice import speak_text

        print(f"Lecture : {speak_text(cleaned, config)[1]}")
    print(cleaned)
    return 0


# --- voix ------------------------------------------------------------------
def cmd_voice_test(args: argparse.Namespace) -> int:
    """Prononce une phrase de contrôle avec la voix configurée."""
    from .notifications.voice import speak_text

    config = _load()
    phrase = args.text or "Bonjour, je suis Plume. Votre voix est prête."
    ok, detail = speak_text(phrase, config, max_chars=400)
    print(f"Voix : {detail}")
    return 0 if ok else 1


def cmd_voice_on(_args: argparse.Namespace) -> int:
    from .notifications.voice import set_voice

    set_voice(True)
    print("Annonces vocales activées.")
    return 0


def cmd_voice_off(_args: argparse.Namespace) -> int:
    from .notifications.voice import set_voice

    set_voice(False)
    print("Annonces vocales coupées (la dictée reste pilotée par dictation.speak_transcript).")
    return 0


# --- raccourci -------------------------------------------------------------
def cmd_shortcut(args: argparse.Namespace) -> int:
    """Affiche, teste ou installe le raccourci de dictée."""
    from . import shortcuts

    if args.suggestions:
        print("Combinaisons proposées :")
        for binding, label, note in shortcuts.SUGGESTIONS:
            taken = shortcuts.conflicts(binding)
            state = f"pris : {', '.join(taken[:2])}" if taken else "libre"
            print(f"  {label:22s} {binding:22s} {state}{' — ' + note if note else ''}")
        return 0

    if args.check:
        cleaned, error = shortcuts.validate_binding(args.check)
        if error:
            print(f"Combinaison refusée : {error}")
            return 2
        taken = shortcuts.conflicts(cleaned)
        print(f"{cleaned} : " + (f"déjà utilisé par {', '.join(taken[:3])}" if taken else "libre"))
        return 0 if not taken else 1

    if args.diagnose:
        for line in shortcuts.diagnose():
            print(line)
        return 0

    if args.auto:
        print("Recherche d'une combinaison réellement capturable (quelques secondes)…")
        binding, detail = shortcuts.pick_available()
        print(detail if binding else f"aucune combinaison libre : {detail}")
        return 0 if binding else 1

    if args.remove:
        ok, detail = shortcuts.remove()
        print(detail)
        return 0 if ok else 1

    if args.set:
        ok, detail = shortcuts.apply_binding(args.set)
        print(detail)
        return 0 if ok else 1

    current = shortcuts.state()
    print(f"Raccourci installé : {'oui' if current.installed else 'non'}")
    if current.installed:
        print(f"  combinaison : {current.binding}")
        print(f"  commande    : {current.command}")
    print('\nChanger    : plume shortcut --set "Super + H"')
    print("Proposer   : plume shortcut --suggestions")
    print("Diagnostic : plume shortcut --diagnose")
    return 0


# --- réglages --------------------------------------------------------------
def cmd_portal(args: argparse.Namespace) -> int:
    """Portail XDG RemoteDesktop : état, autorisation, oubli, essai d'écriture."""
    from . import portal

    if args.forget:
        print("Autorisation oubliée." if portal.forget_token() else "Aucune autorisation enregistrée.")
        return 0
    if args.authorize:
        print("Une fenêtre du portail peut demander l'autorisation du clavier…")
        ok, detail = portal.authorize()
        print(detail)
        return 0 if ok else 1
    if args.type is not None:
        if args.delay > 0:
            print(f"Frappe dans {args.delay} s — cliquez dans la fenêtre cible…")
            time.sleep(args.delay)
        typed, detail = portal.type_text(args.type)
        print(f"Portail : {detail}")
        return 0 if typed else 1
    info = portal.describe()
    print(f"Portail XDG    : {'disponible' if info['available'] else 'indisponible'} — {info['detail']}")
    print(f"  Autorisation : {'mémorisée' if info['token'] else 'aucune (plume portal --authorize)'}")
    print(f"  Flatpak      : {'oui' if info['flatpak'] else 'non'}")
    print(f"  Identifiant  : {info['app_id']}")
    return 0 if info["available"] else 1


def cmd_settings(args: argparse.Namespace) -> int:
    """Affiche ou modifie les réglages de la voix et de la dictée."""
    from . import settings as settings_module

    config = _load()
    if args.set:
        values, errors = settings_module.parse_assignments(args.set)
        if errors:
            print(" ; ".join(errors))
            return 1
        modified, apply_errors, path = settings_module.apply(values, config)
        if apply_errors:
            print(" ; ".join(apply_errors))
            return 1
        if not modified:
            print("Aucun changement : les valeurs demandées sont déjà en place.")
            return 0
        for key, (before, after) in modified.items():
            print(f"{key} : {before} → {after}")
        if path:
            print(f"Enregistré dans {path}")
        return 0
    if args.json:
        print(json.dumps(settings_module.current(config), ensure_ascii=False, indent=2))
        return 0
    for line in settings_module.describe(config):
        print(line)
    return 0


def cmd_gui(_args: argparse.Namespace) -> int:
    """Ouvre l'interface graphique de Plume (GTK 4 / libadwaita)."""
    try:
        from .gui import main as gui_main
    except (ImportError, ValueError) as error:
        print(f"Interface graphique indisponible : {error}")
        print("Installez python3-gi, gir1.2-gtk-4.0 et gir1.2-adw-1.")
        return 1
    return gui_main([sys.argv[0]])


# --- état ------------------------------------------------------------------
def cmd_key(args: argparse.Namespace) -> int:
    """Clés d'accès des services en ligne (Mistral, Claude)."""
    from . import cloud

    if args.forget:
        ok, detail = cloud.forget_key(args.forget)
        print(detail)
        return 0 if ok else 1
    if args.set:
        provider = args.set
        if provider not in cloud.PROVIDERS:
            print(f"Fournisseur inconnu : {provider} (attendu : {' ou '.join(cloud.PROVIDERS)})")
            return 2
        value = args.value or ""
        if not value:
            import getpass

            value = getpass.getpass(f"Clé {provider} (saisie invisible) : ")
        ok, detail = cloud.store_key(provider, value)
        print(detail)
        return 0 if ok else 1
    if args.test:
        provider = args.test
        ok, detail = cloud.available(provider)
        print(detail)
        if not ok:
            return 1
        worked, message = cloud.cleanup("bonjour euh je test virgule la clé", None, provider)
        print(f"Essai réel : {'réussi — ' + message if worked else message}")
        return 0 if worked else 1

    info = cloud.describe(_load())
    for provider in cloud.PROVIDERS:
        ok, detail = info[provider]
        print(f"  {provider:8} : {'prêt' if ok else 'non'} — {detail}")
    print()
    print("Assistants déjà connectés (aucune clé, abonnement existant) :")
    for name, label, installed in info["clis"]:
        print(f"  {name:8} : {'installé' if installed else 'absent'} — {label}")
    ok, detail = info["cli"]
    print(f"  relecture CLI : {'possible' if ok else 'impossible'} — {detail}")
    print(f"  moteur  : {info['engine']}")
    print(f"  relecture : {info['cleanup']}")
    print()
    print("Sans clé    : plume settings --set dictation.cleanup=cli")
    print("Enregistrer : plume key --set mistral   (ou --set claude)")
    print("Vérifier    : plume key --test mistral")
    print("Oublier     : plume key --forget mistral")
    return 0


def cmd_undo(args: argparse.Namespace) -> int:
    """Retirer la dernière dictée (avec confirmation par défaut)."""
    from . import undo

    ok, detail, payload = undo.check()
    if not ok or payload is None:
        print(detail)
        return 1
    preview = str(payload.get("text") or "")
    if len(preview) > 160:
        preview = preview[:160] + "…"
    print(f"Dernière dictée ({payload['chars']} caractères) :")
    print(f"  {preview}")
    if args.show:
        return 0
    if not args.yes:
        answer = input("La retirer ? [o/N] ").strip().lower()
        if answer not in {"o", "oui", "y", "yes"}:
            print("Annulé.")
            return 1
    done, message = undo.apply(_load())
    print(message)
    return 0 if done else 1


def cmd_dictionary(args: argparse.Namespace) -> int:
    """Lister, ajouter ou retirer des corrections personnelles."""
    from . import dictionary

    if args.add:
        source, _, target = args.add.partition("=")
        ok, detail = dictionary.add(source, target)
        print(detail)
        return 0 if ok else 1
    if args.remove:
        ok, detail = dictionary.remove(args.remove)
        print(detail)
        return 0 if ok else 1
    rules = dictionary.entries()
    if not rules:
        print("Dictionnaire vide.")
        print('Ajouter : plume dictionary --add "drif=Drift"')
        return 0
    for heard, written in rules:
        print(f"  {heard} → {written}")
    print(f"\n{len(rules)} règle(s) — fichier : {dictionary.path()}")
    return 0


def cmd_state(args: argparse.Namespace) -> int:
    """État complet : micro, moteur, voix, raccourci, dossiers."""
    from . import shortcuts
    from .notifications.voice import build_speaker
    from .typing import environment_ok

    config = _load()
    state = dictation.describe_state(config)
    ready, typing_detail = environment_ok()
    speaker = build_speaker(config)
    inject_ok, inject_detail = injection.available()
    print(f"Plume {__version__}")
    print(f"  Micro           : {state['capture'] or 'aucun'}")
    print(f"  Moteurs         : {', '.join(state['engines']) or 'aucun'}")
    print(f"  Dictée prête    : {'oui' if state['ready'] else 'non'}")
    print(f"  Écriture AT-SPI : {'oui' if ready else 'non'} — {typing_detail}")
    print(f"  Clavier         : {'oui' if inject_ok else 'non'} — {inject_detail}")
    from . import portal

    portal_info = portal.describe()
    print(
        f"  Portail XDG     : {'oui' if portal_info['available'] else 'non'}"
        f" — autorisation {'mémorisée' if portal_info['token'] else 'absente (plume portal --authorize)'}"
    )
    print(f"  Voix            : {'disponible' if speaker.available else 'indisponible'} (langue {speaker.language})")
    from . import cloud

    online = cloud.describe(config)
    print(f"  Moteur choisi   : {online['engine']} · relecture : {online['cleanup']}")
    for provider in cloud.PROVIDERS:
        ok, detail = online[provider]
        print(f"  {provider:15} : {'prêt' if ok else 'non'} — {detail}")
    cli_ok, cli_detail = online["cli"]
    print(f"  Assistance CLI  : {'prête' if cli_ok else 'non'} — {cli_detail}")
    print(f"  Dossiers        : {paths.data_dir()}")
    raccourci = shortcuts.state()
    print(
        "  Raccourci       : "
        + (f"{raccourci.binding} → {raccourci.command}" if raccourci.installed else "aucun (plume shortcut --set)")
    )
    if state["hint"]:
        print()
        print(state["hint"])
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plume",
        description="Plume — dictée vocale locale : la parole devient du texte, partout.",
    )
    parser.add_argument("--version", action="version", version=f"Plume {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    dictate = subparsers.add_parser("dictate", help="dicter, écrire puis prononcer")
    dictate.add_argument("--seconds", type=float, default=None, help="plafond en secondes (0 = illimité)")
    dictate.add_argument("--engine", default=None, help="moteur de transcription (vosk, whisper.cpp…)")
    dictate.add_argument("--state", action="store_true", help="afficher l'état de la dictée")
    dictate.add_argument("--target", action="store_true", help="afficher le champ qui recevrait le texte")
    dictate.add_argument("--no-type", action="store_true", help="ne pas écrire (la phrase reste lue)")
    dictate.add_argument("--no-speak", action="store_true", help="ne pas prononcer la transcription")
    dictate.add_argument("--no-notify", action="store_true", help="sans notification de fin")
    dictate.add_argument("--no-cleanup", action="store_true", help="sans relecture du texte par un LLM")

    inject = subparsers.add_parser("inject", help="écrire un texte au clavier (test)")
    inject.add_argument("text", help="texte à taper dans la fenêtre focalisée")
    inject.add_argument("--delay", type=int, default=5, help="délai avant frappe (secondes)")

    text = subparsers.add_parser("text", help="nettoyer un texte comme une dictée (ponctuation)")
    text.add_argument("text", help="texte à nettoyer")
    text.add_argument("--speak", action="store_true", help="le prononcer ensuite")
    text.add_argument(
        "--cleanup",
        nargs="?",
        const="config",
        metavar="MODE",
        help="faire relire par un LLM (config, cli, cli:vibe, mistral, claude) — sans micro",
    )

    voice_test = subparsers.add_parser("voice-test", help="prononcer une phrase de contrôle")
    voice_test.add_argument("text", nargs="?", help="phrase à prononcer")
    subparsers.add_parser("voice-on", help="activer les annonces vocales")
    subparsers.add_parser("voice-off", help="couper les annonces vocales")

    shortcut = subparsers.add_parser("shortcut", help="raccourci clavier de dictée")
    shortcut.add_argument("--suggestions", action="store_true")
    shortcut.add_argument("--check", metavar="COMBINAISON")
    shortcut.add_argument("--set", metavar="COMBINAISON")
    shortcut.add_argument("--auto", action="store_true")
    shortcut.add_argument("--remove", action="store_true")
    shortcut.add_argument("--diagnose", action="store_true")

    settings_parser = subparsers.add_parser("settings", help="réglages de la voix et de la dictée")
    settings_parser.add_argument("--set", nargs="+", metavar="clé=valeur")
    settings_parser.add_argument("--json", action="store_true")

    portal_parser = subparsers.add_parser(
        "portal", help="écriture par le portail XDG (Flatpak, Wayland)"
    )
    portal_parser.add_argument("--authorize", action="store_true", help="demander et mémoriser l'autorisation")
    portal_parser.add_argument("--forget", action="store_true", help="oublier l'autorisation")
    portal_parser.add_argument("--type", metavar="TEXTE", default=None, help="essayer d'écrire ce texte")
    portal_parser.add_argument("--delay", type=float, default=0.0, help="attendre avant de frapper")

    subparsers.add_parser("gui", help="ouvrir l'interface graphique")
    key_parser = subparsers.add_parser("key", help="clés d'accès Mistral / Claude")
    key_parser.add_argument("--set", metavar="FOURNISSEUR", help="enregistrer une clé (mistral, claude)")
    key_parser.add_argument("--value", metavar="CLÉ", help="clé fournie directement (sinon saisie invisible)")
    key_parser.add_argument("--forget", metavar="FOURNISSEUR", help="oublier une clé")
    key_parser.add_argument("--test", metavar="FOURNISSEUR", help="vérifier la clé par un essai réel")

    undo_parser = subparsers.add_parser("undo", help="retirer la dernière dictée")
    undo_parser.add_argument("--yes", action="store_true", help="sans demander de confirmation")
    undo_parser.add_argument("--show", action="store_true", help="afficher sans rien retirer")

    dictionary_parser = subparsers.add_parser(
        "dictionary", help="dictionnaire personnel (corriger les mots mal entendus)"
    )
    dictionary_parser.add_argument("--add", metavar="ENTENDU=ÉCRIT", help='ex. "drif=Drift"')
    dictionary_parser.add_argument("--remove", metavar="ENTENDU", help="retirer une règle")

    subparsers.add_parser("state", help="état complet de Plume")
    return parser


COMMANDS = {
    "dictate": cmd_dictate,
    "inject": cmd_inject,
    "text": cmd_text,
    "voice-test": cmd_voice_test,
    "voice-on": cmd_voice_on,
    "voice-off": cmd_voice_off,
    "shortcut": cmd_shortcut,
    "settings": cmd_settings,
    "gui": cmd_gui,
    "portal": cmd_portal,
    "state": cmd_state,
    "undo": cmd_undo,
    "key": cmd_key,
    "dictionary": cmd_dictionary,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    handler = COMMANDS.get(args.command)
    if handler is None:
        parser.print_help()
        return 2
    paths.ensure_dirs()
    try:
        return handler(args)
    except KeyboardInterrupt:
        print("\nInterrompu.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
