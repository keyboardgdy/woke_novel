# -*- coding: utf-8 -*-

import unittest
from unittest.mock import patch

import cli
import ui


class MultilinePromptTests(unittest.TestCase):
    def test_collects_lines_until_empty_line(self):
        with patch.object(
            ui._console,
            "input",
            side_effect=["第一行想法", "第二行要求", ""],
        ):
            value = ui.prompt_multiline("小说描述")

        self.assertEqual("第一行想法\n第二行要求", value)

    def test_empty_first_line_uses_default(self):
        with patch.object(ui._console, "input", return_value=""):
            value = ui.prompt_multiline("小说描述", default="默认主题")

        self.assertEqual("默认主题", value)

    def test_eof_returns_content_already_entered(self):
        with patch.object(
            ui._console,
            "input",
            side_effect=["第一段", EOFError],
        ):
            value = ui.prompt_multiline("小说描述")

        self.assertEqual("第一段", value)

    def test_user_description_uses_multiline_prompt(self):
        cli._last_theme_desc = "默认主题"
        with (
            patch.object(cli, "init"),
            patch.object(cli, "print_subheader"),
            patch.object(cli, "info"),
            patch.object(
                cli,
                "prompt_multiline",
                return_value="第一行\n第二行",
            ) as multiline,
        ):
            value = cli.ask_user_description()

        self.assertEqual("第一行\n第二行", value)
        multiline.assert_called_once_with(
            "对小说的想法、描述或要求（可为空）",
            default="默认主题",
            preface="(默认主题)",
        )
        self.assertIsNone(cli._last_theme_desc)

class EscapeInputTests(unittest.TestCase):
    def test_escape_returns_from_single_line_prompt(self):
        with (
            patch.object(ui, "_supports_interactive_menu", return_value=True),
            patch.object(ui, "_read_text_key", return_value=("escape", "")),
            patch.object(ui._console, "print"),
        ):
            with self.assertRaises(ui.MenuBack):
                ui.prompt("项目名称", allow_escape=True)

    def test_escape_returns_from_confirm(self):
        with (
            patch.object(ui, "_supports_interactive_menu", return_value=True),
            patch.object(ui, "_read_text_key", return_value=("escape", "")),
            patch.object(ui._console, "print"),
        ):
            with self.assertRaises(ui.MenuBack):
                ui.confirm("确认开始?", allow_escape=True)

    def test_escape_returns_from_multiline_prompt(self):
        with (
            patch.object(ui, "_supports_interactive_menu", return_value=True),
            patch.object(ui, "_read_text_key", return_value=("escape", "")),
            patch.object(ui._console, "print"),
        ):
            with self.assertRaises(ui.MenuBack):
                ui.prompt_multiline("补充说明", allow_escape=True)

class SelectMenuTests(unittest.TestCase):
    def test_arrow_keys_move_selection_and_enter_confirms(self):
        with (
            patch.object(ui, "_supports_interactive_menu", return_value=True),
            patch.object(ui, "_read_menu_key", side_effect=["down", "down", "enter"]),
            patch.object(ui, "Live"),
        ):
            selected = ui.select("主菜单", ["一", "二", "三"])

        self.assertEqual(2, selected)

    def test_arrow_keys_wrap_around(self):
        with (
            patch.object(ui, "_supports_interactive_menu", return_value=True),
            patch.object(ui, "_read_menu_key", side_effect=["up", "enter"]),
            patch.object(ui, "Live"),
        ):
            selected = ui.select("主菜单", ["一", "二", "三"])

        self.assertEqual(2, selected)

    def test_escape_raises_menu_back_when_enabled(self):
        with (
            patch.object(ui, "_supports_interactive_menu", return_value=True),
            patch.object(ui, "_read_menu_key", return_value="escape"),
            patch.object(ui, "Live"),
        ):
            with self.assertRaises(ui.MenuBack):
                ui.select("子菜单", ["一", "二"], allow_escape=True)

    def test_escape_is_ignored_in_main_menu(self):
        with (
            patch.object(ui, "_supports_interactive_menu", return_value=True),
            patch.object(ui, "_read_menu_key", side_effect=["escape", "enter"]),
            patch.object(ui, "Live"),
        ):
            selected = ui.select("主菜单", ["一", "二"])

        self.assertEqual(0, selected)

    def test_escape_returns_from_press_enter_screen(self):
        with (
            patch.object(ui, "_supports_interactive_menu", return_value=True),
            patch.object(ui, "_read_menu_key", return_value="escape"),
            patch.object(ui._console, "print"),
        ):
            with self.assertRaises(ui.MenuBack):
                ui.press_enter()


if __name__ == "__main__":
    unittest.main()
