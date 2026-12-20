"""hid_loop の単体テスト。偽の hidapi を渡し、レポートから正しく通知が出るかを確かめる。

    python3 -m unittest discover -s tests -v

macOS 版のテストは PyObjC がない環境では飛ばす。
"""
import os
import queue
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import napepro_toast as toast_mac  # noqa: E402
except ImportError:
    toast_mac = None
import napepro_toast_win as toast_win  # noqa: E402

# 接続直後にレイヤー 2（DPI 02）、直後に a7（バッテリー残量の報告 a7 30、92%）、続いて同じ状態のレイヤー 2、
# レイヤー 2 のまま DPI だけ 03 へ、最後にレイヤー 0（DPI 02）。
# 空のレポートは「続けて届いたレポートの区切り」を表す
READS = [
    [0xA3, 0x03, 0x02, 0x02, 0x5A], [0xA7, 0x30, 0x5C], [],
    [0xA3, 0x03, 0x02, 0x02, 0x5A], [],
    [0xA3, 0x03, 0x02, 0x03, 0x5A], [],
    [0xA3, 0x01, 0x02, 0x02, 0x5A], [],
]

# 接続直後、Base のまま DPI ボタンを押した（a3 01 02 03）。レイヤーは接続時の前提（0）と同じなので何も出さない
READS_DPI_FIRST_ON_BASE = [
    [0xA3, 0x01, 0x02, 0x03, 0x5A], [],
]

# デバイスは約 30 秒ごとに a7 30 だけを単独で送ってくる（a3 を含まないので状態は取れない）
READS_BATTERY_ONLY = [
    [0xA7, 0x30, 0x5C], [],
]


class StopLoop(Exception):
    """偽のレポートを読み切ったら hid_loop を抜ける"""


class FakeWinDevice:
    def __init__(self, reads=READS):
        self.reads = [list(r) for r in reads]

    def open_path(self, path):
        pass

    def read(self, size, timeout_ms):
        if not self.reads:
            raise StopLoop
        return self.reads.pop(0)

    def close(self):
        pass


class FakeWinHid:
    @staticmethod
    def device():
        return FakeWinDevice()


class WinHidLoop(unittest.TestCase):
    def setUp(self):
        self._saved = (toast_win.hid, toast_win.find_raw_device)
        toast_win.hid = FakeWinHid
        toast_win.find_raw_device = lambda: ("Fake", b"path")

    def tearDown(self):
        toast_win.hid, toast_win.find_raw_device = self._saved

    def test_layer_changes_are_queued(self):
        q = queue.Queue()
        with self.assertRaises(StopLoop):
            toast_win.hid_loop(q)
        items = []
        while not q.empty():
            items.append(q.get())
        self.assertEqual(items, [("connect", None), ("battery", 92), ("layer", 2), ("dpi", 3), ("layer", 0)])

    def test_dpi_press_right_after_connect_on_base_is_silent(self):
        class DpiFirstHid:
            @staticmethod
            def device():
                return FakeWinDevice(READS_DPI_FIRST_ON_BASE)

        toast_win.hid = DpiFirstHid
        q = queue.Queue()
        with self.assertRaises(StopLoop):
            toast_win.hid_loop(q)
        items = []
        while not q.empty():
            items.append(q.get())
        self.assertEqual(items, [("connect", None)])

    def test_battery_only_batch_is_queued(self):
        class BatteryOnlyHid:
            @staticmethod
            def device():
                return FakeWinDevice(READS_BATTERY_ONLY)

        toast_win.hid = BatteryOnlyHid
        q = queue.Queue()
        with self.assertRaises(StopLoop):
            toast_win.hid_loop(q)
        items = []
        while not q.empty():
            items.append(q.get())
        self.assertEqual(items, [("connect", None), ("battery", 92)])


class FakeMacLib:
    def __init__(self, reads=READS):
        self.reads = [bytes(r) for r in reads]

    def hid_open_path(self, path):
        return 1

    def hid_read_timeout(self, dev, buf, size, timeout):
        if not self.reads:
            raise StopLoop
        data = self.reads.pop(0)
        buf.raw = data.ljust(size, b"\0")
        return len(data)


@unittest.skipIf(toast_mac is None, "PyObjC がないので macOS 版は確かめない")
class MacHidLoop(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._saved = (toast_mac.find_raw_device, toast_mac.AppHelper.callAfter)
        toast_mac.find_raw_device = lambda lib: ("Fake", b"path")
        toast_mac.AppHelper.callAfter = lambda fn, *a: self.calls.append((fn.__name__, a))

    def tearDown(self):
        toast_mac.find_raw_device, toast_mac.AppHelper.callAfter = self._saved

    def test_layer_changes_are_dispatched(self):
        class Ctl:
            def on_connect(self): pass
            def on_layer(self, layer): pass
            def on_dpi(self, dpi): pass
            def on_battery(self, percent): pass

        with self.assertRaises(StopLoop):
            toast_mac.hid_loop(FakeMacLib(), Ctl())
        self.assertEqual(self.calls, [("on_connect", ()), ("on_battery", (92,)), ("on_layer", (2,)), ("on_dpi", (3,)), ("on_layer", (0,))])

    def test_dpi_press_right_after_connect_on_base_is_silent(self):
        class Ctl:
            def on_connect(self): pass
            def on_layer(self, layer): pass
            def on_dpi(self, dpi): pass
            def on_battery(self, percent): pass

        with self.assertRaises(StopLoop):
            toast_mac.hid_loop(FakeMacLib(READS_DPI_FIRST_ON_BASE), Ctl())
        self.assertEqual(self.calls, [("on_connect", ())])

    def test_battery_only_batch_is_dispatched(self):
        class Ctl:
            def on_connect(self): pass
            def on_layer(self, layer): pass
            def on_dpi(self, dpi): pass
            def on_battery(self, percent): pass

        with self.assertRaises(StopLoop):
            toast_mac.hid_loop(FakeMacLib(READS_BATTERY_ONLY), Ctl())
        self.assertEqual(self.calls, [("on_connect", ()), ("on_battery", (92,))])


if __name__ == "__main__":
    unittest.main()
