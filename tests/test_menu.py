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
        self.actions = toast_mac.AppActions.alloc().init()
        self.actions.ctl = self.ctl
        self.menu = toast_mac.build_menu(self.actions)

    def item(self, key, value):
        for item, k, v, _ in self.actions.menu_entries:
            if (k, v) == (key, value):
                return item
        raise AssertionError(f"{key}={value!r} の項目がない")

    def test_every_option_has_an_item(self):
        self.assertEqual(len(self.actions.menu_entries), entry_count())
        titles = [self.menu.itemAtIndex_(i).title() for i in range(self.menu.numberOfItems())]
        self.assertEqual(titles[0], "ヒントを表示")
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


if __name__ == "__main__":
    unittest.main()
