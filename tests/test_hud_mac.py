"""macOS のヒント窓のスタイルの寸法のテスト（窓は作らない）"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import napepro_common as nc  # noqa: E402

try:
    import napepro_hud_mac as hud_mac  # noqa: E402
except ImportError:
    hud_mac = None

VIEW = nc.HintView(layer=1, number="01", daiji="壱", name="Navigation", color="#F2B13E",
                   rows=(("M1", "コピー"), ("M2", "ペースト")))


@unittest.skipIf(hud_mac is None, "PyObjC がない")
class BatteryLayout(unittest.TestCase):
    def test_size_does_not_depend_on_level(self):
        for name, cls in hud_mac.STYLE_CLASSES.items():
            with self.subTest(style=name):
                sizes = {cls(VIEW, 0.6, True, percent).size for percent in (None, 5, 92, 100)}
                self.assertEqual(len(sizes), 1)

    def test_hidden_battery_reserves_nothing(self):
        for name, cls in hud_mac.STYLE_CLASSES.items():
            with self.subTest(style=name):
                self.assertEqual(cls(VIEW, 0.6, False, 92).size, cls(VIEW, 0.6).size)

    def test_shown_battery_reserves_space(self):
        for name, cls in hud_mac.STYLE_CLASSES.items():
            with self.subTest(style=name):
                on = cls(VIEW, 0.6, True, None).size
                off = cls(VIEW, 0.6, False, None).size
                self.assertTrue(on[0] >= off[0] and on[1] >= off[1])
                self.assertNotEqual(on, off)
