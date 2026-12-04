"""Tests de Plume : dictée locale, écriture et parole.

Aucun privilège, aucun réseau, aucun micro : tout est simulé sauf la lecture de
la disposition clavier, qui est réelle quand X est disponible.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from plume import paths  # noqa: E402
from plume.config import FALLBACK, Config, _deep_merge, load_config  # noqa: E402


class OverlayBubbleTests(unittest.TestCase):
    """Bulle flottante XWayland : visible même quand les notifications sont muettes."""

    def test_overlay_is_used_when_available(self) -> None:
        from plume.hud import Hud, OverlayBubble

        process = mock.Mock()
        process.poll.return_value = None
        process.stdin = mock.Mock()
        with mock.patch("plume.hud.overlay_supported", return_value=True), mock.patch(
            "plume.hud.subprocess.Popen", return_value=process
        ) as popen:
            bubble = Hud(overlay=True).show("🎤 Dictée", "Parlez", timeout_ms=4000)
        self.assertIsInstance(bubble, OverlayBubble)
        command = popen.call_args[0][0]
        self.assertIn("plume.bubble_overlay", command)
        self.assertEqual(popen.call_args[1]["env"]["GDK_BACKEND"], "x11")
        payload = process.stdin.write.call_args[0][0]
        self.assertIn("Dictée", payload)
        self.assertIn("4000", payload)

    def test_overlay_failure_falls_back_to_notification(self) -> None:
        from plume.hud import Bubble, Hud

        with mock.patch("plume.hud.overlay_supported", return_value=True), mock.patch(
            "plume.hud.subprocess.Popen", side_effect=OSError("absent")
        ), mock.patch("plume.hud.run", return_value=mock.Mock(returncode=0, stdout="11", stderr="")):
            bubble = Hud(overlay=True).show("t", "c")
        self.assertIsInstance(bubble, Bubble)
        self.assertEqual(bubble.identifier, 11)

    def test_describe_explains_invisible_notifications(self) -> None:
        from plume import hud

        with mock.patch.object(hud, "overlay_supported", return_value=False), mock.patch.object(
            hud, "banners_enabled", return_value=False
        ), mock.patch.object(hud.shutil, "which", return_value="/usr/bin/notify-send"):
            state = hud.describe(None)
        self.assertIn("invisible", str(state["mode"]))

    def test_describe_prefers_overlay(self) -> None:
        from plume import hud

        with mock.patch.object(hud, "overlay_supported", return_value=True):
            state = hud.describe(None)
        self.assertIn("fenêtre flottante", str(state["mode"]))


class HudTests(unittest.TestCase):
    """Bulle d'état : notification remplaçable, jamais bloquante."""

    def test_show_returns_identifier(self) -> None:
        from plume.hud import Hud

        with mock.patch.object(Hud, "_available", True), mock.patch(
            "plume.hud.run", return_value=mock.Mock(returncode=0, stdout="42\n", stderr="")
        ) as runner:
            bubble = Hud().show("🎤 Dictée", "Parlez", timeout_ms=5000)
        self.assertEqual(bubble.identifier, 42)
        self.assertTrue(bubble.visible)
        command = runner.call_args[0][0]
        self.assertIn("--print-id", command)
        self.assertIn("--transient", command)
        self.assertIn("5000", command)

    def test_update_replaces_same_notification(self) -> None:
        from plume.hud import Hud

        with mock.patch.object(Hud, "_available", True), mock.patch(
            "plume.hud.run", return_value=mock.Mock(returncode=0, stdout="7", stderr="")
        ) as runner:
            hud = Hud()
            bubble = hud.show("t", "corps")
            bubble.update("nouveau corps")
        command = runner.call_args[0][0]
        self.assertIn("--replace-id", command)
        self.assertIn("7", command)

    def test_close_uses_gdbus(self) -> None:
        from plume.hud import Hud

        with mock.patch.object(Hud, "_available", True), mock.patch(
            "plume.hud.run", return_value=mock.Mock(returncode=0, stdout="9", stderr="")
        ) as runner:
            bubble = Hud().show("t", "c")
            bubble.close()
        last = runner.call_args[0][0]
        self.assertTrue(any("CloseNotification" in part for part in last))
        self.assertEqual(last[-1], "9")
        self.assertIsNone(bubble.identifier)

    def test_disabled_hud_does_nothing(self) -> None:
        from plume.hud import Hud

        with mock.patch("plume.hud.run") as runner:
            bubble = Hud(enabled=False).show("t", "c")
            self.assertFalse(bubble.update("x"))
            self.assertFalse(bubble.close())
        runner.assert_not_called()

    def test_invalid_identifier_is_ignored(self) -> None:
        from plume.hud import Hud

        with mock.patch.object(Hud, "_available", True), mock.patch(
            "plume.hud.run", return_value=mock.Mock(returncode=0, stdout="pas un nombre", stderr="")
        ):
            bubble = Hud().show("t", "c")
        self.assertIsNone(bubble.identifier)
        self.assertFalse(bubble.visible)

    def test_build_hud_reads_configuration(self) -> None:
        from plume.hud import build_hud

        config = Config(data=_deep_merge(FALLBACK, {"dictation": {"bubble": False}}))
        self.assertFalse(build_hud(config).enabled)
        config.set("dictation.bubble", True)
        self.assertTrue(build_hud(config).enabled)


class TypingTests(unittest.TestCase):
    """Écriture dans le champ actif : ciblage strict, aucun repli hasardeux."""

    class _FakeState:
        def __init__(self, focused: bool) -> None:
            self.focused = focused

        def contains(self, _state) -> bool:
            return self.focused

    class _FakeNode:
        def __init__(self, editable: bool, focused: bool, role: str = "text") -> None:
            self._editable = editable
            self._state = TypingTests._FakeState(focused)
            self._role = role
            self.inserted: list[str] = []

        def get_editable_text_iface(self):
            return self if self._editable else None

        def get_state_set(self):
            return self._state

        def get_role_name(self):
            return self._role

        def get_name(self):
            return self._role

        def get_child_count(self):
            return 0

        def get_child_at_index(self, _index):
            return None

        def get_text_iface(self):
            return None

        def insert_text(self, _position, text, _length):
            self.inserted.append(text)
            return True

    def test_disabled_accessibility_refuses(self) -> None:
        from plume import typing

        with mock.patch.object(typing, "accessibility_active", return_value=False):
            target, node = typing.find_target()
        self.assertFalse(target.found)
        self.assertIsNone(node)
        self.assertIn("accessibilité", target.detail)

    def test_plume_window_is_refused(self) -> None:
        from plume import typing

        frame = self._FakeNode(editable=True, focused=True)
        with mock.patch.object(typing, "accessibility_active", return_value=True), mock.patch.object(
            typing, "_active_frame", return_value=(frame, "Plume", "Plume")
        ):
            target, node = typing.find_target()
        self.assertFalse(target.found)
        self.assertIn("refusée", target.detail)

    def test_field_without_focus_is_ignored(self) -> None:
        from plume import typing

        frame = self._FakeNode(editable=True, focused=False)
        with mock.patch.object(typing, "accessibility_active", return_value=True), mock.patch.object(
            typing, "_active_frame", return_value=(frame, "Editeur", "document")
        ):
            target, node = typing.find_target()
        self.assertFalse(target.found)
        self.assertIn("focus", target.detail)

    def test_focused_field_receives_text(self) -> None:
        from plume import typing

        frame = self._FakeNode(editable=True, focused=True)
        with mock.patch.object(typing, "accessibility_active", return_value=True), mock.patch.object(
            typing, "_active_frame", return_value=(frame, "Editeur", "document")
        ):
            target, node = typing.find_target()
            self.assertTrue(target.found, target.detail)
            ok, detail = typing.insert_text("Bonjour")
        self.assertTrue(ok, detail)
        self.assertEqual(frame.inserted, ["Bonjour"])

    def test_empty_text_is_refused(self) -> None:
        from plume import typing

        ok, detail = typing.insert_text("   ")
        self.assertFalse(ok)
        self.assertIn("vide", detail)


class TranscriptTests(unittest.TestCase):
    def test_capitalise_et_point_final(self) -> None:
        from plume.dictation import clean_transcript

        self.assertEqual(clean_transcript("  bonjour   le monde "), "Bonjour le monde.")
        self.assertEqual(clean_transcript("déjà ponctué."), "Déjà ponctué.")

    def test_ponctuation_dictee_devient_des_signes(self) -> None:
        from plume.dictation import clean_transcript

        self.assertEqual(
            clean_transcript("bonjour virgule comment vas-tu point d interrogation"),
            "Bonjour, comment vas-tu\u00a0?",
        )
        self.assertEqual(clean_transcript("c'est fini point"), "C'est fini.")
        self.assertEqual(
            clean_transcript("attention deux points danger"), "Attention\u00a0: danger."
        )

    def test_ponctuation_dictee_epargne_les_expressions(self) -> None:
        from plume.dictation import clean_transcript

        self.assertEqual(clean_transcript("c'est un point de vue"), "C'est un point de vue.")
        self.assertEqual(clean_transcript("il reste un point à voir"), "Il reste un point à voir.")

    def test_ponctuation_dictee_desactivable(self) -> None:
        from plume.dictation import clean_transcript

        self.assertEqual(
            clean_transcript("bonjour virgule", spoken_punctuation=False), "Bonjour virgule."
        )

    def test_ponctuation_desactivable(self) -> None:
        from plume.dictation import clean_transcript

        self.assertEqual(clean_transcript("bonjour", punctuate=False), "bonjour")
        self.assertEqual(clean_transcript("   "), "")


class VoiceTests(unittest.TestCase):
    def setUp(self) -> None:
        from plume.notifications.voice import Speaker

        # Aucun fichier d'état réel ne doit influencer les tests.
        state = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        for name, target in (("voice_flag_enabled", "VOICE_ENABLED"), ("voice_flag_disabled", "VOICE_DISABLED")):
            patcher = mock.patch(f"plume.notifications.voice.{name}", return_value=state / target)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.speaker = Speaker(enabled=True, min_severity="critical", cooldown_seconds=0.0)
        self.speaker._available = True

    def test_disabled_speaker_never_calls_spd_say(self) -> None:
        self.speaker.enabled = False
        with mock.patch("plume.notifications.voice.run", return_value=mock.Mock(returncode=0)) as runner:
            self.assertFalse(self.speaker.announce("Alerte critique", "critical"))
            runner.assert_not_called()

    def test_severity_threshold_is_respected(self) -> None:
        with mock.patch("plume.notifications.voice.run", return_value=mock.Mock(returncode=0)) as runner:
            self.assertFalse(self.speaker.announce("Simple avertissement", "warning"))
            runner.assert_not_called()
            self.assertTrue(self.speaker.announce("Mémoire critique", "critical"))
            runner.assert_called_once()

    def test_cooldown_prevents_repetition(self) -> None:
        self.speaker.cooldown_seconds = 600.0
        with mock.patch("plume.notifications.voice.run", return_value=mock.Mock(returncode=0)):
            self.assertTrue(self.speaker.announce("Mémoire critique", "critical"))
            self.assertFalse(self.speaker.announce("Mémoire critique encore", "critical"))

    def test_hourly_quota(self) -> None:
        self.speaker.max_per_hour = 2
        with mock.patch("plume.notifications.voice.run", return_value=mock.Mock(returncode=0)):
            self.assertTrue(self.speaker.announce("A", "critical"))
            self.speaker._last_spoken = 0.0
            self.assertTrue(self.speaker.announce("B", "critical"))
            self.speaker._last_spoken = 0.0
            self.assertFalse(self.speaker.announce("C", "critical"))

    def test_sanitisation_removes_sensitive_and_unpronounceable_parts(self) -> None:
        text = "Voir https://exemple.fr/login et /home/florian/secret — moi@exemple.fr ⛔ 96 % de 1500 Mio"
        cleaned = self.speaker.sanitize(text)
        self.assertNotIn("http", cleaned)
        self.assertNotIn("florian", cleaned)
        self.assertNotIn("moi@exemple.fr", cleaned)
        self.assertNotIn("⛔", cleaned)
        self.assertIn("pour cent", cleaned)
        self.assertIn("mégaoctets", cleaned)

    def test_compose_is_short_and_pronounceable(self) -> None:
        long_message = "Mémoire critique. " + "Détail inutile. " * 40
        text = self.speaker.compose(long_message, title="Mémoire sous tension")
        self.assertLessEqual(len(text), 200)
        self.assertTrue(text.startswith("Mémoire sous tension"))
        self.assertTrue(text.endswith("."))

    def test_flags_override_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            enabled_flag = state / "VOICE_ENABLED"
            disabled_flag = state / "VOICE_DISABLED"
            with mock.patch("plume.notifications.voice.voice_flag_enabled", return_value=enabled_flag), mock.patch(
                "plume.notifications.voice.voice_flag_disabled", return_value=disabled_flag
            ):
                self.speaker.enabled = False
                self.assertFalse(self.speaker.active)
                enabled_flag.write_text("on", encoding="utf-8")
                self.assertTrue(self.speaker.active)
                disabled_flag.write_text("off", encoding="utf-8")
                self.assertFalse(self.speaker.active, "la coupure doit être prioritaire")

    def test_speaker_reads_configuration(self) -> None:
        from plume.notifications import build_speaker

        config = Config(data=_deep_merge(FALLBACK, {"voice": {"enabled": True, "min_severity": "warning"}}))
        speaker = build_speaker(config)
        self.assertTrue(speaker.enabled)
        self.assertEqual(speaker.min_severity, "warning")


class KeymapTests(unittest.TestCase):
    """Disposition réelle traduite pour `ydotool type` (table américaine)."""

    def setUp(self) -> None:
        from plume import keymap

        self.keymap = keymap
        self.layout = keymap.Layout(
            chars={
                "a": (16, 0),   # touche « q » américaine
                "b": (48, 0),
                "é": (3, 0),    # touche « 2 » américaine
                "A": (16, 1),   # Maj + « q »
                "?": (50, 1),   # Maj + « m » sur un clavier français
                "€": (18, 4),   # AltGr : hors de portée de `ydotool type`
                "B": (48, 1),
                " ": (57, 0),
                ".": (52, 0),
            },
            dead={"dead_circumflex": (26, 0)},
            source="test",
        )

    def test_letter_maps_through_american_table(self) -> None:
        self.assertEqual(self.keymap._token("a", self.layout), "q")
        self.assertEqual(self.keymap._token("b", self.layout), "b")

    def test_accent_maps_to_its_american_key(self) -> None:
        self.assertEqual(self.keymap._token("é", self.layout), "2")

    def test_uppercase_letter_uses_shifted_american_letter(self) -> None:
        self.assertEqual(self.keymap._token("A", self.layout), "Q")

    def test_altgr_character_is_unreachable(self) -> None:
        self.assertIsNone(self.keymap._token("€", self.layout))

    def test_translate_keeps_text_readable(self) -> None:
        with mock.patch("plume.keymap.read_layout", return_value=self.layout):
            texte, missing, _approximated = self.keymap.translate("Bé a…")
        self.assertNotIn("é", texte)          # accent remplacé par sa touche US
        self.assertIn("2", texte)
        self.assertNotIn("…", texte)          # points de suspension remplacés
        self.assertIn("...", texte)
        self.assertEqual(missing, [])

    def test_unknown_character_is_reported(self) -> None:
        with mock.patch("plume.keymap.read_layout", return_value=self.layout):
            _texte, missing, _approx = self.keymap.translate("\U0010FFFD")
        self.assertEqual(len(missing), 1)

    def test_unavailable_without_layout(self) -> None:
        """Sans xmodmap exploitable, la frappe littérale reprend la main."""
        from plume import keymap as keymap_module

        with mock.patch(
            "plume.keymap.run",
            return_value=mock.Mock(returncode=1, stdout="", stderr="xmodmap: not found"),
        ):
            keymap_module.read_layout(refresh=True)
            ok, detail = keymap_module.available()
        self.assertFalse(ok)
        self.assertIn("illisible", detail)
        keymap_module.read_layout(refresh=True)


class OwnWindowTests(unittest.TestCase):
    """Le titre d'une fenêtre ne fait pas d'elle une fenêtre de Vigie."""

    def test_terminal_is_never_our_window(self) -> None:
        from plume.typing import is_own_window

        self.assertFalse(is_own_window("gnome-terminal-server", ">> Vigie system monitor"))
        self.assertFalse(is_own_window("org.gnome.Console", "Plume"))
        self.assertFalse(is_own_window("Alacritty", "plume"))

    def test_browser_tab_title_is_not_our_window(self) -> None:
        from plume.typing import is_own_window

        self.assertFalse(is_own_window("firefox", "Vigie - GitHub"))
        self.assertFalse(is_own_window("org.gnome.TextEditor", "plume.md"))

    def test_our_own_app_is_detected(self) -> None:
        from plume.typing import is_own_window

        self.assertTrue(is_own_window("fr.plume.Vigie", "Plume"))
        self.assertTrue(is_own_window("plume", "Préférences"))


class DeliveryTests(unittest.TestCase):
    """Livraison : AT-SPI, puis clavier, puis parole — sans jamais lever."""

    def _config(self, **values):
        class _Config:
            def __init__(self, data):
                self.data = data

            def get(self, key, default=None):
                return self.data.get(key, default)

        return _Config(values)

    def test_writes_then_speaks(self) -> None:
        from plume import delivery

        calls = []

        def fake_write(text, config=None):
            calls.append(("write", text))
            return True, "AT-SPI"

        def fake_speak(text, config=None, **kwargs):
            calls.append(("speak", text))
            return True, "12 caractères lus"

        with mock.patch("plume.delivery.write_text", side_effect=fake_write), mock.patch(
            "plume.notifications.voice.speak_text", side_effect=fake_speak
        ):
            result = delivery.deliver("Bonjour à tous", self._config(**{"dictation.speak_transcript": True}))
        self.assertTrue(result.ok)
        self.assertTrue(result.written and result.spoken)
        self.assertEqual([name for name, _ in calls], ["write", "speak"])

    def test_speech_disabled_by_setting(self) -> None:
        from plume import delivery

        with mock.patch("plume.delivery.write_text", return_value=(True, "AT-SPI")), mock.patch(
            "plume.notifications.voice.speak_text"
        ) as speaker:
            result = delivery.deliver("Bonjour", self._config(**{"dictation.speak_transcript": False}))
        speaker.assert_not_called()
        self.assertFalse(result.spoken)
        self.assertTrue(result.written)

    def test_speaks_even_when_writing_fails(self) -> None:
        """Un éditeur qui refuse le texte ne doit pas rendre la dictée muette."""
        from plume import delivery

        with mock.patch("plume.delivery.write_text", return_value=(False, "champ non modifiable")), mock.patch(
            "plume.notifications.voice.speak_text", return_value=(True, "lu")
        ):
            result = delivery.deliver("Bonjour", self._config(**{"dictation.speak_transcript": True}))
        self.assertFalse(result.written)
        self.assertTrue(result.spoken)
        self.assertIn("champ non modifiable", result.summary())

    def test_empty_text_is_not_sent(self) -> None:
        from plume import delivery

        with mock.patch("plume.delivery.write_text") as writer:
            result = delivery.deliver("   ", self._config())
        writer.assert_not_called()
        self.assertFalse(result.ok)

    def test_write_disabled(self) -> None:
        from plume import delivery

        with mock.patch("plume.delivery.write_text") as writer, mock.patch(
            "plume.notifications.voice.speak_text", return_value=(True, "lu")
        ):
            result = delivery.deliver(
                "Bonjour", self._config(**{"dictation.speak_transcript": True}), write=False
            )
        writer.assert_not_called()
        self.assertIn("écriture désactivée", result.write_detail)
        self.assertTrue(result.spoken)


class InjectionTests(unittest.TestCase):
    """Injection clavier (ydotool) : conditions vérifiées, texte passé par stdin."""

    def test_unavailable_without_ydotool(self) -> None:
        from plume import injection

        with mock.patch("plume.injection.shutil.which", return_value=None):
            ok, detail = injection.available()
        self.assertFalse(ok)
        self.assertIn("ydotool absent", detail)

    def test_unavailable_without_uinput_access(self) -> None:
        from plume import injection

        with mock.patch("plume.injection.shutil.which", return_value="/usr/bin/ydotool"), mock.patch(
            "plume.injection.os.path.exists", return_value=True
        ), mock.patch("plume.injection.os.access", return_value=False):
            ok, detail = injection.available()
        self.assertFalse(ok)
        self.assertIn("/dev/uinput", detail)

    def test_type_text_sends_translated_text_on_stdin(self) -> None:
        """`ydotool type` reçoit le texte traduit par stdin, jamais par le shell."""
        from plume import injection

        with mock.patch("plume.injection.available", return_value=(True, "prêt")), \
             mock.patch("plume.keymap.available", return_value=(True, "disposition lue")), \
             mock.patch(
                 "plume.keymap.translate", return_value=("Bonjour 0 tous", [], ["€"])
             ), \
             mock.patch(
                 "plume.injection.run", return_value=mock.Mock(returncode=0, stdout="", stderr="")
             ) as runner:
            ok, detail = injection.type_text("Bonjour à tous €")
        self.assertTrue(ok, detail)
        command = runner.call_args[0][0]
        self.assertEqual(command[:2], ["ydotool", "type"])
        self.assertIn("--file", command)
        self.assertEqual(runner.call_args.kwargs["input"], "Bonjour 0 tous")
        self.assertIn("approximé", detail)

    def test_type_text_without_layout_sends_raw_text(self) -> None:
        """Sans disposition lisible, le texte part tel quel (table américaine)."""
        from plume import injection

        with mock.patch("plume.injection.available", return_value=(True, "prêt")), \
             mock.patch("plume.keymap.available", return_value=(False, "xmodmap absent")), \
             mock.patch(
                 "plume.injection.run", return_value=mock.Mock(returncode=0, stdout="", stderr="")
             ) as runner:
            ok, detail = injection.type_text("Bonjour")
        self.assertTrue(ok, detail)
        self.assertEqual(runner.call_args[0][0][:2], ["ydotool", "type"])
        self.assertEqual(runner.call_args.kwargs["input"], "Bonjour")

    def test_type_text_reports_failure(self) -> None:
        from plume import injection

        with mock.patch("plume.injection.available", return_value=(True, "prêt")), mock.patch(
            "plume.injection.run",
            return_value=mock.Mock(returncode=1, stdout="", stderr="failed to open uinput"),
        ):
            ok, detail = injection.type_text("test")
        self.assertFalse(ok)
        self.assertIn("injection refusée", detail)

    def test_type_text_bounds(self) -> None:
        from plume import injection

        self.assertFalse(injection.type_text("   ")[0])
        with mock.patch("plume.injection.available", return_value=(True, "prêt")):
            ok, detail = injection.type_text("a" * (injection.MAX_CHARS + 1))
        self.assertFalse(ok)
        self.assertIn("trop long", detail)

    def test_settings_expose_keyboard_injection(self) -> None:
        from plume import settings
        from plume.config import load_config

        self.assertIn("dictation.keyboard_injection", settings.BY_KEY)
        self.assertTrue(load_config().get("dictation.keyboard_injection"))


class DictationDeliveryWiringTests(unittest.TestCase):
    """`vigie dictate` écrit **et** prononce, une seule fois."""

    def _args(self, **overrides):
        base = dict(
            target=False, state=False, seconds=None, engine=None, ask=False,
            speak=False, type=False, no_type=False, no_notify=False, no_speak=False,
        )
        base.update(overrides)
        return mock.Mock(**base)

    def test_dictate_writes_and_speaks(self) -> None:
        from plume import cli, delivery

        result = mock.Mock(ok=True, text="Bonjour à tous", engine="vosk", seconds=2.0)
        delivered = delivery.Delivery(
            text="Bonjour à tous", written=True, write_detail="AT-SPI", spoken=True, speak_detail="14 caractères lus"
        )
        config = {"dictation.type_into_field": True, "dictation.speak_transcript": True,
                  "dictation.notify": False}
        with mock.patch("plume.dictation.describe_state", return_value={"ready": True, "engines": ["vosk"], "hint": ""}),              mock.patch("plume.dictation.dictate", return_value=result),              mock.patch("plume.delivery.deliver", return_value=delivered) as deliverer,              mock.patch("plume.config.load_config", return_value=config):
            code = cli.cmd_dictate(self._args())
        self.assertEqual(code, 0)
        self.assertEqual(deliverer.call_count, 1)
        self.assertEqual(deliverer.call_args[0][0], "Bonjour à tous")
        self.assertTrue(deliverer.call_args.kwargs["write"])
        self.assertIsNone(deliverer.call_args.kwargs["speak"])

    def test_no_type_still_reads(self) -> None:
        from plume import cli, delivery

        result = mock.Mock(ok=True, text="Bonjour", engine="vosk", seconds=1.0)
        delivered = delivery.Delivery(text="Bonjour", written=False, write_detail="écriture désactivée", spoken=True)
        config = {"dictation.type_into_field": True, "dictation.speak_transcript": True,
                  "dictation.notify": False}
        with mock.patch("plume.dictation.describe_state", return_value={"ready": True, "engines": ["vosk"], "hint": ""}),              mock.patch("plume.dictation.dictate", return_value=result),              mock.patch("plume.delivery.deliver", return_value=delivered) as deliverer,              mock.patch("plume.config.load_config", return_value=config):
            code = cli.cmd_dictate(self._args(no_type=True))
        self.assertEqual(code, 0)
        self.assertFalse(deliverer.call_args.kwargs["write"])


class GuiTests(unittest.TestCase):
    """Interface graphique : partie pure, utilisable sans affichage."""

    def setUp(self) -> None:
        try:
            from plume import gui  # noqa: F401
        except ImportError as error:  # gi/GTK4 absent : la partie console reste testable
            self.skipTest(f"GTK4/libadwaita indisponible : {error}")

    def test_app_id_is_stable(self) -> None:
        from plume import gui

        self.assertEqual(gui.APP_ID, "fr.plume.Plume")

    def test_settings_are_split_between_pages(self) -> None:
        from plume import gui

        pages = gui.split_settings()
        self.assertEqual(set(pages), {"dictation", "voice"})
        self.assertTrue(pages["dictation"])
        self.assertTrue(all(setting.key.startswith("dictation.") for setting in pages["dictation"]))
        self.assertTrue(all(not setting.key.startswith("dictation.") for setting in pages["voice"]))

    def test_every_setting_appears_once(self) -> None:
        from plume import gui

        pages = gui.split_settings()
        keys = [setting.key for group in pages.values() for setting in group]
        self.assertEqual(len(keys), len(set(keys)))

    def test_pretty_renders_shortcut(self) -> None:
        from plume import gui

        self.assertEqual(gui.pretty("<Super>F9"), "Super + F9")
        self.assertEqual(gui.pretty(""), "aucune")

    def test_gui_is_a_command(self) -> None:
        from plume import cli

        self.assertIn("gui", cli.COMMANDS)

    def test_shortcut_choices_are_labelled(self) -> None:
        from plume import gui

        choices = gui.shortcut_choices()
        self.assertTrue(choices)
        for binding, label, note, free in choices:
            self.assertTrue(binding.startswith("<"))
            self.assertIsInstance(label, str)
            self.assertIsInstance(note, str)
            self.assertIsInstance(free, bool)


class PortalTests(unittest.TestCase):
    """Écriture par le portail XDG : partie pure, jeton, et ordre des canaux."""

    def test_keysym_follows_x11_convention(self) -> None:
        from plume import portal

        self.assertEqual(portal.keysym("a"), 0x61)
        self.assertEqual(portal.keysym("é"), 0xE9)
        self.assertEqual(portal.keysym("œ"), 0x1000153)
        self.assertEqual(portal.keysym("\n"), 0xFF0D)
        self.assertEqual(portal.keysym("\t"), 0xFF09)

    def test_keysyms_covers_every_character(self) -> None:
        from plume import portal

        text = "Bonjour à tous, l'été !"
        self.assertEqual(len(portal.keysyms(text)), len(text))
        self.assertEqual(portal.keysyms(text)[:3], [0x42, 0x6F, 0x6E])

    def test_token_round_trip_is_private(self) -> None:
        from plume import paths, portal

        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(paths, "config_dir", return_value=Path(folder)):
                self.assertEqual(portal.read_token(), "")
                portal.write_token("jeton-de-test")
                self.assertEqual(portal.read_token(), "jeton-de-test")
                mode = (Path(folder) / "portal_token").stat().st_mode & 0o777
                self.assertEqual(mode, 0o600)
                self.assertTrue(portal.forget_token())
                self.assertEqual(portal.read_token(), "")
                self.assertFalse(portal.forget_token())

    def test_empty_token_is_not_written(self) -> None:
        from plume import paths, portal

        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(paths, "config_dir", return_value=Path(folder)):
                portal.write_token("")
                self.assertFalse((Path(folder) / "portal_token").exists())

    def test_flatpak_detection_drives_app_id(self) -> None:
        from plume import portal

        self.assertFalse(portal.in_flatpak())
        with mock.patch("plume.portal.in_flatpak", return_value=True), mock.patch.dict(
            "os.environ", {"FLATPAK_ID": "fr.plume.Plume"}
        ):
            self.assertEqual(portal.app_id(), "fr.plume.Plume")
        with mock.patch("plume.portal.in_flatpak", return_value=True), mock.patch.dict(
            "os.environ", {}, clear=True
        ):
            self.assertEqual(portal.app_id(), portal.DEFAULT_APP_ID)

    def test_portal_is_tried_only_when_allowed(self) -> None:
        from plume import delivery

        with mock.patch("plume.portal.in_flatpak", return_value=False):
            self.assertFalse(delivery.portal_allowed(None))
            self.assertFalse(delivery.portal_allowed({"dictation.portal_injection": False}))
            self.assertTrue(delivery.portal_allowed({"dictation.portal_injection": True}))
        with mock.patch("plume.portal.in_flatpak", return_value=True):
            self.assertTrue(delivery.portal_allowed(None))

    def test_write_text_uses_portal_before_keyboard(self) -> None:
        from plume import delivery

        config = {"dictation.portal_injection": True, "dictation.keyboard_injection": True}
        with mock.patch("plume.typing.insert_text", return_value=(False, "aucun champ")), mock.patch(
            "plume.typing.active_app", return_value=("Firefox", "Mozilla Firefox")
        ), mock.patch("plume.typing.is_own_window", return_value=False), mock.patch(
            "plume.portal.type_text", return_value=(True, "portail (7 caractères)")
        ) as portal_type, mock.patch("plume.injection.type_text") as keyboard:
            written, detail = delivery.write_text("Bonjour", config)
        self.assertTrue(written)
        self.assertIn("portail", detail)
        self.assertEqual(portal_type.call_count, 1)
        self.assertEqual(keyboard.call_count, 0)

    def test_write_text_falls_back_to_keyboard_when_portal_refuses(self) -> None:
        from plume import delivery

        config = {"dictation.portal_injection": True}
        with mock.patch("plume.typing.insert_text", return_value=(False, "aucun champ")), mock.patch(
            "plume.typing.active_app", return_value=("Terminal", "Terminal")
        ), mock.patch("plume.typing.is_own_window", return_value=False), mock.patch(
            "plume.portal.type_text", return_value=(False, "autorisation refusée")
        ), mock.patch(
            "plume.injection.type_text", return_value=(True, "42 caractères transmis au clavier")
        ):
            written, detail = delivery.write_text("Bonjour", config)
        self.assertTrue(written)
        self.assertIn("clavier", detail)

    def test_portal_command_is_registered(self) -> None:
        from plume import cli

        self.assertIn("portal", cli.COMMANDS)

    def test_portal_command_reports_state(self) -> None:
        from plume import cli

        info = {"available": True, "detail": "portail RemoteDesktop version 2",
                "token": False, "flatpak": False, "app_id": "fr.plume.Plume"}
        args = mock.Mock(forget=False, authorize=False, type=None, delay=0.0)
        with mock.patch("plume.portal.describe", return_value=info), mock.patch("builtins.print") as printer:
            code = cli.cmd_portal(args)
        self.assertEqual(code, 0)
        text = " ".join(str(call.args[0]) for call in printer.call_args_list)
        self.assertIn("version 2", text)
        self.assertIn("aucune", text)


class FlatpakTests(unittest.TestCase):
    """Ce que le bac à sable change : AT-SPI fermé, portail obligatoire, voix via l'hôte."""

    def test_accessibility_trusts_the_bus_first(self) -> None:
        from plume import typing

        with mock.patch.dict("os.environ", {"AT_SPI_BUS_ADDRESS": "unix:path=/run/flatpak/at-spi-bus"}):
            self.assertTrue(typing.accessibility_active())

    def test_atspi_is_skipped_in_flatpak(self) -> None:
        from plume import typing

        with mock.patch("plume.portal.in_flatpak", return_value=True):
            ok, detail = typing.insert_text("Bonjour")
            self.assertFalse(ok)
            self.assertIn("Flatpak", detail)
            ready, reason = typing.environment_ok()
            self.assertFalse(ready)
            self.assertIn("portail", reason)

    def test_speech_falls_back_to_the_host(self) -> None:
        from plume.notifications import voice

        with mock.patch("plume.portal.in_flatpak", return_value=True), mock.patch.object(
            voice, "which", side_effect=lambda name: None if name == "spd-say" else "/usr/bin/" + name
        ):
            self.assertTrue(voice.needs_host())
            self.assertEqual(voice.spd_command("--language", "fr", "bonjour")[:3],
                             ["flatpak-spawn", "--host", "spd-say"])

    def test_speech_stays_local_outside_flatpak(self) -> None:
        from plume.notifications import voice

        with mock.patch("plume.portal.in_flatpak", return_value=False), mock.patch.object(
            voice, "which", return_value="/usr/bin/spd-say"
        ):
            self.assertFalse(voice.needs_host())
            self.assertEqual(voice.spd_command("bonjour")[0], "spd-say")


class LockTests(unittest.TestCase):
    """Une seule dictée à la fois."""

    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "dictation.lock"

    def tearDown(self) -> None:
        self.folder.cleanup()

    def test_second_dictation_is_refused(self) -> None:
        from plume.lock import DictationLock

        first = DictationLock(self.path)
        second = DictationLock(self.path)
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        self.assertIn("déjà en cours", second.detail)
        first.release()
        self.assertTrue(second.acquire())
        second.release()

    def test_context_manager_releases(self) -> None:
        from plume.lock import DictationLock

        with DictationLock(self.path) as guard:
            self.assertTrue(guard.ok)
            self.assertFalse(DictationLock(self.path).acquire())
        self.assertTrue(DictationLock(self.path).acquire())

    def test_unusable_path_never_blocks(self) -> None:
        from plume.lock import DictationLock

        # Un dossier à la place du fichier : le verrou ne peut pas s'ouvrir.
        blocker = Path(self.folder.name) / "blocked"
        blocker.mkdir()
        guard = DictationLock(blocker)
        self.assertTrue(guard.acquire())
        self.assertIn("on continue", guard.detail)


class UndoTests(unittest.TestCase):
    """Annuler la dernière dictée."""

    def setUp(self) -> None:
        from plume import paths

        self.folder = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(paths, "state_dir", return_value=Path(self.folder.name))
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self.folder.cleanup()

    def test_nothing_to_undo(self) -> None:
        from plume import undo

        ok, detail, payload = undo.check()
        self.assertFalse(ok)
        self.assertIsNone(payload)
        self.assertIn("aucune", detail)

    def test_record_then_check(self) -> None:
        from plume import undo

        undo.record("Bonjour à tous.", "portail (15 caractères)")
        ok, detail, payload = undo.check()
        self.assertTrue(ok)
        self.assertEqual(payload["chars"], 15)
        self.assertEqual(payload["text"], "Bonjour à tous.")
        self.assertIn("15", detail)

    def test_old_dictation_is_refused(self) -> None:
        from plume import undo

        undo.record("Texte", "portail")
        payload = undo.last()
        payload["at"] -= undo.MAX_AGE_S + 60
        undo.state_path().write_text(json.dumps(payload), encoding="utf-8")
        ok, detail, _payload = undo.check()
        self.assertFalse(ok)
        self.assertIn("trop ancienne", detail)

    def test_too_long_is_refused(self) -> None:
        from plume import undo

        undo.record("x" * (undo.MAX_CHARS + 1))
        ok, detail, _payload = undo.check()
        self.assertFalse(ok)
        self.assertIn("trop long", detail)

    def test_apply_uses_the_portal_then_forgets(self) -> None:
        from plume import undo

        undo.record("Bonjour")
        with mock.patch("plume.portal.repeat_key", return_value=(True, "5 frappes")) as presser:
            done, detail = undo.apply({"dictation.portal_injection": True})
        self.assertTrue(done)
        self.assertIn("portail", detail)
        self.assertEqual(presser.call_args[0], (undo.BACKSPACE_KEYSYM, len("Bonjour")))
        self.assertIsNone(undo.last())

    def test_apply_falls_back_to_the_keyboard(self) -> None:
        from plume import undo

        undo.record("Bonjour")
        with mock.patch("plume.portal.in_flatpak", return_value=False), mock.patch(
            "plume.injection.repeat_key", return_value=(True, "5 retours arrière")
        ) as presser:
            done, detail = undo.apply(None)
        self.assertTrue(done)
        self.assertIn("clavier", detail)
        self.assertEqual(presser.call_args[0][1], len("Bonjour"))


class DictionaryTests(unittest.TestCase):
    """Dictionnaire personnel : mots mal entendus."""

    def setUp(self) -> None:
        from plume import paths

        self.folder = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(paths, "config_dir", return_value=Path(self.folder.name))
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self.folder.cleanup()

    def test_empty_dictionary_changes_nothing(self) -> None:
        from plume import dictionary

        self.assertEqual(dictionary.load(), {})
        self.assertEqual(dictionary.apply("j'ouvre drif"), "j'ouvre drif")

    def test_add_remove_and_list(self) -> None:
        from plume import dictionary

        ok, _detail = dictionary.add("drif", "Drift")
        self.assertTrue(ok)
        self.assertEqual(dictionary.load(), {"drif": "Drift"})
        self.assertEqual(dictionary.entries(), [("drif", "Drift")])
        ok, _detail = dictionary.remove("drif")
        self.assertTrue(ok)
        self.assertEqual(dictionary.load(), {})
        ok, detail = dictionary.remove("drif")
        self.assertFalse(ok)
        self.assertIn("absente", detail)

    def test_empty_rule_is_refused(self) -> None:
        from plume import dictionary

        self.assertFalse(dictionary.add("", "Drift")[0])
        self.assertFalse(dictionary.add("drif", "")[0])

    def test_apply_is_whole_word_and_case_insensitive(self) -> None:
        from plume import dictionary

        dictionary.add("drif", "Drift")
        self.assertEqual(dictionary.apply("j'ouvre Drif"), "j'ouvre Drift")
        self.assertEqual(dictionary.apply("DRIF plante"), "Drift plante")
        self.assertEqual(dictionary.apply("du driftwood"), "du driftwood")

    def test_longest_rule_wins(self) -> None:
        from plume import dictionary

        dictionary.add("point", ".")
        dictionary.add("point com", ".com")
        self.assertEqual(dictionary.apply("chez moi point com"), "chez moi .com")

    def test_dictionary_is_applied_to_transcripts(self) -> None:
        from plume import dictation, dictionary

        dictionary.add("drif", "Drift")
        cleaned = dictation.clean_transcript("j'ouvre drif virgule puis vosk", True, True)
        self.assertIn("Drift", cleaned)
        self.assertIn(",", cleaned)

    def test_commands_are_registered(self) -> None:
        from plume import cli

        self.assertIn("undo", cli.COMMANDS)
        self.assertIn("dictionary", cli.COMMANDS)


class CloudTests(unittest.TestCase):
    """Services en ligne : jamais par défaut, clé en 0600, échecs propres."""

    def setUp(self) -> None:
        from plume import paths

        self.folder = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(paths, "config_dir", return_value=Path(self.folder.name))
        self.patch.start()
        self.clean_env = mock.patch.dict("os.environ", {}, clear=True)
        self.clean_env.start()

    def tearDown(self) -> None:
        self.clean_env.stop()
        self.patch.stop()
        self.folder.cleanup()

    def test_no_key_means_unavailable(self) -> None:
        from plume import cloud

        self.assertEqual(cloud.api_key("mistral"), "")
        ok, detail = cloud.available("mistral")
        self.assertFalse(ok)
        self.assertIn("plume key --set", detail)

    def test_environment_key_wins(self) -> None:
        from plume import cloud

        with mock.patch.dict("os.environ", {"MISTRAL_API_KEY": "sk-test"}):
            self.assertEqual(cloud.api_key("mistral"), "sk-test")
            self.assertEqual(cloud.key_source("mistral"), "variable d'environnement")

    def test_key_is_stored_in_a_private_file(self) -> None:
        from plume import cloud

        with mock.patch("plume.cloud.shutil.which", return_value=None):
            ok, detail = cloud.store_key("mistral", "sk-fichier")
        self.assertTrue(ok)
        self.assertIn("0600", detail)
        path = cloud._cloud_file()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(cloud.api_key("mistral"), "sk-fichier")
        with mock.patch("plume.cloud.shutil.which", return_value=None):
            ok, _detail = cloud.forget_key("mistral")
        self.assertTrue(ok)
        self.assertEqual(cloud.api_key("mistral"), "")

    def test_empty_key_is_refused(self) -> None:
        from plume import cloud

        self.assertFalse(cloud.store_key("mistral", "   ")[0])
        self.assertFalse(cloud.store_key("inconnu", "sk")[0])

    def test_transcription_sends_a_multipart_request(self) -> None:
        from plume import cloud

        audio = Path(self.folder.name) / "dictee.wav"
        audio.write_bytes(b"RIFF" + b"\x00" * 100)
        with mock.patch.dict("os.environ", {"MISTRAL_API_KEY": "sk-test"}), mock.patch.object(
            cloud, "_post", return_value=(True, {"text": "Bonjour à tous."})
        ) as poster:
            done, text = cloud.transcribe(audio)
        self.assertTrue(done)
        self.assertEqual(text, "Bonjour à tous.")
        url, body, headers, _timeout = poster.call_args[0]
        self.assertEqual(url, "https://api.mistral.ai/v1/audio/transcriptions")
        self.assertEqual(headers["Authorization"], "Bearer sk-test")
        self.assertIn("multipart/form-data", headers["Content-Type"])
        self.assertIn(b"voxtral", body)
        self.assertIn(b'name="language"', body)

    def test_transcription_without_key_never_calls_the_network(self) -> None:
        from plume import cloud

        audio = Path(self.folder.name) / "dictee.wav"
        audio.write_bytes(b"RIFF" + b"\x00" * 100)
        with mock.patch.object(cloud, "_post") as poster:
            done, detail = cloud.transcribe(audio)
        self.assertFalse(done)
        self.assertIn("aucune clé", detail)
        poster.assert_not_called()

    def test_http_errors_are_explained(self) -> None:
        from plume import cloud

        audio = Path(self.folder.name) / "dictee.wav"
        audio.write_bytes(b"RIFF" + b"\x00" * 10)
        error = urllib.error.HTTPError("https://api.mistral.ai", 401, "Unauthorized", {}, None)
        with mock.patch.dict("os.environ", {"MISTRAL_API_KEY": "sk-test"}), mock.patch(
            "urllib.request.urlopen", side_effect=error
        ):
            done, detail = cloud.transcribe(audio)
        self.assertFalse(done)
        self.assertIn("clé refusée", detail)

    def test_cleanup_sends_text_only(self) -> None:
        from plume import cloud

        with mock.patch.dict("os.environ", {"MISTRAL_API_KEY": "sk-test"}), mock.patch.object(
            cloud, "_post", return_value=(True, {"choices": [{"message": {"content": "Bonjour, à tous."}}]})
        ) as poster:
            done, text = cloud.cleanup("bonjour euh à tous", None, "mistral")
        self.assertTrue(done)
        self.assertEqual(text, "Bonjour, à tous.")
        url, body, _headers, _timeout = poster.call_args[0]
        self.assertEqual(url, "https://api.mistral.ai/v1/chat/completions")
        payload = json.loads(body)
        self.assertIn("ponctuation", payload["messages"][0]["content"])
        self.assertEqual(payload["messages"][1]["content"], "bonjour euh à tous")

    def test_cleanup_through_claude(self) -> None:
        from plume import cloud

        answer = {"content": [{"type": "text", "text": "Bonjour."}]}
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "sk-ant"}), mock.patch.object(
            cloud, "_post", return_value=(True, answer)
        ) as poster:
            done, text = cloud.cleanup("bonjour", None, "claude")
        self.assertTrue(done)
        self.assertEqual(text, "Bonjour.")
        url, _body, headers, _timeout = poster.call_args[0]
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(headers["x-api-key"], "sk-ant")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")

    def test_suspicious_rewrite_is_rejected(self) -> None:
        from plume import cloud

        with mock.patch.dict("os.environ", {"MISTRAL_API_KEY": "sk-test"}), mock.patch.object(
            cloud, "_post", return_value=(True, {"choices": [{"message": {"content": "x" * 500}}]})
        ):
            done, detail = cloud.cleanup("bonjour", None, "mistral")
        self.assertFalse(done)
        self.assertIn("suspecte", detail)

    def test_cleanup_disabled_by_default(self) -> None:
        from plume import cloud

        self.assertFalse(cloud.cleanup("bonjour", None)[0])

    def test_engine_is_last_and_off_by_default(self) -> None:
        from plume import dictation, settings

        names = [engine.name for engine in dictation.ENGINES]
        self.assertEqual(names[-1], "mistral")
        self.assertEqual(dictation.ENGINES[-1].kind, "cloud")
        defaults = {setting.key: setting.default for setting in settings.SETTINGS}
        self.assertEqual(defaults["dictation.engine"], "vosk")
        self.assertEqual(defaults["dictation.cleanup"], "none")

    def test_key_command_is_registered(self) -> None:
        from plume import cli

        self.assertIn("key", cli.COMMANDS)


class CliCleanupTests(unittest.TestCase):
    """Relecture par un assistant déjà connecté : aucune clé, aucun coût à l'usage."""

    def setUp(self) -> None:
        from plume import paths

        self.folder = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(paths, "tmp_dir", return_value=Path(self.folder.name))
        self.patch.start()
        self.env = mock.patch.dict("os.environ", {}, clear=True)
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.patch.stop()
        self.folder.cleanup()

    def _installed(self, names: tuple[str, ...]):
        return mock.patch(
            "plume.cloud.shutil.which", side_effect=lambda binary: f"/usr/bin/{binary}" if binary in names else None
        )

    def test_known_clis(self) -> None:
        from plume import cloud

        names = [name for name, _label, _binary, _args, _stdin in cloud.CLIS]
        self.assertEqual(names, ["claude", "vibe", "gemini"])

    def test_first_cli_and_availability(self) -> None:
        from plume import cloud

        with self._installed(("gemini",)):
            self.assertEqual(cloud.first_cli(), "gemini")
            ok, detail = cloud.cli_available()
            self.assertTrue(ok)
            self.assertIn("Gemini", detail)
        with mock.patch("plume.cloud.shutil.which", return_value=None):
            self.assertEqual(cloud.first_cli(), "")
            self.assertFalse(cloud.cli_available()[0])

    def test_command_lines(self) -> None:
        from plume import cloud

        key = Path("/tmp/prompt.txt")
        claude_command, stdin = cloud._cli_command("claude", key)
        self.assertEqual(claude_command[:2], ["claude", "-p"])
        self.assertTrue(stdin)
        vibe_command, stdin = cloud._cli_command("vibe", key)
        self.assertIn("--prompt-file", vibe_command)
        self.assertIn(str(key), vibe_command)
        self.assertFalse(stdin)

    def test_cleanup_through_a_cli(self) -> None:
        from plume import cloud

        result = mock.Mock(returncode=0, stdout="Bonjour, je teste la clé.\n", stderr="")
        with self._installed(("claude",)), mock.patch("plume.util.run", return_value=result) as runner:
            done, text = cloud.cleanup_cli("bonjour euh je teste la clé", "claude")
        self.assertTrue(done)
        self.assertEqual(text, "Bonjour, je teste la clé.")
        prompt_file = Path(runner.call_args.kwargs["stdin"].name)
        self.assertFalse(prompt_file.exists(), "le fichier de prompt doit être supprimé")
        self.assertEqual(runner.call_args.args[0][0], "claude")

    def test_quota_message_is_not_treated_as_text(self) -> None:
        from plume import cloud

        result = mock.Mock(
            returncode=0, stdout="You've hit your weekly limit · resets Dec 6, 1pm\n", stderr=""
        )
        with self._installed(("claude",)), mock.patch("plume.util.run", return_value=result):
            done, detail = cloud.cleanup_cli("bonjour euh je teste la clé", "claude")
        self.assertFalse(done)
        self.assertIn("weekly limit", detail)

    def test_unrelated_answer_is_refused(self) -> None:
        from plume import cloud

        result = mock.Mock(returncode=0, stdout="Voici une recette de crêpes bretonnes.", stderr="")
        with self._installed(("claude",)), mock.patch("plume.util.run", return_value=result):
            done, detail = cloud.cleanup_cli("bonjour euh je teste la clé", "claude")
        self.assertFalse(done)
        self.assertIn("sans rapport", detail)

    def test_resemblance_metric(self) -> None:
        from plume import cloud

        self.assertTrue(cloud.resembles("bonjour euh je teste", "Bonjour, je teste."))
        self.assertTrue(cloud.resembles("le chat dort sur le canapé", "Le chat dort sur le canapé."))
        self.assertFalse(cloud.resembles("bonjour je teste", "Recette de crêpes bretonnes"))
        self.assertFalse(cloud.resembles("", "quelque chose"))

    def test_cli_choice_is_dispatched(self) -> None:
        from plume import cloud

        with self._installed(("claude",)), mock.patch(
            "plume.cloud.cleanup_cli", return_value=(True, "Bonjour.")
        ) as cleaner:
            done, text = cloud.cleanup("bonjour", {"dictation.cleanup": "cli"})
        self.assertTrue(done)
        self.assertEqual(text, "Bonjour.")
        self.assertEqual(cleaner.call_args[0][0], "bonjour")

        with self._installed(("gemini",)), mock.patch(
            "plume.cloud.cleanup_cli", return_value=(True, "Bonjour.")
        ) as cleaner:
            cloud.cleanup("bonjour", None, "cli:gemini")
        self.assertEqual(cleaner.call_args[0][1], "gemini")

    def test_cli_is_a_setting_choice(self) -> None:
        from plume import settings

        cleanup = next(s for s in settings.SETTINGS if s.key == "dictation.cleanup")
        self.assertIn("cli", cleanup.choices)
        self.assertEqual(cleanup.default, "none")


class CliFallbackTests(unittest.TestCase):
    """Un CLI qui échoue (quota) ne doit pas bloquer la relecture."""

    def setUp(self) -> None:
        from plume import paths

        self.folder = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(paths, "tmp_dir", return_value=Path(self.folder.name))
        self.patch.start()
        self.env = mock.patch.dict("os.environ", {}, clear=True)
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.patch.stop()
        self.folder.cleanup()

    def test_second_cli_takes_over_when_the_first_is_out_of_quota(self) -> None:
        from plume import cloud

        quota = mock.Mock(returncode=0, stdout="You've hit your weekly limit\n", stderr="")
        good = mock.Mock(returncode=0, stdout="Bonjour, je teste la clé.\n", stderr="")
        both = mock.patch("plume.cloud.shutil.which", return_value="/usr/bin/cli")
        with both, mock.patch("plume.util.run", side_effect=[quota, good]) as runner:
            done, text = cloud.cleanup_cli("bonjour euh je teste la clé")
        self.assertTrue(done)
        self.assertEqual(text, "Bonjour, je teste la clé.")
        self.assertEqual(runner.call_count, 2)
        self.assertEqual(runner.call_args.args[0][0], "vibe")

    def test_all_clis_failing_reports_each_reason(self) -> None:
        from plume import cloud

        quota = mock.Mock(returncode=0, stdout="You've hit your weekly limit\n", stderr="")
        with mock.patch("plume.cloud.shutil.which", return_value="/usr/bin/cli"), mock.patch(
            "plume.util.run", return_value=quota
        ):
            done, detail = cloud.cleanup_cli("bonjour euh je teste")
        self.assertFalse(done)
        self.assertEqual(detail.count("weekly limit"), 3)

    def test_forced_cli_is_tried_alone(self) -> None:
        from plume import cloud

        quota = mock.Mock(returncode=0, stdout="You've hit your weekly limit\n", stderr="")
        with mock.patch("plume.cloud.shutil.which", return_value="/usr/bin/cli"), mock.patch(
            "plume.util.run", return_value=quota
        ) as runner:
            done, _detail = cloud.cleanup_cli("bonjour euh", "claude")
        self.assertFalse(done)
        self.assertEqual(runner.call_count, 1)
