"""napepro_common の単体テスト。

    python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import napepro_common as nc  # noqa: E402


class ParseConfigDefaults(unittest.TestCase):
    def test_empty_dict_gives_defaults(self):
        cfg = nc.parse_config({})
        self.assertEqual(cfg.hint_style, "tactical")
        self.assertEqual(cfg.hint_opacity, 0.6)
        self.assertIs(cfg.hint_blur, True)
        self.assertEqual(cfg.hint_hover_opacity, 0.15)
        self.assertEqual(cfg.hint_position, "bottom-right")
        self.assertEqual(cfg.hints, {})
        self.assertEqual(cfg.colors, {})
        self.assertEqual(cfg.duration, 1.0)
        self.assertIs(cfg.show_gesture_scroll, True)
        self.assertEqual(cfg.names["8"], "Gesture")
        self.assertEqual(cfg.names["9"], "Scroll")
        self.assertEqual(cfg.warnings, ())

    def test_existing_keys_keep_their_meaning(self):
        cfg = nc.parse_config({"names": {0: "Base", "8": "G"}, "show_gesture_scroll": False, "duration": 2.5})
        self.assertEqual(cfg.names["0"], "Base")
        self.assertEqual(cfg.names["8"], "G")
        self.assertEqual(cfg.names["9"], "Scroll")
        self.assertIs(cfg.show_gesture_scroll, False)
        self.assertEqual(cfg.duration, 2.5)
        self.assertEqual(cfg.warnings, ())

    def test_bad_duration_falls_back(self):
        cfg = nc.parse_config({"duration": -1})
        self.assertEqual(cfg.duration, 1.0)
        self.assertEqual(len(cfg.warnings), 1)

    def test_infinite_duration_falls_back(self):
        # JSON の 1e400 は float('inf') になる
        cfg = nc.parse_config(json.loads('{"duration": 1e400}'))
        self.assertEqual(cfg.duration, 1.0)
        self.assertEqual(len(cfg.warnings), 1)

    def test_nan_duration_falls_back(self):
        cfg = nc.parse_config(json.loads('{"duration": NaN}'))
        self.assertEqual(cfg.duration, 1.0)
        self.assertEqual(len(cfg.warnings), 1)

    def test_long_duration_is_clamped(self):
        cfg = nc.parse_config({"duration": 1e300})
        self.assertEqual(cfg.duration, nc.MAX_DURATION)
        self.assertEqual(len(cfg.warnings), 1)
        cfg = nc.parse_config({"duration": nc.MAX_DURATION})
        self.assertEqual(cfg.duration, nc.MAX_DURATION)
        self.assertEqual(cfg.warnings, ())

    def test_show_gesture_scroll_must_be_bool(self):
        cfg = nc.parse_config({"show_gesture_scroll": "false"})
        self.assertIs(cfg.show_gesture_scroll, True)
        self.assertEqual(len(cfg.warnings), 1)

    def test_show_dpi(self):
        self.assertIs(nc.parse_config({}).show_dpi, True)
        cfg = nc.parse_config({"show_dpi": False})
        self.assertIs(cfg.show_dpi, False)
        self.assertEqual(cfg.warnings, ())

    def test_show_dpi_must_be_bool(self):
        cfg = nc.parse_config({"show_dpi": "no"})
        self.assertIs(cfg.show_dpi, True)
        self.assertEqual(len(cfg.warnings), 1)

    def test_show_hints(self):
        self.assertIs(nc.parse_config({}).show_hints, True)
        cfg = nc.parse_config({"show_hints": False})
        self.assertIs(cfg.show_hints, False)
        self.assertEqual(cfg.warnings, ())

    def test_show_hints_must_be_bool(self):
        cfg = nc.parse_config({"show_hints": "no"})
        self.assertIs(cfg.show_hints, True)
        self.assertEqual(len(cfg.warnings), 1)

    def test_show_battery(self):
        self.assertIs(nc.parse_config({}).show_battery, True)
        cfg = nc.parse_config({"show_battery": False})
        self.assertIs(cfg.show_battery, False)
        self.assertEqual(cfg.warnings, ())

    def test_show_battery_must_be_bool(self):
        cfg = nc.parse_config({"show_battery": "yes"})
        self.assertIs(cfg.show_battery, True)
        self.assertEqual(cfg.warnings, ("show_battery は true か false で書いてください",))

    def test_top_level_must_be_object(self):
        with self.assertRaises(nc.ConfigError):
            nc.parse_config([1, 2])


class ParseHints(unittest.TestCase):
    def test_valid_hints_keep_order(self):
        cfg = nc.parse_config({"hints": {"1": [["M1", "コピー"], ["M2", "ペースト"]], "0": [["M1", "左クリック"]]}})
        self.assertEqual(cfg.hints[1], (("M1", "コピー"), ("M2", "ペースト")))
        self.assertEqual(cfg.hints[0], (("M1", "左クリック"),))
        self.assertEqual(cfg.warnings, ())

    def test_bad_rows_are_skipped_with_warning(self):
        cfg = nc.parse_config({"hints": {"1": [["M1", "コピー"], ["M2"], "x", ["M3", 3], ["M4", "進む"]]}})
        self.assertEqual(cfg.hints[1], (("M1", "コピー"), ("M4", "進む")))
        self.assertEqual(len(cfg.warnings), 3)

    def test_layer_without_valid_rows_is_absent(self):
        cfg = nc.parse_config({"hints": {"1": [], "2": [["only-one"]], "3": "nope"}})
        self.assertEqual(cfg.hints, {})
        self.assertEqual(len(cfg.warnings), 2)  # "2" の行と "3" の型。空配列は警告なし

    def test_non_numeric_layer_key_warns(self):
        cfg = nc.parse_config({"hints": {"nav": [["M1", "コピー"]]}})
        self.assertEqual(cfg.hints, {})
        self.assertEqual(len(cfg.warnings), 1)

    def test_hints_must_be_object(self):
        cfg = nc.parse_config({"hints": [["M1", "コピー"]]})
        self.assertEqual(cfg.hints, {})
        self.assertEqual(len(cfg.warnings), 1)


class ParseApps(unittest.TestCase):
    def test_default_is_empty(self):
        self.assertEqual(nc.parse_config({}).apps, {})

    def test_valid_apps_with_normalized_keys(self):
        cfg = nc.parse_config({"apps": {
            "com.adobe.Photoshop": {"hints": {"0": [["M1", "ブラシ"]]}},
            "Photoshop.EXE": {"hints": {"2": [["M2", "消しゴム"]]}},
        }})
        self.assertEqual(cfg.apps, {
            "com.adobe.photoshop": {0: (("M1", "ブラシ"),)},
            "photoshop": {2: (("M2", "消しゴム"),)},
        })
        self.assertEqual(cfg.warnings, ())

    def test_empty_array_is_kept(self):
        cfg = nc.parse_config({"apps": {"Finder": {"hints": {"1": []}}}})
        self.assertEqual(cfg.apps, {"finder": {1: ()}})
        self.assertEqual(cfg.warnings, ())

    def test_apps_must_be_object(self):
        cfg = nc.parse_config({"apps": []})
        self.assertEqual(cfg.apps, {})
        self.assertEqual(cfg.warnings, ("apps はアプリの識別子をキーにしたオブジェクトで書いてください",))

    def test_app_value_must_be_object(self):
        cfg = nc.parse_config({"apps": {"Finder": "hints"}})
        self.assertEqual(cfg.apps, {})
        self.assertEqual(cfg.warnings, ('apps[Finder] は {"hints": {...}} の形で書いてください',))

    def test_unknown_key_warns_and_hints_still_read(self):
        cfg = nc.parse_config({"apps": {"Finder": {"hints": {"1": [["M1", "a"]]}, "colors": {}}}})
        self.assertEqual(cfg.apps, {"finder": {1: (("M1", "a"),)}})
        self.assertEqual(cfg.warnings, ("apps[Finder] のキー 'colors' は使えません（hints だけ書けます）",))

    def test_bad_rows_warn(self):
        cfg = nc.parse_config({"apps": {"Finder": {"hints": {"1": [["M1"], ["M2", "b"]], "x": []}}}})
        self.assertEqual(cfg.apps, {"finder": {1: (("M2", "b"),)}})
        self.assertEqual(cfg.warnings, (
            'apps[Finder].hints[1] の 1 行目は ["ボタン", "機能"] の形で書いてください',
            "apps[Finder].hints のキー 'x' はレイヤー番号ではありません",
        ))

    def test_hints_must_be_object(self):
        cfg = nc.parse_config({"apps": {"Finder": {"hints": []}}})
        self.assertEqual(cfg.apps, {"finder": {}})
        self.assertEqual(cfg.warnings, ("apps[Finder].hints はレイヤー番号をキーにしたオブジェクトで書いてください",))

    def test_duplicate_normalized_key_is_skipped(self):
        cfg = nc.parse_config({"apps": {
            "Code": {"hints": {"1": [["M1", "a"]]}},
            "Code.exe": {"hints": {"1": [["M1", "b"]]}},
        }})
        self.assertEqual(cfg.apps, {"code": {1: (("M1", "a"),)}})
        self.assertEqual(cfg.warnings, ("apps[Code.exe] は apps[Code] と同じアプリを指すため読み飛ばします",))

    def test_empty_normalized_key_is_skipped(self):
        cfg = nc.parse_config({"apps": {".exe": {"hints": {}}, "": {"hints": {}}}})
        self.assertEqual(cfg.apps, {})
        self.assertEqual(cfg.warnings, (
            "apps[.exe] はアプリの識別子になっていません",
            "apps[] はアプリの識別子になっていません",
        ))


class SameHintDisplay(unittest.TestCase):
    def cfg(self, hints, **extra):
        return nc.parse_config({"hints": hints, **extra})

    def test_other_layer_change_is_same(self):
        a = self.cfg({"0": [["M1", "a"]], "2": [["M1", "x"]]})
        b = self.cfg({"0": [["M1", "a"]], "2": [["M1", "y"]]})
        self.assertTrue(nc.same_hint_display(a, b, 0))

    def test_shown_layer_change_differs(self):
        a = self.cfg({"0": [["M1", "a"]]})
        b = self.cfg({"0": [["M1", "b"]]})
        self.assertFalse(nc.same_hint_display(a, b, 0))

    def test_visual_field_change_differs(self):
        a = self.cfg({"0": [["M1", "a"]]})
        b = self.cfg({"0": [["M1", "a"]]}, hint_style="cyber")
        self.assertFalse(nc.same_hint_display(a, b, 0))

    def test_no_layer_only_hints_differ_is_same(self):
        a = self.cfg({"0": [["M1", "a"]]})
        b = self.cfg({"0": [["M1", "b"]]})
        self.assertTrue(nc.same_hint_display(a, b, None))


class HintsForApp(unittest.TestCase):
    def setUp(self):
        self.cfg = nc.parse_config({
            "hints": {"0": [["M1", "左"]], "1": [["M1", "コピー"]], "2": [["M1", "戻る"]]},
            "apps": {
                "com.adobe.Photoshop": {"hints": {"0": [["M1", "ブラシ"]], "2": []}},
                "Photoshop": {"hints": {"1": [["M1", "表示名"]]}},
                "Code.exe": {"hints": {"1": [["M1", "補完"]]}},
            },
        })

    def app(self, *ids):
        return nc.FrontApp(ids=ids, name=ids[-1], ident=ids[0])

    def test_replaces_only_listed_layers(self):
        hints = nc.hints_for_app(self.cfg, self.app("com.adobe.Photoshop", "Adobe Photoshop 2026"))
        self.assertEqual(hints[0], (("M1", "ブラシ"),))
        self.assertEqual(hints[1], (("M1", "コピー"),))

    def test_empty_layer_is_removed(self):
        hints = nc.hints_for_app(self.cfg, self.app("com.adobe.Photoshop", "Adobe Photoshop 2026"))
        self.assertNotIn(2, hints)
        self.assertEqual(self.cfg.hints[2], (("M1", "戻る"),))     # 元の設定は変えない

    def test_no_match_uses_default(self):
        self.assertEqual(nc.hints_for_app(self.cfg, self.app("com.apple.finder", "Finder")), self.cfg.hints)

    def test_none_uses_default(self):
        self.assertEqual(nc.hints_for_app(self.cfg, None), self.cfg.hints)

    def test_case_and_exe_are_ignored(self):
        for ident in ("code.exe", "CODE.EXE", "Code"):
            with self.subTest(ident=ident):
                self.assertEqual(nc.hints_for_app(self.cfg, self.app(ident))[1], (("M1", "補完"),))
        self.assertEqual(nc.hints_for_app(self.cfg, self.app("PHOTOSHOP.exe"))[1], (("M1", "表示名"),))

    def test_bundle_id_wins_over_name(self):
        hints = nc.hints_for_app(self.cfg, self.app("com.adobe.Photoshop", "Photoshop"))
        self.assertEqual(hints[0], (("M1", "ブラシ"),))
        self.assertEqual(hints[1], (("M1", "コピー"),))    # 表示名のキー（Photoshop）は使わない


class FrontAppLabel(unittest.TestCase):
    def test_unknown(self):
        self.assertEqual(nc.front_app_label(None), "前面のアプリ: 不明")

    def test_name_and_ident_differ(self):
        app = nc.FrontApp(ids=("com.apple.finder", "Finder"), name="Finder", ident="com.apple.finder")
        self.assertEqual(nc.front_app_label(app), "前面のアプリ: Finder（com.apple.finder）")

    def test_name_and_ident_same(self):
        app = nc.FrontApp(ids=("Code.exe",), name="Code.exe", ident="Code.exe")
        self.assertEqual(nc.front_app_label(app), "前面のアプリ: Code.exe")


class ParseStyleOptions(unittest.TestCase):
    def test_all_styles_accepted(self):
        for style in ("tactical", "sumi", "cyber", "plain"):
            cfg = nc.parse_config({"hint_style": style})
            self.assertEqual(cfg.hint_style, style)
            self.assertEqual(cfg.warnings, ())

    def test_unknown_style_falls_back(self):
        cfg = nc.parse_config({"hint_style": "neon"})
        self.assertEqual(cfg.hint_style, "tactical")
        self.assertEqual(len(cfg.warnings), 1)

    def test_position(self):
        self.assertEqual(nc.parse_config({"hint_position": "top-right"}).hint_position, "top-right")
        cfg = nc.parse_config({"hint_position": "bottom-left"})
        self.assertEqual(cfg.hint_position, "bottom-right")
        self.assertEqual(len(cfg.warnings), 1)

    def test_opacity_is_clamped(self):
        self.assertEqual(nc.parse_config({"hint_opacity": 0.85}).hint_opacity, 0.85)
        low = nc.parse_config({"hint_opacity": 0.05})
        self.assertEqual(low.hint_opacity, 0.2)
        self.assertEqual(len(low.warnings), 1)
        high = nc.parse_config({"hint_opacity": 3})
        self.assertEqual(high.hint_opacity, 1.0)
        self.assertEqual(len(high.warnings), 1)

    def test_opacity_wrong_type_falls_back(self):
        for bad in ("0.5", True, None):
            cfg = nc.parse_config({"hint_opacity": bad})
            self.assertEqual(cfg.hint_opacity, 0.6)
            self.assertEqual(len(cfg.warnings), 1)

    def test_blur(self):
        self.assertIs(nc.parse_config({"hint_blur": False}).hint_blur, False)
        cfg = nc.parse_config({"hint_blur": "yes"})
        self.assertIs(cfg.hint_blur, True)
        self.assertEqual(len(cfg.warnings), 1)

    def test_hover_opacity(self):
        for value in (0, 0.3, 1):
            cfg = nc.parse_config({"hint_hover_opacity": value})
            self.assertEqual(cfg.hint_hover_opacity, value)
            self.assertEqual(cfg.warnings, ())

    def test_hover_opacity_is_clamped(self):
        low = nc.parse_config({"hint_hover_opacity": -0.5})
        self.assertEqual(low.hint_hover_opacity, 0.0)
        self.assertEqual(len(low.warnings), 1)
        high = nc.parse_config({"hint_hover_opacity": 2})
        self.assertEqual(high.hint_hover_opacity, 1.0)
        self.assertEqual(len(high.warnings), 1)

    def test_hover_opacity_wrong_type_falls_back(self):
        for bad in ("0.5", True, None):
            cfg = nc.parse_config({"hint_hover_opacity": bad})
            self.assertEqual(cfg.hint_hover_opacity, 0.15)
            self.assertEqual(len(cfg.warnings), 1)

    def test_colors(self):
        cfg = nc.parse_config({"colors": {"1": "#f2b13e", "2": "red", "x": "#000000", "3": "#12345"}})
        self.assertEqual(cfg.colors, {1: "#F2B13E"})
        self.assertEqual(len(cfg.warnings), 3)


SCREEN_A = nc.ScreenInfo(frame=(0, 0, 100, 100), work=(0, 0, 100, 90))
SCREEN_B = nc.ScreenInfo(frame=(100, 0, 100, 100), work=(100, 0, 100, 90))


class DisplayConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = nc.parse_config({})
        self.assertEqual(cfg.toast_display, "main")
        self.assertEqual(cfg.hint_display, "main")

    def test_valid_values(self):
        for mode in ("main", "pointer", "all"):
            with self.subTest(toast_display=mode):
                cfg = nc.parse_config({"toast_display": mode})
                self.assertEqual(cfg.toast_display, mode)
                self.assertEqual(cfg.warnings, ())
        for mode in ("main", "pointer", "follow", "all"):
            with self.subTest(hint_display=mode):
                cfg = nc.parse_config({"hint_display": mode})
                self.assertEqual(cfg.hint_display, mode)
                self.assertEqual(cfg.warnings, ())

    def test_invalid_values_fall_back(self):
        # follow はヒント窓だけの値
        cfg = nc.parse_config({"toast_display": "follow", "hint_display": "left"})
        self.assertEqual(cfg.toast_display, "main")
        self.assertEqual(cfg.hint_display, "main")
        self.assertEqual(len(cfg.warnings), 2)


class TargetScreens(unittest.TestCase):
    def test_main_is_first_screen(self):
        self.assertEqual(nc.target_screens("main", [SCREEN_A, SCREEN_B], (150, 50)), [SCREEN_A])

    def test_pointer_and_follow_pick_screen_under_pointer(self):
        for mode in ("pointer", "follow"):
            with self.subTest(mode=mode):
                self.assertEqual(nc.target_screens(mode, [SCREEN_A, SCREEN_B], (150, 50)), [SCREEN_B])
                self.assertEqual(nc.target_screens(mode, [SCREEN_A, SCREEN_B], (0, 0)), [SCREEN_A])

    def test_pointer_outside_every_screen_gives_nearest(self):
        # (500, 500) は B（x 100〜200）のほうが近い
        self.assertEqual(nc.target_screens("pointer", [SCREEN_A, SCREEN_B], (500, 500)), [SCREEN_B])
        self.assertEqual(nc.target_screens("follow", [SCREEN_A, SCREEN_B], (-50, 40)), [SCREEN_A])

    def test_pointer_unknown_gives_main(self):
        self.assertEqual(nc.target_screens("follow", [SCREEN_A, SCREEN_B], None), [SCREEN_A])

    def test_pointer_outside_tie_goes_to_earlier_screen(self):
        # A と B の境目の真下（どちらからも同じ距離）
        self.assertEqual(nc.target_screens("pointer", [SCREEN_A, SCREEN_B], (100, 300)), [SCREEN_A])
        self.assertEqual(nc.target_screens("pointer", [SCREEN_B, SCREEN_A], (100, 300)), [SCREEN_B])

    def test_pointer_on_top_edge_of_screen_stacked_above_main(self):
        # 左下原点の座標で、メイン（0,0,3008,1692）の上に画面1（568,1692,1920,1080）がある。
        # 最上段にポインタを寄せると y が maxY（2772）ちょうどになる
        main = nc.ScreenInfo(frame=(0, 0, 3008, 1692), work=(0, 0, 3008, 1692))
        above = nc.ScreenInfo(frame=(568, 1692, 1920, 1080), work=(568, 1692, 1920, 1080))
        for mode in ("pointer", "follow"):
            with self.subTest(mode=mode):
                self.assertEqual(nc.target_screens(mode, [main, above], (1000, 2772)), [above])

    def test_all(self):
        self.assertEqual(nc.target_screens("all", [SCREEN_A, SCREEN_B], None), [SCREEN_A, SCREEN_B])

    def test_no_screens(self):
        for mode in ("main", "pointer", "follow", "all"):
            with self.subTest(mode=mode):
                self.assertEqual(nc.target_screens(mode, [], (0, 0)), [])


class FakeHud:
    """HintGroup のテスト用の窓"""

    def __init__(self, cfg, work):
        self.cfg = cfg
        self.work = work
        self.layer = None
        self.battery = None
        self.batteries = []
        self.moves = []
        self.applied = []
        self.closed = False

    def apply_config(self, cfg):
        self.cfg = cfg
        self.applied.append(cfg)

    def set_layer(self, layer):
        self.layer = layer

    def set_battery(self, percent):
        self.battery = percent
        self.batteries.append(percent)

    def move_to(self, work):
        self.moves.append(work)
        self.work = work

    def close(self):
        self.closed = True


class HintGroupTest(unittest.TestCase):
    def make(self, mode, screens=(SCREEN_A, SCREEN_B), pointer=(50, 50)):
        self.screens = list(screens)
        self.pointer = pointer
        self.made = []

        def make_hud(cfg, work):
            hud = FakeHud(cfg, work)
            self.made.append(hud)
            return hud

        cfg = nc.parse_config({"hint_display": mode})
        return nc.HintGroup(cfg, make_hud, lambda: self.screens, lambda: self.pointer)

    def open_huds(self):
        return [hud for hud in self.made if not hud.closed]

    def test_window_count_per_mode(self):
        for mode, count in (("main", 1), ("pointer", 1), ("follow", 1), ("all", 2)):
            with self.subTest(mode=mode):
                self.make(mode)
                self.assertEqual(len(self.open_huds()), count)

    def test_main_uses_first_screen(self):
        self.make("main", pointer=(150, 50))
        self.assertEqual([hud.work for hud in self.open_huds()], [SCREEN_A.work])

    def test_pointer_moves_on_layer_change_only(self):
        group = self.make("pointer")
        hud = self.open_huds()[0]
        self.pointer = (150, 50)
        group.poll_pointer()
        self.assertEqual(hud.work, SCREEN_A.work)
        group.set_layer(1)
        self.assertEqual(hud.work, SCREEN_B.work)
        self.assertEqual(hud.layer, 1)

    def test_follow_moves_on_poll(self):
        group = self.make("follow")
        hud = self.open_huds()[0]
        group.poll_pointer()
        self.assertEqual(hud.moves, [])     # 同じ画面なら動かさない
        self.pointer = (150, 50)
        group.poll_pointer()
        self.assertEqual(hud.moves, [SCREEN_B.work])
        self.assertEqual(len(self.made), 1)

    def test_all_follows_screen_changes(self):
        group = self.make("all", screens=(SCREEN_A,))
        group.set_layer(2)
        self.screens = [SCREEN_A, SCREEN_B]
        group.screens_changed()
        huds = self.open_huds()
        self.assertEqual([hud.work for hud in huds], [SCREEN_A.work, SCREEN_B.work])
        self.assertEqual(huds[1].layer, 2)  # 新しい窓にも今のレイヤーが渡る
        self.screens = [SCREEN_A]
        group.screens_changed()
        self.assertEqual([hud.work for hud in self.open_huds()], [SCREEN_A.work])
        self.assertTrue(huds[1].closed)

    def test_screens_changed_same_list_keeps_pointer_screen(self):
        group = self.make("pointer")
        hud = self.open_huds()[0]
        self.pointer = (150, 50)
        self.screens = [SCREEN_A, SCREEN_B]     # 中身は同じ並びの別のリスト
        group.screens_changed()
        self.assertEqual(hud.moves, [])
        self.assertEqual(hud.work, SCREEN_A.work)
        self.assertEqual(len(self.made), 1)
        self.assertFalse(hud.closed)

    def test_screens_changed_retargets_when_list_changes(self):
        group = self.make("pointer")
        hud = self.open_huds()[0]
        self.pointer = (150, 50)
        self.screens = [SCREEN_A, SCREEN_B, nc.ScreenInfo(frame=(200, 0, 100, 100), work=(200, 0, 100, 90))]
        group.screens_changed()
        self.assertEqual(hud.moves, [SCREEN_B.work])
        self.assertEqual(len(self.made), 1)

    def test_mode_change_on_reload(self):
        group = self.make("main")
        group.set_layer(1)
        group.apply_config(nc.parse_config({"hint_display": "all"}))
        huds = self.open_huds()
        self.assertEqual(len(huds), 2)
        self.assertTrue(all(hud.layer == 1 for hud in huds))
        self.assertTrue(all(hud.cfg.hint_display == "all" for hud in huds))
        group.apply_config(nc.parse_config({"hint_display": "main"}))
        self.assertEqual(len(self.open_huds()), 1)

    def test_show_hints_false_hides_every_window(self):
        group = self.make("all")
        group.set_layer(1)
        group.apply_config(nc.parse_config({"hint_display": "all", "show_hints": False}))
        huds = self.open_huds()
        self.assertEqual(len(huds), 2)
        self.assertTrue(all(hud.layer is None for hud in huds))
        group.set_layer(2)                  # 隠しているあいだもレイヤーは覚えておく
        self.assertTrue(all(hud.layer is None for hud in huds))
        self.assertEqual(group.layer, 2)
        group.apply_config(nc.parse_config({"hint_display": "all"}))
        self.assertTrue(all(hud.layer == 2 for hud in huds))

    def test_new_window_stays_hidden_while_show_hints_false(self):
        group = self.make("main")
        group.set_layer(1)
        group.apply_config(nc.parse_config({"show_hints": False}))
        group.apply_config(nc.parse_config({"hint_display": "all", "show_hints": False}))
        huds = self.open_huds()
        self.assertEqual(len(huds), 2)
        self.assertTrue(all(hud.layer is None for hud in huds))

    def test_battery_reaches_every_window(self):
        group = self.make("all")
        group.set_battery(92)
        self.assertEqual([hud.battery for hud in self.open_huds()], [92, 92])
        self.assertEqual(group.battery, 92)

    def test_same_battery_sends_nothing(self):
        group = self.make("main")
        hud = self.open_huds()[0]
        group.set_battery(92)
        group.set_battery(92)
        self.assertEqual(hud.batteries, [None, 92])     # 最初の None は作ったときに渡したもの

    def test_new_window_gets_battery(self):
        group = self.make("all", screens=(SCREEN_A,))
        group.set_battery(40)
        self.screens = [SCREEN_A, SCREEN_B]
        group.screens_changed()
        self.assertEqual(self.made[1].battery, 40)


class HintGroupAppTest(unittest.TestCase):
    RAW = {
        "hint_display": "main",
        "hints": {"0": [["M1", "左"]], "1": [["M1", "コピー"]]},
        "apps": {"com.adobe.Photoshop": {"hints": {"0": [["M1", "ブラシ"]]}}},
    }
    PHOTOSHOP = nc.FrontApp(ids=("com.adobe.Photoshop", "Adobe Photoshop 2026"),
                            name="Adobe Photoshop 2026", ident="com.adobe.Photoshop")
    FINDER = nc.FrontApp(ids=("com.apple.finder", "Finder"), name="Finder", ident="com.apple.finder")
    SAFARI = nc.FrontApp(ids=("com.apple.Safari", "Safari"), name="Safari", ident="com.apple.Safari")
    BRUSH = (("M1", "ブラシ"),)
    LEFT = (("M1", "左"),)

    def make(self, raw=None, screens=(SCREEN_A, SCREEN_B)):
        self.screens = list(screens)
        self.made = []

        def make_hud(cfg, work):
            hud = FakeHud(cfg, work)
            self.made.append(hud)
            return hud

        return nc.HintGroup(nc.parse_config(raw or self.RAW), make_hud, lambda: self.screens, lambda: (50, 50))

    def test_set_app_applies_merged_hints_only_on_change(self):
        group = self.make()
        hud = self.made[0]
        group.set_layer(0)
        group.set_app(self.PHOTOSHOP)
        self.assertEqual(len(hud.applied), 1)
        self.assertEqual(hud.cfg.hints[0], self.BRUSH)
        self.assertEqual(hud.cfg.hints[1], (("M1", "コピー"),))
        self.assertEqual(group.cfg.hints[0], self.LEFT)     # 読み込んだ設定は変えない
        self.assertEqual(group.app, self.PHOTOSHOP)
        group.set_app(self.PHOTOSHOP)
        self.assertEqual(len(hud.applied), 1)               # 同じなら送らない
        group.set_app(self.FINDER)
        self.assertEqual(len(hud.applied), 2)
        self.assertEqual(hud.cfg.hints[0], self.LEFT)

    def test_switching_between_unlisted_apps_sends_nothing(self):
        group = self.make()
        hud = self.made[0]
        group.set_app(self.FINDER)
        group.set_app(self.SAFARI)
        group.set_app(None)
        self.assertEqual(hud.applied, [])
        self.assertIsNone(group.app)

    def test_reload_remerges_with_current_app(self):
        group = self.make()
        hud = self.made[0]
        group.set_app(self.PHOTOSHOP)
        group.apply_config(nc.parse_config({**self.RAW, "hint_style": "sumi"}))
        self.assertEqual(hud.cfg.hint_style, "sumi")
        self.assertEqual(hud.cfg.hints[0], self.BRUSH)

    def test_new_window_gets_merged_config(self):
        group = self.make(raw={**self.RAW, "hint_display": "all"}, screens=(SCREEN_A,))
        group.set_app(self.PHOTOSHOP)
        self.screens = [SCREEN_A, SCREEN_B]
        group.screens_changed()
        self.assertEqual(len(self.made), 2)
        self.assertEqual(self.made[1].cfg.hints[0], self.BRUSH)     # 作ったときから合わせた設定
        self.assertEqual(self.made[1].applied, [])


class FakeToast:
    """ToastGroup のテスト用の窓"""

    def __init__(self, duration):
        self.duration = duration
        self.shown = []
        self.closed = False

    def show(self, text, work):
        self.shown.append((text, work))

    def close(self):
        self.closed = True


class ToastGroupTest(unittest.TestCase):
    def make(self, mode, screens=(SCREEN_A, SCREEN_B), pointer=(150, 50)):
        self.screens = list(screens)
        self.pointer = pointer
        self.made = []

        def make_toast(duration):
            toast = FakeToast(duration)
            self.made.append(toast)
            return toast

        return nc.ToastGroup(mode, 1.0, make_toast, lambda: self.screens, lambda: self.pointer)

    def test_main(self):
        group = self.make("main")
        group.show("Layer 1")
        self.assertEqual([toast.shown for toast in self.made], [[("Layer 1", SCREEN_A.work)]])

    def test_pointer_reuses_one_window(self):
        group = self.make("pointer")
        group.show("Layer 1")
        self.pointer = (50, 50)
        group.show("Layer 2")
        self.assertEqual(len(self.made), 1)
        self.assertEqual(self.made[0].shown, [("Layer 1", SCREEN_B.work), ("Layer 2", SCREEN_A.work)])

    def test_all_and_screen_removed(self):
        group = self.make("all")
        group.show("Layer 1")
        self.assertEqual([toast.shown[-1] for toast in self.made],
                         [("Layer 1", SCREEN_A.work), ("Layer 1", SCREEN_B.work)])
        self.screens = [SCREEN_A]
        group.show("Layer 2")
        self.assertTrue(self.made[1].closed)
        self.assertEqual(self.made[0].shown[-1], ("Layer 2", SCREEN_A.work))

    def test_duration_and_mode_updates(self):
        group = self.make("all")
        group.show("x")
        group.duration = 2.5
        self.assertTrue(all(toast.duration == 2.5 for toast in self.made))
        group.mode = "main"
        group.show("y")
        self.assertEqual(len([toast for toast in self.made if not toast.closed]), 1)


class MenuItems(unittest.TestCase):
    ALLOWED = {
        "hint_style": nc.STYLES,
        "hint_position": nc.POSITIONS,
        "hint_display": nc.HINT_DISPLAYS,
        "toast_display": nc.TOAST_DISPLAYS,
    }

    def entries(self):
        return [item for item in nc.MENU_ITEMS if item is not None]

    def test_keys_are_config_attributes(self):
        cfg = nc.parse_config({})
        for item in self.entries():
            self.assertTrue(hasattr(cfg, item.key), item.key)

    def test_toggles_are_bool_settings(self):
        cfg = nc.parse_config({})
        toggles = [item for item in self.entries() if isinstance(item, nc.MenuToggle)]
        self.assertEqual([item.key for item in toggles],
                         ["show_hints", "show_battery", "show_dpi", "show_gesture_scroll"])
        for item in toggles:
            self.assertIsInstance(getattr(cfg, item.key), bool)

    def test_choice_values_match_validation(self):
        choices = [item for item in self.entries() if isinstance(item, nc.MenuChoice)]
        self.assertEqual([item.key for item in choices],
                         ["hint_style", "hint_position", "hint_display", "toast_display"])
        for item in choices:
            self.assertEqual(tuple(value for value, _ in item.options), self.ALLOWED[item.key])

    def test_every_choice_parses_without_warning(self):
        for item in self.entries():
            if isinstance(item, nc.MenuChoice):
                for value, _ in item.options:
                    cfg = nc.parse_config({item.key: value})
                    self.assertEqual(getattr(cfg, item.key), value)
                    self.assertEqual(cfg.warnings, ())

    def test_labels(self):
        labels = [None if item is None else item.label for item in nc.MENU_ITEMS]
        self.assertEqual(labels, ["ヒントを表示", "スタイル", "表示位置", "ヒントを出す画面", "バッテリー残量", None,
                                  "トーストを出す画面", "DPI のトースト", "ジェスチャー・スクロールのトースト"])
        position = next(item for item in nc.MENU_ITEMS if item is not None and item.key == "hint_position")
        self.assertEqual(position.options, (("bottom-right", "右下"), ("top-right", "右上")))
        display = next(item for item in nc.MENU_ITEMS if item is not None and item.key == "hint_display")
        self.assertEqual([label for _, label in display.options],
                         ["メイン", "ポインタのある画面", "ポインタに追従", "全部の画面"])


class HoverFactor(unittest.TestCase):
    FRAME = (100, 200, 300, 150)    # x, y, 幅, 高さ

    def setUp(self):
        self.cfg = nc.parse_config({"hint_hover_opacity": 0.25})

    def test_pointer_inside_gives_hover_opacity(self):
        self.assertEqual(nc.hover_factor(self.cfg, self.FRAME, (250, 275)), 0.25)

    def test_pointer_outside_gives_one(self):
        for point in ((99, 275), (400, 275), (250, 199), (250, 350)):
            self.assertEqual(nc.hover_factor(self.cfg, self.FRAME, point), 1.0)

    def test_corners_inside_the_frame_count(self):
        for point in ((100, 200), (399, 349)):
            self.assertEqual(nc.hover_factor(self.cfg, self.FRAME, point), 0.25)

    def test_unknown_frame_or_pointer_gives_one(self):
        self.assertEqual(nc.hover_factor(self.cfg, None, (250, 275)), 1.0)
        self.assertEqual(nc.hover_factor(self.cfg, self.FRAME, None), 1.0)


class Views(unittest.TestCase):
    def setUp(self):
        self.cfg = nc.parse_config({
            "names": {"0": "Base", "1": "Nav", "2": ""},
            "hints": {"1": [["M1", "コピー"]], "2": [["M1", "x"]], "10": [["M1", "y"]]},
            "colors": {"1": "#112233"},
        })

    def test_layer_color(self):
        self.assertEqual(nc.layer_color(self.cfg, 1), "#112233")
        self.assertEqual(nc.layer_color(self.cfg, 0), nc.PALETTE[0])
        self.assertEqual(nc.layer_color(self.cfg, 9), nc.PALETTE[9])
        self.assertEqual(nc.layer_color(self.cfg, 12), nc.PALETTE[2])

    def test_hint_view(self):
        v = nc.hint_view(self.cfg, 1)
        self.assertEqual((v.layer, v.number, v.daiji, v.name, v.color), (1, "01", "壱", "Nav", "#112233"))
        self.assertEqual(v.rows, (("M1", "コピー"),))

    def test_hint_view_unnamed_and_two_digits(self):
        self.assertEqual(nc.hint_view(self.cfg, 2).name, "Layer 2")
        v = nc.hint_view(self.cfg, 10)
        self.assertEqual((v.number, v.daiji, v.name), ("10", "壱零", "Layer 10"))

    def test_hint_view_none_without_hints(self):
        self.assertIsNone(nc.hint_view(self.cfg, 0))
        self.assertIsNone(nc.hint_view(self.cfg, None))

    def test_toast_text(self):
        self.assertEqual(nc.toast_text(self.cfg, 1), "Layer 1  Nav")
        self.assertEqual(nc.toast_text(self.cfg, 2), "Layer 2")
        self.assertEqual(nc.toast_text(self.cfg, 5), "Layer 5")
        self.assertEqual(nc.toast_text(self.cfg, 9), "Layer 9  Scroll")

    def test_hex_to_rgb(self):
        self.assertEqual(nc.hex_to_rgb("#FF8000"), (1.0, 128 / 255, 0.0))


class StateReport(unittest.TestCase):
    def test_layer_and_dpi(self):
        self.assertEqual(nc.parse_state_report(bytes([0xA3, 0x03, 0x02, 0x04, 0x5A])),
                         nc.DeviceState(layer=2, dpi=4))

    def test_short_report_has_no_dpi(self):
        self.assertEqual(nc.parse_state_report([0xA3, 0x01]), nc.DeviceState(layer=0, dpi=None))
        self.assertEqual(nc.parse_state_report([0xA3, 0x01, 0x02]), nc.DeviceState(layer=0, dpi=None))

    def test_not_a_layer_report(self):
        for report in (bytes([0xA4, 0x03, 0x02, 0x02]), bytes([0xA3, 0x00, 0x02, 0x02]), bytes([0xA3]), b""):
            with self.subTest(report=report):
                self.assertIsNone(nc.parse_state_report(report))


class LastState(unittest.TestCase):
    def test_other_reports_are_ignored(self):
        reports = [bytes([0xA3, 0x03, 0x02, 0x02]), bytes([0xA7, 0x30, 0x5C])]
        self.assertEqual(nc.last_state(reports), nc.DeviceState(layer=2, dpi=2))

    def test_latest_layer_report_wins(self):
        reports = [bytes([0xA3, 0x03, 0x02, 0x02]), bytes([0xA3, 0x03, 0x02, 0x03]), bytes([0xA7, 0x30, 0x5C])]
        self.assertEqual(nc.last_state(reports), nc.DeviceState(layer=2, dpi=3))

    def test_no_layer_report(self):
        self.assertIsNone(nc.last_state([bytes([0xA7, 0x30, 0x5C])]))
        self.assertIsNone(nc.last_state([]))


class DpiChanged(unittest.TestCase):
    S = nc.DeviceState

    def test_same_layer_new_dpi(self):
        self.assertTrue(nc.dpi_changed(self.S(2, 2), self.S(2, 3)))

    def test_same_layer_same_dpi(self):
        self.assertFalse(nc.dpi_changed(self.S(2, 2), self.S(2, 2)))

    def test_layer_changed(self):
        # レイヤーごとに DPI の値が違うので、レイヤーが変わったときは DPI の変化として扱わない
        self.assertFalse(nc.dpi_changed(self.S(2, 0), self.S(0, 2)))

    def test_first_report(self):
        self.assertFalse(nc.dpi_changed(None, self.S(2, 3)))

    def test_unknown_dpi(self):
        self.assertFalse(nc.dpi_changed(self.S(2, None), self.S(2, 3)))
        self.assertFalse(nc.dpi_changed(self.S(2, 3), self.S(2, None)))


class DpiText(unittest.TestCase):
    def test_dpi_text(self):
        self.assertEqual(nc.dpi_text(0), "DPI 1")
        self.assertEqual(nc.dpi_text(3), "DPI 4")


class BatteryReport(unittest.TestCase):
    def test_battery_report(self):
        self.assertEqual(nc.parse_battery_report(bytes([0xA7, 0x30, 0x5C, 0x00])), 92)
        self.assertEqual(nc.parse_battery_report([0xA7, 0x30, 100]), 100)
        self.assertEqual(nc.parse_battery_report([0xA7, 0x30, 0]), 0)

    def test_other_reports_are_none(self):
        for report in ([0xA7, 0x31, 0x5C], [0xA3, 0x01, 0x02, 0x03, 0x5A], [0xA7, 0x24, 0x90, 0x01]):
            with self.subTest(report=report):
                self.assertIsNone(nc.parse_battery_report(report))

    def test_out_of_range_or_short_is_none(self):
        for report in ([0xA7, 0x30, 101], [0xA7, 0x30], [0xA7], []):
            with self.subTest(report=report):
                self.assertIsNone(nc.parse_battery_report(report))

    def test_last_battery(self):
        reports = [[0xA3, 0x01, 0x02, 0x00], [0xA7, 0x30, 90], [0xA7, 0x31, 92], [0xA7, 0x30, 91]]
        self.assertEqual(nc.last_battery(reports), 91)

    def test_last_battery_without_battery_report(self):
        self.assertIsNone(nc.last_battery([[0xA3, 0x01, 0x02, 0x00], [0xA7, 0x31, 92]]))


class BatteryMeterTest(unittest.TestCase):
    def feed(self, *values):
        meter = nc.BatteryMeter()
        for value in values:
            meter.add(value)
        return meter

    def test_empty_is_none(self):
        self.assertIsNone(nc.BatteryMeter().value)

    def test_minimum(self):
        self.assertEqual(self.feed(90, 92, 89).value, 89)

    def test_keeps_last_five(self):
        self.assertEqual(self.feed(10, 10, 10, 90, 91, 92, 90, 91).value, 90)

    def test_jitter_does_not_raise(self):
        # 揺れで一時的に高い値が届いても、直近 5 回の中に低い値があれば上がらない
        meter = self.feed(89, 91, 88, 92, 89)
        self.assertEqual(meter.value, 88)
        meter.add(93)
        self.assertEqual(meter.value, 88)

    def test_reset(self):
        meter = self.feed(90)
        meter.reset()
        self.assertIsNone(meter.value)


class BatteryLook(unittest.TestCase):
    def test_text_and_low(self):
        self.assertEqual(nc.battery_text(92), "92%")
        self.assertTrue(nc.battery_low(20))
        self.assertFalse(nc.battery_low(21))

    def test_icon_full_and_half(self):
        body, nub, fill = nc.battery_icon(10, 20, 100)
        self.assertEqual(body, (10, 20, nc.BATTERY_ICON_W, nc.BATTERY_ICON_H))
        self.assertEqual(nub, (10 + nc.BATTERY_ICON_W, 20 + (nc.BATTERY_ICON_H - nc.BATTERY_NUB_H) / 2,
                               nc.BATTERY_NUB_W, nc.BATTERY_NUB_H))
        self.assertEqual(fill, (12, 22, nc.BATTERY_ICON_W - 4, nc.BATTERY_ICON_H - 4))
        self.assertEqual(nc.battery_icon(10, 20, 50)[2][2], (nc.BATTERY_ICON_W - 4) / 2)

    def test_icon_low_values(self):
        self.assertEqual(nc.battery_icon(0, 0, 0)[2][2], 0)
        self.assertEqual(nc.battery_icon(0, 0, 1)[2][2], 1)     # 1% でも見えるよう最低 1px 塗る

    def test_block_width(self):
        self.assertEqual(nc.battery_block_width(30),
                         nc.BATTERY_ICON_W + nc.BATTERY_NUB_W + nc.BATTERY_GAP + 30)


class DurationArg(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(nc.duration_arg("2.5"), 2.5)
        self.assertEqual(nc.duration_arg(str(nc.MAX_DURATION)), nc.MAX_DURATION)

    def test_invalid(self):
        import argparse
        for text in ("inf", "nan", "0", "-1", "1e300", "abc"):
            with self.subTest(text=text), self.assertRaises(argparse.ArgumentTypeError):
                nc.duration_arg(text)


class RawDevice(unittest.TestCase):
    def test_usb_and_receiver_are_candidates(self):
        self.assertIsNotNone(nc.raw_device_rank("Keychron Nape Pro"))
        self.assertIsNotNone(nc.raw_device_rank("Keychron Link-KM"))

    def test_other_keychron_devices_are_ignored(self):
        self.assertIsNone(nc.raw_device_rank("Keychron Q1 Pro"))
        self.assertIsNone(nc.raw_device_rank(""))
        self.assertIsNone(nc.raw_device_rank(None))

    def test_trackball_itself_wins_over_receiver(self):
        self.assertLess(nc.raw_device_rank("Keychron Nape Pro"), nc.raw_device_rank("Keychron Link-KM"))

    def test_pick_raw_device(self):
        found = [("Keychron Q1 Pro", "kbd"), ("Keychron Link-KM", "dongle"), ("Keychron Nape Pro", "usb")]
        self.assertEqual(nc.pick_raw_device(found), ("Keychron Nape Pro", "usb"))
        self.assertEqual(nc.pick_raw_device(found[:2]), ("Keychron Link-KM", "dongle"))
        self.assertIsNone(nc.pick_raw_device(found[:1]))
        self.assertIsNone(nc.pick_raw_device([]))


# 最上位のキーと同じ文字列が、入れ子のオブジェクト・names の値・hints の行にも出てくる設定
SAMPLE_TEXT = """{
  "names": {
    "0": "hint_style"
  },
  "extra": {"hint_style": "plain"},
  "show_dpi": true,
  "hints": {
    "0": [
      ["M1", "Ctrl"],
      ["hint_style", "sumi"]
    ]
  },
  "hint_style": "tactical"
}
"""


class ReplaceTopLevelValue(unittest.TestCase):
    def test_replaces_only_top_level_string_value(self):
        new = nc.replace_top_level_value(SAMPLE_TEXT, "hint_style", "cyber")
        self.assertEqual(new, SAMPLE_TEXT.replace('"hint_style": "tactical"', '"hint_style": "cyber"'))

    def test_replaces_bool_value(self):
        new = nc.replace_top_level_value(SAMPLE_TEXT, "show_dpi", False)
        self.assertEqual(new, SAMPLE_TEXT.replace('"show_dpi": true', '"show_dpi": false'))

    def test_adds_missing_key_with_same_indent(self):
        new = nc.replace_top_level_value(SAMPLE_TEXT, "show_hints", False)
        self.assertEqual(new, SAMPLE_TEXT.replace('"hint_style": "tactical"\n}',
                                                  '"hint_style": "tactical",\n  "show_hints": false\n}'))

    def test_adds_to_empty_object(self):
        self.assertEqual(nc.replace_top_level_value("{}\n", "show_dpi", False), '{\n  "show_dpi": false\n}\n')

    def test_keeps_crlf(self):
        text = '{\r\n  "a": 1\r\n}\r\n'
        self.assertEqual(nc.replace_top_level_value(text, "show_dpi", False),
                         '{\r\n  "a": 1,\r\n  "show_dpi": false\r\n}\r\n')

    def test_broken_json_raises(self):
        with self.assertRaises(nc.ConfigError):
            nc.replace_top_level_value("{ broken", "show_dpi", False)

    def test_top_level_must_be_object(self):
        with self.assertRaises(nc.ConfigError):
            nc.replace_top_level_value("[1, 2]", "show_dpi", False)

    def test_non_scalar_value_cannot_be_replaced(self):
        with self.assertRaises(nc.ConfigError):
            nc.replace_top_level_value(SAMPLE_TEXT, "hints", "x")


class SaveConfigValue(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "layers.json")

    def tearDown(self):
        self.dir.cleanup()

    def write(self, text):
        with open(self.path, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def read(self):
        with open(self.path, encoding="utf-8", newline="") as f:
            return f.read()

    def test_saves_value(self):
        self.write(SAMPLE_TEXT)
        nc.save_config_value(self.path, "hint_style", "cyber")
        self.assertEqual(self.read(), SAMPLE_TEXT.replace('"hint_style": "tactical"', '"hint_style": "cyber"'))
        self.assertEqual(nc.load_config(self.path).hint_style, "cyber")
        self.assertEqual(os.listdir(self.dir.name), ["layers.json"])    # 一時ファイルを残さない

    def test_creates_missing_file(self):
        nc.save_config_value(self.path, "show_hints", False)
        self.assertEqual(self.read(), '{\n  "show_hints": false\n}\n')
        self.assertIs(nc.load_config(self.path).show_hints, False)

    def test_broken_file_is_left_untouched(self):
        self.write("{ broken")
        with self.assertRaises(nc.ConfigError):
            nc.save_config_value(self.path, "show_dpi", False)
        self.assertEqual(self.read(), "{ broken")
        self.assertEqual(os.listdir(self.dir.name), ["layers.json"])


    def test_symlink_is_kept(self):
        real = os.path.join(self.dir.name, "real.json")
        with open(real, "w", encoding="utf-8", newline="") as f:
            f.write(SAMPLE_TEXT)
        try:
            os.symlink(real, self.path)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("シンボリックリンクを作れない")
        nc.save_config_value(self.path, "hint_style", "cyber")
        self.assertTrue(os.path.islink(self.path))
        with open(real, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), SAMPLE_TEXT.replace('"hint_style": "tactical"', '"hint_style": "cyber"'))

    @unittest.skipIf(os.name == "nt", "Windows にはファイルの権限ビットがない")
    def test_created_file_mode_follows_umask(self):
        old = os.umask(0o022)
        try:
            nc.save_config_value(self.path, "show_hints", False)
        finally:
            os.umask(old)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o666 & ~0o022)

    def test_same_value_does_not_rewrite(self):
        self.write(SAMPLE_TEXT)
        os.utime(self.path, ns=(1_000_000_000, 1_000_000_000))
        before = os.stat(self.path).st_mtime_ns
        nc.save_config_value(self.path, "hint_style", "tactical")
        self.assertEqual(os.stat(self.path).st_mtime_ns, before)
        self.assertEqual(self.read(), SAMPLE_TEXT)
        self.assertEqual(os.listdir(self.dir.name), ["layers.json"])

    def test_duplicate_key_changes_last(self):
        self.write('{\n  "show_dpi": true,\n  "show_dpi": false\n}\n')
        nc.save_config_value(self.path, "show_dpi", True)
        self.assertEqual(self.read(), '{\n  "show_dpi": true,\n  "show_dpi": true\n}\n')

    def test_append_with_blank_line_before_brace(self):
        self.write('{\n  "a": 1\n\n}\n')
        nc.save_config_value(self.path, "show_dpi", False)
        data = json.loads(self.read())
        self.assertEqual(data, {"a": 1, "show_dpi": False})

    def test_append_to_single_line_file(self):
        self.write('{"a": 1}')
        nc.save_config_value(self.path, "show_dpi", False)
        self.assertEqual(json.loads(self.read()), {"a": 1, "show_dpi": False})
        nc.load_config(self.path)

    def test_write_failure_cleans_up(self):
        self.write(SAMPLE_TEXT)
        with mock.patch.object(nc.os, "replace", side_effect=OSError("boom")):
            with self.assertRaises(nc.ConfigError):
                nc.save_config_value(self.path, "hint_style", "cyber")
        self.assertEqual(self.read(), SAMPLE_TEXT)
        self.assertEqual(os.listdir(self.dir.name), ["layers.json"])

    def test_non_os_error_also_cleans_up(self):
        self.write(SAMPLE_TEXT)
        with mock.patch.object(nc.os, "replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                nc.save_config_value(self.path, "hint_style", "cyber")
        self.assertEqual(os.listdir(self.dir.name), ["layers.json"])


class Loading(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "layers.json")

    def tearDown(self):
        self.dir.cleanup()

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)
        # 更新時刻の分解能が粗い環境でも変更を確実に検知させる
        stamp = time.time() + self.bump
        os.utime(self.path, (stamp, stamp))
        self.bump += 2

    bump = 2

    def test_missing_file_gives_defaults(self):
        cfg = nc.load_config(self.path)
        self.assertEqual(cfg.hint_style, "tactical")
        self.assertEqual(cfg.hints, {})

    def test_load(self):
        self.write(json.dumps({"hint_style": "sumi", "hints": {"1": [["M1", "コピー"]]}}))
        cfg = nc.load_config(self.path)
        self.assertEqual(cfg.hint_style, "sumi")
        self.assertEqual(cfg.hints[1], (("M1", "コピー"),))

    def test_broken_json_raises(self):
        self.write("{ not json")
        with self.assertRaises(nc.ConfigError):
            nc.load_config(self.path)
        self.write("[1, 2]")
        with self.assertRaises(nc.ConfigError):
            nc.load_config(self.path)

    def test_watcher_detects_change(self):
        self.write(json.dumps({"hint_style": "plain"}))
        w = nc.ConfigWatcher(self.path)
        self.assertIsNone(w.poll())
        self.write(json.dumps({"hint_style": "cyber"}))
        cfg = w.poll()
        self.assertEqual(cfg.hint_style, "cyber")
        self.assertIsNone(w.poll())
        self.assertIsNone(w.take_error())

    def test_watcher_keeps_quiet_on_broken_json(self):
        self.write(json.dumps({"hint_style": "plain"}))
        w = nc.ConfigWatcher(self.path)
        self.write("{ broken")
        self.assertIsNone(w.poll())
        err = w.take_error()
        self.assertIsInstance(err, str)
        self.assertIsNone(w.take_error())  # 1回だけ返す
        self.assertIsNone(w.poll())        # 同じ壊れたファイルを繰り返し報告しない
        self.assertIsNone(w.take_error())
        self.write(json.dumps({"hint_style": "sumi"}))
        self.assertEqual(w.poll().hint_style, "sumi")

    def test_watcher_sees_file_appear(self):
        w = nc.ConfigWatcher(self.path)
        self.assertIsNone(w.poll())
        self.write(json.dumps({"hint_style": "cyber"}))
        self.assertEqual(w.poll().hint_style, "cyber")


if __name__ == "__main__":
    unittest.main()
