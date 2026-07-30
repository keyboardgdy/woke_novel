# -*- coding: utf-8 -*-

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import menu


class MenuSettingsTests(unittest.TestCase):
    def test_first_start_asks_and_saves_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / ".woke_novel.json"
            with (
                patch.object(menu, "_settings_path", return_value=settings),
                patch.object(menu, "choose_provider", return_value="codex") as choose,
            ):
                provider = menu._load_or_choose_provider()

            self.assertEqual("codex", provider)
            choose.assert_called_once_with()
            self.assertEqual(
                {"provider": "codex"},
                json.loads(settings.read_text(encoding="utf-8")),
            )

    def test_later_start_uses_saved_provider_without_asking(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / ".woke_novel.json"
            settings.write_text('{"provider": "claude"}', encoding="utf-8")
            with (
                patch.object(menu, "_settings_path", return_value=settings),
                patch.object(menu, "choose_provider") as choose,
            ):
                provider = menu._load_or_choose_provider()

            self.assertEqual("claude", provider)
            choose.assert_not_called()

    def test_invalid_settings_trigger_selection_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / ".woke_novel.json"
            settings.write_text('{"provider": "unknown"}', encoding="utf-8")
            with (
                patch.object(menu, "_settings_path", return_value=settings),
                patch.object(menu, "choose_provider", return_value="codex"),
            ):
                provider = menu._load_or_choose_provider()

            self.assertEqual("codex", provider)

    def test_settings_mode_updates_current_provider_and_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / ".woke_novel.json"
            old_provider = menu._current_provider
            menu._current_provider = "claude"
            try:
                with (
                    patch.object(menu, "_settings_path", return_value=settings),
                    patch.object(menu, "choose_provider", return_value="codex") as choose,
                    patch.object(menu, "success"),
                    patch.object(menu, "press_enter"),
                ):
                    menu.settings_mode()

                self.assertEqual("codex", menu._current_provider)
                choose.assert_called_once_with("claude", allow_escape=True)
                self.assertEqual(
                    {"provider": "codex"},
                    json.loads(settings.read_text(encoding="utf-8")),
                )
            finally:
                menu._current_provider = old_provider

    def test_continue_mode_accepts_interrupted_reader_desire_interview(self):
        info_obj = SimpleNamespace(
            last_step=None,
            last_step_at=None,
            current_round=1,
        )
        contract_status = {
            "locked": False,
            "completed": 6,
            "total": 8,
            "updated_at": "2026-07-30T09:12:41",
        }
        with (
            patch.object(menu, "clear"),
            patch.object(menu, "print_banner"),
            patch.object(
                menu,
                "list_existing_projects",
                return_value=[{"name": "my_novel"}],
            ),
            patch.object(menu, "select_project", return_value="my_novel"),
            patch("project_info.get_project_info", return_value=info_obj),
            patch.object(
                menu,
                "_narrative_contract_status",
                return_value=contract_status,
            ),
            patch.object(menu, "print_subheader"),
            patch.object(menu, "print_kv") as print_kv,
            patch.object(menu, "confirm", return_value=True),
            patch.object(menu.subprocess, "run") as run,
            patch.object(menu, "press_enter"),
        ):
            menu.continue_mode()

        run.assert_called_once()
        self.assertEqual(
            [
                menu.sys.executable,
                "run_workflow.py",
                "continue",
                "--project-name",
                "my_novel",
                "--provider",
                menu._current_provider,
            ],
            run.call_args.args[0],
        )
        self.assertIn(
            ("中断步骤", "欲望访谈（6/8）"),
            print_kv.call_args.args[0],
        )


if __name__ == "__main__":
    unittest.main()
