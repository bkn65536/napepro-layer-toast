"""メニューからの設定変更の単体テスト。

    python3 -m unittest discover -s tests -v

macOS 版のテストは PyObjC がない環境では飛ばす。
"""
import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import napepro_common as nc  # noqa: E402

try:
    import napepro_toast as toast_mac  # noqa: E402
except ImportError:
    toast_mac = None

import queue  # noqa: E402

import napepro_toast_win as toast_win  # noqa: E402
import napepro_hud_win as hud_win  # noqa: E402


class FakeTrayItem:
    """pystray.MenuItem の代わり。受け取った引数を覚える"""

    def __init__(self, text, action, checked=None, radio=False, enabled=True):
        self.text = text
        self.action = action
        self.checked = checked
        self.radio = radio
        self.enabled = enabled


class FakeTrayMenu:
    SEPARATOR = object()

    def __init__(self, *items):
        self.items = items


FAKE_PYSTRAY = types.SimpleNamespace(MenuItem=FakeTrayItem, Menu=FakeTrayMenu)

START_TEXT = '{\n  "hint_style": "tactical",\n  "show_dpi": false\n}\n'


class FakeCtl:
    """メニューから呼ばれる Controller の代わり"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.saved = []

    def set_value(self, key, value):
        self.saved.append((key, value))


class FakeHuds:
    def __init__(self):
        self.applied = []

    def apply_config(self, cfg):
        self.applied.append(cfg)


class FakeDeviceHuds:
    """デバイスからの通知を受け取る HintGroup の代わり"""

    def __init__(self):
        self.layers = []
        self.batteries = []

    def set_layer(self, layer):
        self.layers.append(layer)

    def set_battery(self, percent):
        self.batteries.append(percent)


class FakeAppHuds:
    """前面のアプリを受け取る HintGroup の代わり"""

    def __init__(self):
        self.app = None
        self.apps = []

    def set_app(self, app):
        self.app = app
        self.apps.append(app)


FINDER = nc.FrontApp(ids=("com.apple.finder", "Finder"), name="Finder", ident="com.apple.finder")


class FakeRunningApp:
    """NSRunningApplication の代わり"""

    def __init__(self, bundle, name, pid=99999):
        self._bundle = bundle
        self._name = name
        self._pid = pid

    def bundleIdentifier(self):
        return self._bundle

    def localizedName(self):
        return self._name

    def processIdentifier(self):
        return self._pid


def entry_count():
    return sum(1 if isinstance(item, nc.MenuToggle) else len(item.options)
               for item in nc.MENU_ITEMS if item is not None)


class ConfigFileCase(unittest.TestCase):
    """一時フォルダーの layers.json を使うテストの土台"""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "layers.json")
        self.write(START_TEXT)
        self.huds = FakeHuds()
        self.toast = types.SimpleNamespace(mode=None, duration=None)

    def tearDown(self):
        self.dir.cleanup()

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()


@unittest.skipIf(toast_mac is None, "PyObjC がない")
class MacMenu(unittest.TestCase):
    def setUp(self):
        self.ctl = FakeCtl(nc.parse_config({"hint_style": "sumi", "show_dpi": False}))
        self.huds = FakeAppHuds()
        self.actions = toast_mac.AppActions.alloc().init()
        self.actions.ctl = self.ctl
        self.actions.huds = self.huds
        self.menu = toast_mac.build_menu(self.actions)

    def item(self, key, value):
        for item, k, v, _ in self.actions.menu_entries:
            if (k, v) == (key, value):
                return item
        raise AssertionError(f"{key}={value!r} の項目がない")

    def test_every_option_has_an_item(self):
        self.assertEqual(len(self.actions.menu_entries), entry_count())
        titles = [self.menu.itemAtIndex_(i).title() for i in range(self.menu.numberOfItems())]
        self.assertEqual(titles[0], "前面のアプリ: 不明")
        self.assertTrue(self.menu.itemAtIndex_(1).isSeparatorItem())
        self.assertEqual(titles[2], "ヒントを表示")
        self.assertEqual(titles[-1], "Quit Nape Pro Toast")

    def test_choice_saves_value(self):
        self.actions.menuSelect_(self.item("hint_style", "cyber"))
        self.assertEqual(self.ctl.saved, [("hint_style", "cyber")])

    def test_toggle_saves_inverse(self):
        self.actions.menuSelect_(self.item("show_dpi", True))    # 今は false なので true を保存
        self.assertEqual(self.ctl.saved, [("show_dpi", True)])

    def test_states_follow_config(self):
        self.actions.menuNeedsUpdate_(self.menu)
        self.assertEqual(self.item("hint_style", "sumi").state(), 1)
        self.assertEqual(self.item("hint_style", "tactical").state(), 0)
        self.assertEqual(self.item("show_dpi", True).state(), 0)
        self.assertEqual(self.item("show_hints", True).state(), 1)

    def test_app_item_unknown_is_disabled(self):
        self.assertFalse(self.menu.autoenablesItems())  # 選べるかどうかを自分で決める
        self.actions.menuNeedsUpdate_(self.menu)
        item = self.menu.itemAtIndex_(0)
        self.assertEqual(item.title(), "前面のアプリ: 不明")
        self.assertFalse(item.isEnabled())

    def test_app_item_follows_front_app(self):
        self.huds.app = FINDER
        self.actions.menuNeedsUpdate_(self.menu)
        item = self.menu.itemAtIndex_(0)
        self.assertEqual(item.title(), "前面のアプリ: Finder（com.apple.finder）")
        self.assertTrue(item.isEnabled())

    def test_app_item_copies_ident(self):
        self.huds.app = FINDER
        with mock.patch.object(toast_mac, "copy_to_pasteboard") as copy:
            self.actions.copyApp_(self.menu.itemAtIndex_(0))
        copy.assert_called_once_with("com.apple.finder")

    def test_copy_without_app_does_nothing(self):
        with mock.patch.object(toast_mac, "copy_to_pasteboard") as copy:
            self.actions.copyApp_(self.menu.itemAtIndex_(0))
        copy.assert_not_called()


@unittest.skipIf(toast_mac is None, "PyObjC がない")
class MacFrontApp(unittest.TestCase):
    def setUp(self):
        self.huds = FakeAppHuds()
        self.actions = toast_mac.AppActions.alloc().init()
        self.actions.huds = self.huds

    def activate(self, running):
        note = types.SimpleNamespace(userInfo=lambda: {toast_mac.NSWorkspaceApplicationKey: running})
        self.actions.appActivated_(note)

    def test_activation_sets_front_app(self):
        self.activate(FakeRunningApp("com.apple.finder", "Finder"))
        self.assertEqual(self.huds.apps, [FINDER])

    def test_own_process_is_ignored(self):
        self.activate(FakeRunningApp("org.python.python", "Python", pid=os.getpid()))
        self.assertEqual(self.huds.apps, [])

    def test_app_without_bundle_id(self):
        self.activate(FakeRunningApp(None, "MyTool"))
        self.assertEqual(self.huds.apps, [nc.FrontApp(ids=("MyTool",), name="MyTool", ident="MyTool")])

    def test_app_without_bundle_id_and_name(self):
        self.activate(FakeRunningApp(None, None))
        self.assertEqual(self.huds.apps, [None])


@unittest.skipIf(toast_mac is None, "PyObjC がない")
class MacBattery(unittest.TestCase):
    def make(self):
        self.huds = FakeDeviceHuds()
        return toast_mac.Controller(nc.parse_config({}), None, None, self.huds, None)

    def test_battery_is_smoothed(self):
        ctl = self.make()
        for percent in (90, 92, 89):
            ctl.on_battery(percent)
        self.assertEqual(self.huds.batteries, [90, 90, 89])

    def test_disconnect_clears_battery(self):
        ctl = self.make()
        ctl.on_battery(90)
        ctl.on_disconnect()
        self.assertEqual(self.huds.batteries, [90, None])
        self.assertEqual(self.huds.layers, [None])
        ctl.on_battery(50)
        self.assertEqual(self.huds.batteries[-1], 50)   # 切断前の値は残らない


@unittest.skipIf(toast_mac is None, "PyObjC がない")
class MacSetValue(ConfigFileCase):
    def make(self):
        return toast_mac.Controller(nc.load_config(self.path), nc.ConfigWatcher(self.path),
                                    self.toast, self.huds, None)

    def test_saves_and_applies_at_once(self):
        ctl = self.make()
        with mock.patch.object(toast_mac.AppHelper, "callLater") as later:
            ctl.set_value("hint_style", "cyber")
        self.assertEqual(ctl.cfg.hint_style, "cyber")
        self.assertEqual(self.huds.applied[-1].hint_style, "cyber")
        self.assertEqual(self.read(), START_TEXT.replace('"tactical"', '"cyber"'))
        later.assert_not_called()       # 読み直しの予約を増やさない

    def test_broken_file_keeps_config(self):
        ctl = self.make()
        self.write("{ broken")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ctl.set_value("hint_style", "cyber")
        self.assertIn("! メニューの変更を保存できません:", out.getvalue())
        self.assertEqual(ctl.cfg.hint_style, "tactical")
        self.assertEqual(self.huds.applied, [])
        self.assertEqual(self.read(), "{ broken")


class WinTray(unittest.TestCase):
    def setUp(self):
        self.q = queue.Queue()
        self.cfg = nc.parse_config({"hint_display": "all", "show_hints": False})
        self.items = toast_win.tray_items(FAKE_PYSTRAY, self.q, lambda: self.cfg)

    def top(self, label):
        return next(item for item in self.items if item is not FakeTrayMenu.SEPARATOR and item.text == label)

    def test_top_level_follows_menu_items(self):
        expected = [FakeTrayMenu.SEPARATOR if item is None else item.label for item in nc.MENU_ITEMS]
        actual = [item if item is FakeTrayMenu.SEPARATOR else item.text for item in self.items]
        self.assertEqual(actual, expected)

    def test_choice_is_radio_submenu(self):
        submenu = self.top("ヒントを出す画面").action
        self.assertIsInstance(submenu, FakeTrayMenu)
        labels = [item.text for item in submenu.items]
        self.assertEqual(labels, ["メイン", "ポインタのある画面", "ポインタに追従", "全部の画面"])
        everything = submenu.items[3]
        self.assertTrue(everything.radio)
        self.assertTrue(everything.checked(everything))
        self.assertFalse(submenu.items[0].checked(submenu.items[0]))
        everything.action()
        self.assertEqual(self.q.get_nowait(), ("set", ("hint_display", "all")))

    def test_toggle_puts_inverse(self):
        item = self.top("ヒントを表示")
        self.assertFalse(item.checked(item))
        item.action()
        self.assertEqual(self.q.get_nowait(), ("set", ("show_hints", True)))

    def test_checked_reads_current_config(self):
        item = self.top("ヒントを表示")
        self.cfg = nc.parse_config({})      # 設定を読み直した後の状態
        self.assertTrue(item.checked(item))


CODE = nc.FrontApp(ids=("Code.exe",), name="Code.exe", ident="Code.exe")


class WinForeground(unittest.TestCase):
    def test_no_window(self):
        self.assertTrue(hud_win.ignore_foreground(None, 0, 100))

    def test_own_process(self):
        self.assertTrue(hud_win.ignore_foreground("TkTopLevel", 100, 100))

    def test_taskbar_and_tray(self):
        for cls in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
                    "TopLevelWindowForOverflowXamlIsland"):
            with self.subTest(cls=cls):
                self.assertTrue(hud_win.ignore_foreground(cls, 200, 100))

    def test_normal_window(self):
        self.assertFalse(hud_win.ignore_foreground("Chrome_WidgetWin_1", 200, 100))


class WinAppItem(unittest.TestCase):
    def setUp(self):
        self.q = queue.Queue()
        self.app = None
        self.items = toast_win.app_items(FAKE_PYSTRAY, self.q, lambda: self.app)

    def test_text_follows_front_app(self):
        self.assertEqual(len(self.items), 2)
        self.assertIs(self.items[1], FakeTrayMenu.SEPARATOR)
        item = self.items[0]
        self.assertEqual(item.text(item), "前面のアプリ: 不明")
        self.app = CODE
        self.assertEqual(item.text(item), "前面のアプリ: Code.exe")

    def test_enabled_follows_front_app(self):
        item = self.items[0]
        self.assertFalse(item.enabled(item))
        self.app = CODE
        self.assertTrue(item.enabled(item))

    def test_select_puts_copy_app(self):
        self.items[0].action()
        self.assertEqual(self.q.get_nowait(), ("copy_app", None))


class WinCheckFrontApp(unittest.TestCase):
    def test_change_reaches_huds_and_tray(self):
        huds = FakeAppHuds()
        changed = []
        toast_win.check_front_app(huds, lambda previous: CODE, lambda: changed.append(True))
        self.assertEqual(huds.apps, [CODE])
        self.assertEqual(changed, [True])
        seen = []

        def read_app(previous):
            seen.append(previous)
            return CODE

        toast_win.check_front_app(huds, read_app, lambda: changed.append(True))
        self.assertEqual(seen, [CODE])          # 直前のアプリを渡す（無視する窓のときに保つため）
        self.assertEqual(huds.apps, [CODE])     # 同じアプリなら何もしない
        self.assertEqual(changed, [True])

    def test_unknown_to_unknown_does_nothing(self):
        huds = FakeAppHuds()
        changed = []
        toast_win.check_front_app(huds, lambda previous: None, lambda: changed.append(True))
        self.assertEqual(huds.apps, [])
        self.assertEqual(changed, [])


class WinCopyApp(unittest.TestCase):
    def make(self, app):
        huds = FakeAppHuds()
        huds.app = app
        ctl = toast_win.Controller(nc.parse_config({}), None, None, huds, None)
        self.copied = []
        ctl.copy_text = self.copied.append
        return ctl

    def test_copy_app_copies_ident(self):
        self.make(CODE).handle("copy_app", None)
        self.assertEqual(self.copied, ["Code.exe"])

    def test_copy_app_without_app_does_nothing(self):
        self.make(None).handle("copy_app", None)
        self.assertEqual(self.copied, [])


class WinBattery(unittest.TestCase):
    def make(self):
        self.huds = FakeDeviceHuds()
        return toast_win.Controller(nc.parse_config({}), None, None, self.huds, None)

    def test_battery_is_smoothed(self):
        ctl = self.make()
        for percent in (90, 92, 89):
            ctl.handle("battery", percent)
        self.assertEqual(self.huds.batteries, [90, 90, 89])

    def test_disconnect_clears_battery(self):
        ctl = self.make()
        ctl.handle("battery", 90)
        ctl.handle("disconnect", None)
        self.assertEqual(self.huds.batteries, [90, None])
        self.assertEqual(self.huds.layers, [None])
        ctl.handle("battery", 50)
        self.assertEqual(self.huds.batteries[-1], 50)   # 切断前の値は残らない


class WinSetValue(ConfigFileCase):
    def make(self):
        return toast_win.Controller(nc.load_config(self.path), nc.ConfigWatcher(self.path),
                                    self.toast, self.huds, None)

    def test_set_message_saves_and_applies(self):
        ctl = self.make()
        ctl.handle("set", ("hint_style", "cyber"))
        self.assertEqual(ctl.cfg.hint_style, "cyber")
        self.assertEqual(self.huds.applied[-1].hint_style, "cyber")
        self.assertEqual(self.read(), START_TEXT.replace('"tactical"', '"cyber"'))

    def test_broken_file_keeps_config(self):
        ctl = self.make()
        self.write("{ broken")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ctl.handle("set", ("hint_style", "cyber"))
        self.assertIn("! メニューの変更を保存できません:", out.getvalue())
        self.assertEqual(ctl.cfg.hint_style, "tactical")
        self.assertEqual(self.read(), "{ broken")

    def test_on_reload_fires_after_set(self):
        ctl = self.make()
        ctl.on_reload = mock.Mock()
        ctl.handle("set", ("hint_style", "cyber"))
        ctl.on_reload.assert_called_once_with()

    def test_on_reload_fires_after_hand_edit(self):
        ctl = self.make()
        ctl.on_reload = mock.Mock()
        self.write(START_TEXT.replace('"tactical"', '"cyber"'))
        st = os.stat(self.path)
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        ctl.poll_config()
        self.assertEqual(ctl.cfg.hint_style, "cyber")
        ctl.on_reload.assert_called_once_with()

    def test_on_reload_not_fired_when_save_fails(self):
        ctl = self.make()
        ctl.on_reload = mock.Mock()
        self.write("{ broken")
        with contextlib.redirect_stdout(io.StringIO()):
            ctl.handle("set", ("hint_style", "cyber"))
        ctl.on_reload.assert_not_called()

    def test_on_reload_defaults_to_none(self):
        self.assertIsNone(self.make().on_reload)


if __name__ == "__main__":
    unittest.main()
