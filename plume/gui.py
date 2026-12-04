"""Interface graphique de Plume (GTK 4 / libadwaita).

Une fenêtre unique, quatre pages :

* **Dictée** — silence de fin, plafond, ponctuation, écriture, bulle ;
* **Voix** — annonces, langue, débit, volume, lecture de la transcription ;
* **Raccourci** — combinaison actuelle, propositions libres, saisie libre,
  diagnostic de la capture réelle par GNOME ;
* **État** — micro, moteur Vosk, écriture AT-SPI, clavier, voix.

Chaque changement est écrit immédiatement dans ``~/.config/plume/config.toml``
par :func:`plume.settings.apply` : une valeur refusée laisse la configuration
intacte et l'interface revient à l'état précédent.
"""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from . import __version__, injection, paths, shortcuts  # noqa: E402
from . import settings as settings_module  # noqa: E402
from .config import load_config  # noqa: E402
from .dictation import describe_state  # noqa: E402
from .notifications.voice import build_speaker, speak_text  # noqa: E402
from .typing import environment_ok  # noqa: E402

APP_ID = "fr.plume.Plume"

ICONS = {
    "dictation": "audio-input-microphone-symbolic",
    "voice": "audio-speakers-symbolic",
    "shortcut": "preferences-desktop-keyboard-shortcuts-symbolic",
    "state": "dialog-information-symbolic",
}


# --- partie pure (testable sans affichage) ---------------------------------
def split_settings() -> dict[str, list[settings_module.Setting]]:
    """Répartit les réglages par page : dictée et voix."""
    pages: dict[str, list[settings_module.Setting]] = {"dictation": [], "voice": []}
    for setting in settings_module.for_group("voice"):
        page = "dictation" if setting.key.startswith("dictation.") else "voice"
        pages[page].append(setting)
    return pages


def shortcut_choices() -> list[tuple[str, str, str, bool]]:
    """(combinaison, libellé, note, libre) pour chaque proposition."""
    choices: list[tuple[str, str, str, bool]] = []
    for binding, label, note in shortcuts.SUGGESTIONS:
        choices.append((binding, label, note, not shortcuts.conflicts(binding)))
    return choices


def pretty(binding: str) -> str:
    """« <Super>F9 » → « Super + F9 »."""
    return (
        binding.replace("<Super>", "Super + ")
        .replace("<Control>", "Ctrl + ")
        .replace("<Alt>", "Alt + ")
        .replace("<Shift>", "Maj + ")
        or "aucune"
    )


# --- fenêtre ---------------------------------------------------------------
class PlumeWindow(Adw.ApplicationWindow):
    """Réglages et outils de Plume."""

    def __init__(self, application: Any = None) -> None:
        super().__init__(
            application=application,
            title="Plume",
            default_width=760,
            default_height=720,
        )
        self.config = load_config()
        self._rows: dict[str, Gtk.Widget] = {}
        self._banner: Adw.Banner | None = None

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(title="Plume", subtitle=f"Dictée vocale locale — {__version__}")
        )
        dictate_button = Gtk.Button(label="Dicter maintenant")
        dictate_button.add_css_class("suggested-action")
        dictate_button.connect("clicked", self._on_dictate)
        header.pack_start(dictate_button)
        toolbar.add_top_bar(header)

        self.toast_overlay = Adw.ToastOverlay()
        self.stack = Adw.ViewStack()
        for code, title, builder in (
            ("dictation", "Dictée", self._settings_page),
            ("voice", "Voix", self._settings_page),
            ("shortcut", "Raccourci", None),
            ("state", "État", None),
        ):
            child = builder(code) if builder else getattr(self, f"_{code}_page")()
            self.stack.add_titled(child, code, title)
            # L'icône se pose sur la page, pas sur la pile (GTK 4.10).
            page = self.stack.get_page(child)
            if page is not None and code in ICONS:
                page.set_icon_name(ICONS[code])
        header.pack_end(Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE))

        self.toast_overlay.set_child(self.stack)
        toolbar.set_content(self.toast_overlay)
        self.set_content(toolbar)
        self._refresh_state()

    # --- utilitaires ------------------------------------------------------
    def _toast(self, message: str) -> None:
        if len(message) > 180:
            message = message[:177] + "…"
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _settings_page(self, code: str) -> Gtk.Widget:
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Dictée" if code == "dictation" else "Voix",
            description=(
                "Le texte est écrit dans la fenêtre active puis prononcé."
                if code == "dictation"
                else "Annonces et lecture à voix haute (speech-dispatcher, local)."
            ),
        )
        for setting in split_settings()[code]:
            row = self._row(setting)
            group.add(row)
            self._rows[setting.key] = row
        page.add(group)
        if code == "voice":
            page.add(self._tools_group())
        if code == "dictation":
            page.add(self._undo_group())
            page.add(self._dictionary_group())
            page.add(self._cloud_group())
        return page

    def _undo_group(self) -> Adw.PreferencesGroup:
        """Retirer la dernière dictée, sans passer par le clavier."""
        from . import undo as undo_module

        group = Adw.PreferencesGroup(
            title="Dernière dictée",
            description=(
                "Retire le texte de la dernière dictée, dans la fenêtre où il a été "
                "écrit. Possible pendant quelques minutes seulement."
            ),
        )
        ok, detail, payload = undo_module.check()
        preview = str((payload or {}).get("text") or "")
        if len(preview) > 90:
            preview = preview[:90] + "…"
        self._undo_row = Adw.ActionRow(
            title="Annuler la dernière dictée",
            subtitle=preview if ok else detail,
        )
        button = Gtk.Button(label="Annuler")
        button.add_css_class("flat")
        button.set_sensitive(ok)
        button.connect("clicked", self._on_undo_clicked)
        self._undo_row.add_suffix(button)
        group.add(self._undo_row)
        return group

    def _on_undo_clicked(self, _button: Any) -> None:
        from . import undo as undo_module

        ok, detail, payload = undo_module.check()
        if not ok or payload is None:
            self._refresh_undo(detail, enabled=False)
            self._toast(detail, error=True)
            return

        def confirmed() -> None:
            done, message = undo_module.apply(self.config)
            self._refresh_undo("" if done else message, enabled=not done)
            self._toast(message, error=not done)

        dialog = Adw.AlertDialog(
            heading="Retirer la dernière dictée ?",
            body=f"{payload['chars']} caractères seront effacés dans la fenêtre active.",
        )
        dialog.add_response("cancel", "Garder")
        dialog.add_response("undo", "Retirer")
        dialog.set_response_appearance("undo", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, response: confirmed() if response == "undo" else None)
        dialog.present(self)

    def _refresh_undo(self, detail: str, enabled: bool) -> None:
        row = getattr(self, "_undo_row", None)
        if row is None:
            return
        row.set_subtitle(detail or "aucune dictée récente")
        row.set_sensitive(enabled)

    def _dictionary_group(self) -> Adw.PreferencesGroup:
        """Corrections personnelles : mots mal entendus par la reconnaissance."""
        from . import dictionary

        group = Adw.PreferencesGroup(
            title="Dictionnaire personnel",
            description=(
                "Corrige les mots que la dictée entend mal : prénoms, noms de "
                "logiciels, jargon. Mot entier, majuscules ignorées."
            ),
        )
        rules = dictionary.entries()
        for heard, written in rules:
            row = Adw.ActionRow(title=written, subtitle=f"entendu : {heard}")
            button = Gtk.Button(label="Retirer")
            button.add_css_class("flat")
            button.connect("clicked", self._on_dictionary_remove, heard)
            row.add_suffix(button)
            group.add(row)

        self._dict_heard = Adw.EntryRow(title="Entendu (ex. drif)")
        self._dict_written = Adw.EntryRow(title="Écrit (ex. Drift)")
        add_row = Adw.ActionRow(title="Ajouter une correction")
        add_button = Gtk.Button(label="Ajouter")
        add_button.add_css_class("suggested-action")
        add_button.connect("clicked", self._on_dictionary_add)
        add_row.add_suffix(add_button)
        group.add(self._dict_heard)
        group.add(self._dict_written)
        group.add(add_row)
        if not rules:
            group.set_description(
                "Corrige les mots que la dictée entend mal : prénoms, noms de logiciels, "
                "jargon. Aucune règle pour l'instant."
            )
        return group

    def _on_dictionary_add(self, _button: Any) -> None:
        from . import dictionary

        heard = self._dict_heard.get_text()
        written = self._dict_written.get_text()
        ok, detail = dictionary.add(heard, written)
        self._toast(detail, error=not ok)
        if ok:
            self._dict_heard.set_text("")
            self._dict_written.set_text("")
            self._rebuild_dictionary()

    def _on_dictionary_remove(self, _button: Any, heard: str) -> None:
        from . import dictionary

        ok, detail = dictionary.remove(heard)
        self._toast(detail, error=not ok)
        if ok:
            self._rebuild_dictionary()

    def _rebuild_dictionary(self) -> None:
        """Reconstruit la page Dictée pour refléter les règles enregistrées."""
        stack = getattr(self, "stack", None)
        if stack is None:
            return
        child = stack.get_child_by_name("dictation")
        if child is None:
            return
        new_page = self._settings_page("dictation")
        stack.remove(child)
        stack.add_titled(new_page, "dictation", "Dictée")
        page = stack.get_page(new_page)
        if page is not None:
            page.set_icon_name(ICONS["dictation"])

    def _cloud_group(self) -> Adw.PreferencesGroup:
        """Clés des services en ligne : rien n'est utilisé sans elles."""
        from . import cloud

        group = Adw.PreferencesGroup(
            title="Services en ligne (facultatif)",
            description=(
                "Plume fonctionne sans réseau. Une clé n'est utile que pour le moteur "
                "Mistral (l'audio part alors chez Mistral) ou la relecture du texte."
            ),
        )
        for provider in cloud.PROVIDERS:
            ok, detail = cloud.available(provider)
            row = Adw.ActionRow(title=f"Clé {provider}", subtitle=("prête — " if ok else "absente — ") + detail)
            forget = Gtk.Button(label="Oublier")
            forget.add_css_class("flat")
            forget.connect("clicked", self._on_key_forget, provider)
            row.add_suffix(forget)
            group.add(row)

            entry_class = getattr(Adw, "PasswordEntryRow", Adw.EntryRow)
            entry = entry_class(title=f"Enregistrer une clé {provider}")
            entry.set_show_apply_button(True) if hasattr(entry, "set_show_apply_button") else None
            entry.connect("apply", self._on_key_apply, provider, entry)
            group.add(entry)
        return group

    def _on_key_apply(self, entry: Any, provider: str) -> None:
        from . import cloud

        ok, detail = cloud.store_key(provider, entry.get_text())
        entry.set_text("")
        self._toast(detail, error=not ok)
        if ok:
            self._rebuild_dictionary()

    def _on_key_forget(self, _button: Any, provider: str) -> None:
        from . import cloud

        ok, detail = cloud.forget_key(provider)
        self._toast(detail, error=not ok)
        if ok:
            self._rebuild_dictionary()

    def _row(self, setting: settings_module.Setting) -> Gtk.Widget:
        """Construit la ligne correspondant au type du réglage."""
        current = self.config.get(setting.key, setting.default)
        if setting.kind == settings_module.BOOL:
            row = Adw.SwitchRow(title=setting.label, subtitle=setting.help)
            row.set_active(bool(current))
            row.connect("notify::active", self._on_bool, setting)
            return row
        if setting.kind == settings_module.FLOAT:
            row = Adw.SpinRow.new_with_range(
                setting.minimum or 0, setting.maximum or 10, setting.step or 0.1
            )
            row.set_title(setting.label)
            if setting.help:
                row.set_subtitle(setting.help)
            row.set_digits(1)
            row.set_value(float(current or 0))
            row.connect("notify::value", self._on_number, setting)
            return row
        if setting.kind == settings_module.INT:
            row = Adw.SpinRow.new_with_range(
                setting.minimum or 0, setting.maximum or 600, 1
            )
            row.set_title(setting.label)
            if setting.help:
                row.set_subtitle(setting.help)
            row.set_value(int(current or 0))
            row.connect("notify::value", self._on_number, setting)
            return row
        if setting.kind == settings_module.CHOICE and setting.choices:
            names = [choice for choice in setting.choices]
            row = Adw.ComboRow(title=setting.label, model=Gtk.StringList.new(names))
            if str(current) in names:
                row.set_selected(names.index(str(current)))
            row.connect("notify::selected", self._on_choice, setting)
            return row
        row = Adw.ActionRow(title=setting.label, subtitle=str(current))
        return row

    # --- enregistrement ---------------------------------------------------
    def _save(self, setting: settings_module.Setting, value: Any, widget: Gtk.Widget) -> None:
        modified, errors, path = settings_module.apply({setting.key: value}, self.config)
        if errors:
            self._toast(" ; ".join(errors))
            self._revert(setting, widget)
            return
        if not modified:
            return
        self.config = load_config()
        self._toast(f"{setting.label} : enregistré")
        if setting.key.startswith(("voice.", "dictation.")):
            self._refresh_state()
        if path is not None:
            self._rows.get("__path__", None)

    def _revert(self, setting: settings_module.Setting, widget: Gtk.Widget) -> None:
        current = load_config().get(setting.key, setting.default)
        try:
            if isinstance(widget, Adw.SwitchRow):
                widget.handler_block_by_func(self._on_bool)
                widget.set_active(bool(current))
                widget.handler_unblock_by_func(self._on_bool)
            elif isinstance(widget, Adw.SpinRow):
                widget.set_value(float(current or 0))
            elif isinstance(widget, Adw.ComboRow):
                names = list(widget.get_model())
                if str(current) in [item.get_string() for item in names]:
                    widget.set_selected([item.get_string() for item in names].index(str(current)))
        except Exception:  # noqa: BLE001 - jamais bloquant
            pass

    def _on_bool(self, row: Adw.SwitchRow, _param: Any, setting: settings_module.Setting) -> None:
        self._save(setting, "true" if row.get_active() else "false", row)

    def _on_number(self, row: Adw.SpinRow, _param: Any, setting: settings_module.Setting) -> None:
        value = row.get_value()
        self._save(setting, value if setting.kind == settings_module.FLOAT else int(value), row)

    def _on_choice(self, row: Adw.ComboRow, _param: Any, setting: settings_module.Setting) -> None:
        index = int(row.get_selected())
        if 0 <= index < len(setting.choices):
            self._save(setting, setting.choices[index], row)

    # --- outils -----------------------------------------------------------
    def _tools_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title="Outils", description="Vérifications immédiates, sans rien modifier."
        )
        test_voice = Adw.ActionRow(
            title="Tester la voix",
            subtitle="Prononce une phrase avec la voix et le volume configurés",
        )
        button = Gtk.Button(label="Tester")
        button.add_css_class("flat")
        button.connect("clicked", self._on_test_voice, test_voice)
        test_voice.add_suffix(button)
        group.add(test_voice)

        test_typing = Adw.ActionRow(
            title="Tester l'écriture au clavier",
            subtitle="Après 3 secondes, écrit « test éàç 123 » dans la fenêtre active",
        )
        typing_button = Gtk.Button(label="Lancer")
        typing_button.add_css_class("flat")
        typing_button.connect("clicked", self._on_test_typing, test_typing)
        test_typing.add_suffix(typing_button)
        group.add(test_typing)

        folder = Adw.ActionRow(
            title="Dossier de Plume",
            subtitle=str(paths.data_dir()),
        )
        open_button = Gtk.Button(label="Ouvrir")
        open_button.add_css_class("flat")
        open_button.connect("clicked", self._on_open_folder, folder)
        folder.add_suffix(open_button)
        group.add(folder)
        return group

    def _on_test_voice(self, _button: Any, row: Adw.ActionRow) -> None:
        ok, detail = speak_text("Bonjour, je suis Plume. La dictée est prête.", self.config)
        row.set_subtitle(detail if ok else f"Échec : {detail}")
        self._refresh_state()

    def _on_test_typing(self, button: Any, row: Adw.ActionRow) -> None:
        available, detail = injection.available()
        if not available:
            row.set_subtitle(detail)
            return
        row.set_subtitle("Cliquez maintenant dans la fenêtre cible…")
        button.set_sensitive(False)

        def worker() -> None:
            import time

            time.sleep(3.0)
            ok, message = injection.type_text("test éàç 123")
            GLib.idle_add(self._typing_done, row, button, ok, message)

        threading.Thread(target=worker, daemon=True).start()

    def _typing_done(self, row: Adw.ActionRow, button: Any, ok: bool, message: str) -> bool:
        row.set_subtitle(message if ok else f"Échec : {message}")
        button.set_sensitive(True)
        return False

    def _on_open_folder(self, _button: Any, row: Adw.ActionRow) -> None:
        target = str(paths.data_dir())
        try:
            subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            row.set_subtitle(target)
        except OSError as error:
            row.set_subtitle(f"Impossible d'ouvrir : {error}")

    def _on_dictate(self, _button: Any) -> None:
        """Lance une dictée dans un processus séparé (la fenêtre garde son focus)."""
        script = Path(__file__).resolve().parent.parent / "bin" / "plume"
        try:
            subprocess.Popen(
                [str(script), "dictate"] if script.exists() else ["plume", "dictate"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._toast("Dictée lancée : parlez, l'écoute s'arrête au silence.")
        except OSError as error:
            self._toast(f"Lancement impossible : {error}")

    # --- raccourci --------------------------------------------------------
    def _shortcut_page(self) -> Gtk.Widget:
        from . import shortcuts as shortcuts_module

        page = Adw.PreferencesPage()
        current = shortcuts_module.state()
        group = Adw.PreferencesGroup(
            title="Raccourci de dictée",
            description="GNOME n'accepte qu'une combinaison réellement libre.",
        )
        self._shortcut_row = Adw.ActionRow(
            title="Combinaison actuelle",
            subtitle=(
                f"{pretty(current.binding)} → {current.command}"
                if current.installed
                else "aucune : choisissez une combinaison ci-dessous"
            ),
        )
        self._shortcut_row.add_prefix(Gtk.Image.new_from_icon_name(ICONS["shortcut"]))
        group.add(self._shortcut_row)

        choices = shortcut_choices()
        self._bindings = [binding for binding, _label, _note, _free in choices]
        labels = [
            f"{label} — {'libre' if free else 'déjà pris'}"
            + (f" ({note})" if note else "")
            for _binding, label, note, free in choices
        ]
        self._shortcut_combo = Adw.ComboRow(
            title="Combinaisons proposées", model=Gtk.StringList.new(labels)
        )
        if current.installed and current.binding in self._bindings:
            self._shortcut_combo.set_selected(self._bindings.index(current.binding))
        self._shortcut_combo.connect("notify::selected", self._on_shortcut_chosen)
        group.add(self._shortcut_combo)

        entry = Adw.EntryRow(title="Autre combinaison (ex. Super + H, Ctrl+Alt+D)")
        apply_button = Gtk.Button(label="Appliquer")
        apply_button.add_css_class("flat")
        apply_button.connect("clicked", self._on_shortcut_custom, entry)
        entry.add_suffix(apply_button)
        group.add(entry)
        page.add(group)

        diagnostics = Adw.PreferencesGroup(
            title="Diagnostic",
            description="Ce que GNOME répond vraiment quand on lui demande la capture.",
        )
        self._diagnostic_row = Adw.ActionRow(title="Vérifier la capture", subtitle="—")
        check = Gtk.Button(label="Vérifier")
        check.add_css_class("flat")
        check.connect("clicked", self._on_diagnose, self._diagnostic_row)
        self._diagnostic_row.add_suffix(check)
        diagnostics.add(self._diagnostic_row)
        page.add(diagnostics)
        return page

    def _on_shortcut_chosen(self, row: Adw.ComboRow, _param: Any) -> None:
        index = int(row.get_selected())
        if 0 <= index < len(getattr(self, "_bindings", [])):
            self._install_shortcut(self._bindings[index])

    def _on_shortcut_custom(self, _button: Any, entry: Adw.EntryRow) -> None:
        text = entry.get_text().strip()
        if not text:
            self._toast("Saisissez une combinaison, par exemple Super + H")
            return
        self._install_shortcut(text)

    def _install_shortcut(self, binding: str) -> None:
        cleaned, error = shortcuts.validate_binding(binding)
        if error:
            self._toast(f"Combinaison refusée : {error}")
            return
        self._toast(f"Installation de {pretty(cleaned)}… (vérification de la capture)")

        def worker() -> None:
            ok, detail = shortcuts.apply_binding(cleaned)
            GLib.idle_add(self._shortcut_done, ok, detail)

        threading.Thread(target=worker, daemon=True).start()

    def _shortcut_done(self, ok: bool, detail: str) -> bool:
        self._toast(detail)
        current = shortcuts.state()
        self._shortcut_row.set_subtitle(
            f"{pretty(current.binding)} → {current.command}" if current.installed else detail
        )
        return False

    def _on_diagnose(self, _button: Any, row: Adw.ActionRow) -> None:
        lines = shortcuts.diagnose()
        self._diagnostic_row.set_subtitle(" · ".join(lines[:4]))
        self._toast("Diagnostic du raccourci enregistré")

    # --- état -------------------------------------------------------------
    def _state_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="État de Plume", description="Ce qui est prêt, ce qui manque."
        )
        self._state_rows: dict[str, Adw.ActionRow] = {}
        for key, title in (
            ("engine", "Reconnaissance vocale"),
            ("typing", "Écriture AT-SPI"),
            ("keyboard", "Frappes clavier (ydotool)"),
            ("portal", "Portail XDG (Flatpak, Wayland)"),
            ("voice", "Voix (speech-dispatcher)"),
            ("shortcut", "Raccourci"),
        ):
            row = Adw.ActionRow(title=title, subtitle="…")
            self._state_rows[key] = row
            group.add(row)
        page.add(group)

        portal_group = Adw.PreferencesGroup(
            title="Portail XDG",
            description=(
                "Le portail permet d'écrire sans accès à /dev/uinput : indispensable dans un "
                "Flatpak. GNOME demande l'autorisation une seule fois, puis la mémorise."
            ),
        )
        self._portal_row = Adw.ActionRow(title="Autorisation", subtitle="…")
        authorize = Gtk.Button(label="Autoriser")
        authorize.add_css_class("flat")
        authorize.connect("clicked", self._on_portal_authorize)
        self._portal_row.add_suffix(authorize)
        forget = Gtk.Button(label="Oublier")
        forget.add_css_class("flat")
        forget.connect("clicked", self._on_portal_forget)
        self._portal_row.add_suffix(forget)
        portal_group.add(self._portal_row)
        page.add(portal_group)

        refresh_group = Adw.PreferencesGroup()
        refresh_row = Adw.ActionRow(title="Rafraîchir", subtitle="Relit micro, moteur et permissions")
        refresh = Gtk.Button(label="Rafraîchir")
        refresh.add_css_class("flat")
        refresh.connect("clicked", lambda _b: self._refresh_state(toast=True))
        refresh_row.add_suffix(refresh)
        refresh_group.add(refresh_row)
        page.add(refresh_group)
        return page

    def _refresh_state(self, toast: bool = False) -> None:
        state = describe_state(self.config)
        rows = getattr(self, "_state_rows", {})
        if not rows:
            return
        engines = ", ".join(state["engines"]) or "aucun moteur"
        rows["engine"].set_subtitle(
            f"{engines} — capture {state['capture'] or 'aucune'}"
            + (" — prêt" if state["ready"] else "")
        )
        ready, detail = environment_ok()
        rows["typing"].set_subtitle(("oui — " if ready else "non — ") + detail)
        available, inject_detail = injection.available()
        rows["keyboard"].set_subtitle(("oui — " if available else "non — ") + inject_detail)
        speaker = build_speaker(self.config)
        rows["voice"].set_subtitle(
            f"{'disponible' if speaker.available else 'indisponible'} — langue {speaker.language}"
        )
        current = shortcuts.state()
        rows["shortcut"].set_subtitle(
            f"{pretty(current.binding)}" if current.installed else "aucun raccourci installé"
        )
        try:
            from . import portal

            info = portal.describe()
            ok = info["available"]
            rows["portal"].set_subtitle(
                ("oui — " if ok else "non — ")
                + info["detail"]
                + (" · autorisation mémorisée" if info["token"] else " · autorisation absente")
            )
            if hasattr(self, "_portal_row"):
                self._portal_row.set_subtitle(
                    "mémorisée : aucune fenêtre au prochain usage"
                    if info["token"]
                    else "aucune : le prochain essai demandera l'autorisation"
                )
        except Exception as error:  # noqa: BLE001 - l'état ne doit jamais casser la fenêtre
            rows["portal"].set_subtitle(f"indisponible — {error}")
        if toast:
            self._toast("État actualisé")

    def _on_portal_authorize(self, _button: Any) -> None:
        """Demande l'autorisation ; l'écriture est déjà passée dans un thread."""
        from . import portal

        self._toast("Autorisez le clavier dans la fenêtre du portail…")

        def work() -> None:
            ok, detail = portal.authorize()
            GLib.idle_add(finish, ok, detail)

        def finish(ok: bool, detail: str) -> bool:
            self._refresh_state()
            self._toast(detail, error=not ok)
            return False

        threading.Thread(target=work, daemon=True).start()

    def _on_portal_forget(self, _button: Any) -> None:
        from . import portal

        self._refresh_state()
        self._toast("Autorisation oubliée" if portal.forget_token() else "Aucune autorisation à oublier")


class PlumeApplication(Adw.Application):
    """Application Adw : une fenêtre, instance unique."""

    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=0)
        self.window: PlumeWindow | None = None

    def do_activate(self) -> None:  # noqa: N802 - nom imposé par GObject
        if self.window is None:
            self.window = PlumeWindow(application=self)
        self.window.present()


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée de l'interface graphique."""
    os.environ.setdefault("GDK_BACKEND", "wayland,x11")
    app = PlumeApplication()
    return app.run(argv if argv is not None else [os.path.basename(__file__)])
