#!/usr/bin/env python3
"""
Nape Pro Layer Toast (Windows)

Nape Pro のレイヤー切替を Raw HID で受け取り、画面下中央にトースト表示する常駐ツール。
layers.json に hints を書くと、今いるレイヤーのボタン割り当てを画面右端に表示し続ける。

準備 (python.org の Python 3.9+ を想定。tkinter は標準添付):
    pip install hidapi

起動:
    pythonw napepro_toast_win.py            # コンソールなしで常駐
    python  napepro_toast_win.py --debug    # ログを見ながら試す
    python  napepro_toast_win.py --demo     # デバイスなしで見た目を確認する

同じフォルダに napepro_common.py と napepro_hud_win.py が必要。

終了:
    タスクトレイの NP アイコンから、ヒントの表示・スタイル・表示位置・表示する画面などの切り替えと Quit（pystray + pillow を入れた場合。切り替えは layers.json に保存する）
    それ以外はタスクマネージャーで python/pythonw を終了

設定 (layers.json): mac 版と共通。保存するたびに読み直すので、再起動は要らない。
"""
import argparse
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

try:
    import hid  # pip install hidapi
except ImportError:
    hid = None

from napepro_common import (
    GESTURE_LAYER, HOVER_POLL, KEYCHRON_VID, RAW_USAGE_PAGE, SCROLL_LAYER,
    MENU_ITEMS, BatteryMeter, ConfigError, ConfigWatcher, DeviceState, HintGroup, MenuToggle, ToastGroup,
    dpi_changed, dpi_text, duration_arg, front_app_label, last_battery, last_state, load_config, parse_config, pick_raw_device, save_config_value,
    toast_text,
)
from napepro_hud_win import HintHUD, foreground_app, screen_infos

DEMO_INTERVAL_MS = 2500     # --demo でレイヤーを切り替える間隔

DEBUG = False


def log(*a):
    if DEBUG:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- HID

def find_raw_device():
    """Raw HID インターフェースを探し、(製品名, パス) を返す。見つからなければ None"""
    found = [(d.get("product_string") or "", d["path"])
             for d in hid.enumerate(KEYCHRON_VID, 0) if d.get("usage_page") == RAW_USAGE_PAGE]
    return pick_raw_device(found)


def hid_loop(q):
    """デバイスからの通知を ("connect" | "layer" | "dpi" | "battery" | "disconnect", 値) として q に積む

    値は "layer" ならレイヤー番号、"dpi" なら 0 始まりの DPI の段階、"battery" なら残量（%）、それ以外は None。
    """
    waiting = False
    while True:
        device = find_raw_device()
        if not device:
            if not waiting:
                log("device not found; waiting (USB or 2.4GHz receiver, not Bluetooth)")
                waiting = True
            time.sleep(2)
            continue
        waiting = False
        product, path = device
        dev = hid.device()
        try:
            dev.open_path(path)
        except OSError as e:
            log("open failed:", e)
            time.sleep(5)
            continue
        log("connected:", product)
        q.put(("connect", None))
        # 接続直後はレイヤー 0 にいるものとして扱う（on_connect と同じ前提）。DPI の段階はまだ分からない
        prev = DeviceState(layer=0, dpi=None)
        try:
            while True:
                report = dev.read(64, timeout_ms=500)
                if not report:
                    continue
                # 直後に連続して来るレポートをまとめ、最後の状態通知（a3）と最後の残量（a7 30）だけ使う
                reports = [report]
                while True:
                    more = dev.read(64, timeout_ms=25)
                    if not more:
                        break
                    reports.append(more)
                for r in reports:
                    log("report:", " ".join(f"{b:02x}" for b in r[:8]))
                battery = last_battery(reports)
                if battery is not None:
                    q.put(("battery", battery))
                state = last_state(reports)
                if state is None:
                    continue
                if prev is None or state.layer != prev.layer:
                    q.put(("layer", state.layer))
                elif dpi_changed(prev, state):
                    q.put(("dpi", state.dpi))
                prev = state
        except OSError as e:
            log("disconnected:", e)
        finally:
            dev.close()
        q.put(("disconnect", None))
        time.sleep(1)


# ---------------------------------------------------------------- toast

class Toast:
    FADE_STEPS = 12
    FADE_MS = 30

    def __init__(self, root, duration):
        self.root = root
        self.duration = duration
        self.after_id = None
        self.win = tk.Toplevel(root)
        w = self.win
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.attributes("-alpha", 0.0)
        w.configure(bg="#141414")
        self.font = tkfont.Font(family="Segoe UI", size=18, weight="bold")
        self.label = tk.Label(w, text="", font=self.font, fg="white", bg="#141414", padx=28, pady=14)
        self.label.pack()
        w.withdraw()

    def show(self, text, work):
        if self.after_id:
            self.root.after_cancel(self.after_id)
            self.after_id = None
        self.label.config(text=text)
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        x0, y0, area_w, area_h = work
        x = int(x0 + (area_w - w) // 2)
        y = int(y0 + area_h - h - 62)  # 従来（画面下端から 110px、タスクバー 48px を想定）とほぼ同じ高さ
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.attributes("-alpha", 0.92)
        self.win.deiconify()
        self.win.lift()
        self.after_id = self.root.after(int(self.duration * 1000), self._fade, self.FADE_STEPS)

    def _fade(self, step):
        if step <= 0:
            self.win.withdraw()
            self.after_id = None
            return
        self.win.attributes("-alpha", 0.92 * step / self.FADE_STEPS)
        self.after_id = self.root.after(self.FADE_MS, self._fade, step - 1)

    def close(self):
        """窓を閉じる。フェードの予約も取り消す"""
        if self.after_id:
            self.root.after_cancel(self.after_id)
            self.after_id = None
        self.win.destroy()


def _set_action(q, key, value):
    def action():
        q.put(("set", (key, value)))
    return action


def _toggle_action(q, get_cfg, key):
    def action():
        q.put(("set", (key, not getattr(get_cfg(), key))))
    return action


def _is_value(get_cfg, key, value):
    def checked(_item):
        return getattr(get_cfg(), key) == value
    return checked


def tray_items(pystray, q, get_cfg):
    """MENU_ITEMS からトレイのメニュー項目を作る（Quit は含めない）

    pystray のメニュー処理はトレイのスレッドで動くので、ここではファイルに触れず、
    キューに ("set", (キー, 値)) を入れるだけにする。保存は Tk のスレッドで行う。
    action は引数なしの関数にする（pystray は引数の数を見て渡し方を変えるため、既定値付きの lambda は使わない）。
    """
    items = []
    for entry in MENU_ITEMS:
        if entry is None:
            items.append(pystray.Menu.SEPARATOR)
        elif isinstance(entry, MenuToggle):
            items.append(pystray.MenuItem(entry.label, _toggle_action(q, get_cfg, entry.key),
                                          checked=_is_value(get_cfg, entry.key, True)))
        else:
            submenu = [pystray.MenuItem(label, _set_action(q, entry.key, value),
                                        checked=_is_value(get_cfg, entry.key, value), radio=True)
                       for value, label in entry.options]
            items.append(pystray.MenuItem(entry.label, pystray.Menu(*submenu)))
    return items


def _app_label(get_app):
    def text(_item):
        return front_app_label(get_app())
    return text


def _app_known(get_app):
    def enabled(_item):
        return get_app() is not None
    return enabled


def _copy_app_action(q):
    def action():
        q.put(("copy_app", None))
    return action


def app_items(pystray, q, get_app):
    """トレイのメニューの先頭に置く、前面のアプリの項目と区切り線

    表示と選べるかどうかは開くたびに get_app() から決める。選ばれたらキューに ("copy_app", None) を入れ、
    Tk のスレッドでクリップボードに写す（トレイのスレッドでは Tk に触れない）。
    """
    return [pystray.MenuItem(_app_label(get_app), _copy_app_action(q), enabled=_app_known(get_app)),
            pystray.Menu.SEPARATOR]


def check_front_app(huds, read_app, on_change):
    """前面のアプリを確かめ、変わっていればヒントに伝えて on_change を呼ぶ（Tk のスレッドで呼ぶ）

    read_app(previous) は直前のアプリを受け取り、今のアプリを返す（無視する窓のときは previous を返す）。
    """
    app = read_app(huds.app)
    if app != huds.app:
        huds.set_app(app)
        if on_change is not None:
            on_change()


def setup_tray(root, q, get_cfg, get_app):
    """pystray があればトレイアイコンを出す（任意）。前面のアプリの表示、設定の切り替えと終了のメニューを付ける"""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    img = Image.new("RGB", (64, 64), "#141414")
    d = ImageDraw.Draw(img)
    d.rectangle((8, 8, 56, 56), outline="white", width=4)
    d.text((18, 22), "NP", fill="white")
    menu = pystray.Menu(*app_items(pystray, q, get_app), *tray_items(pystray, q, get_cfg), pystray.Menu.SEPARATOR,
                        pystray.MenuItem("Quit", lambda: root.after(0, root.destroy)))
    icon = pystray.Icon("napepro-toast", img, "Nape Pro Toast", menu=menu)
    threading.Thread(target=icon.run, daemon=True).start()
    return icon


# ---------------------------------------------------------------- controller

def report_warnings(cfg):
    for warning in cfg.warnings:
        print("! 設定:", warning, flush=True)


class Controller:
    """デバイスからの通知と設定の変更を、トーストとヒント窓に伝える"""

    def __init__(self, cfg, watcher, toast, hud, duration_override):
        self.cfg = cfg
        self.watcher = watcher
        self.toast = toast
        self.hud = hud
        self.duration_override = duration_override
        self.meter = BatteryMeter()     # バッテリー残量の揺れをならす
        self.on_reload = None    # 設定を読み直したあとに呼ぶ（トレイのチェック表示の更新用）
        self.copy_text = None    # 文字列をクリップボードに写す（main で Tk のクリップボードにつなぐ）

    def handle(self, kind, value):
        if kind == "connect":
            # デバイスは変更時しか通知しないので、接続直後はレイヤー 0 にいるものとして扱う
            self.hud.set_layer(0)
        elif kind == "disconnect":
            self.hud.set_layer(None)
            self.meter.reset()
            self.hud.set_battery(None)
        elif kind == "layer":
            if self.cfg.show_gesture_scroll or value not in (GESTURE_LAYER, SCROLL_LAYER):
                self.toast.show(toast_text(self.cfg, value))
            self.hud.set_layer(value)
        elif kind == "dpi":
            if self.cfg.show_dpi:
                self.toast.show(dpi_text(value))
        elif kind == "battery":
            self.meter.add(value)
            self.hud.set_battery(self.meter.value)
        elif kind == "set":
            self.set_value(*value)
        elif kind == "copy_app":
            app = self.hud.app
            if app is not None and self.copy_text is not None:
                self.copy_text(app.ident)

    def set_value(self, key, value):
        """メニューで選んだ値を layers.json に保存し、すぐに反映する（Tk のスレッドで呼ぶ）"""
        try:
            save_config_value(self.watcher.path, key, value)
        except ConfigError as e:
            print("! メニューの変更を保存できません:", e, flush=True)
            return
        self.poll_config()

    def poll_config(self):
        cfg = self.watcher.poll()
        error = self.watcher.take_error()
        if error:
            print("! 設定を読めないので、直前の設定のまま続けます:", error, flush=True)
        if cfg is not None:
            log("config reloaded")
            report_warnings(cfg)
            self.cfg = cfg
            self.toast.mode = cfg.toast_display
            self.toast.duration = self.duration_override if self.duration_override is not None else cfg.duration
            self.hud.apply_config(cfg)
            if self.on_reload is not None:
                self.on_reload()


# ---------------------------------------------------------------- main

def main():
    global DEBUG
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "layers.json"))
    ap.add_argument("--duration", type=duration_arg, default=None)
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--demo", action="store_true", help="デバイスなしでレイヤーを順に切り替え、見た目を確認する")
    args = ap.parse_args()
    DEBUG = args.debug

    if hid is None and not args.demo:
        sys.exit("hidapi が見つかりません。`pip install hidapi` を実行してください。")

    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        print(f"! {e}\n  既定の設定で起動します。直して保存すれば読み直します", flush=True)
        cfg = parse_config({})
    report_warnings(cfg)
    watcher = ConfigWatcher(args.config)
    duration = args.duration if args.duration is not None else cfg.duration

    root = tk.Tk()
    root.withdraw()
    def get_screens():
        return screen_infos(root)

    toasts = ToastGroup(cfg.toast_display, duration, lambda d: Toast(root, d), get_screens, root.winfo_pointerxy)
    huds = HintGroup(cfg, lambda c, work: HintHUD(root, c, work), get_screens, root.winfo_pointerxy)
    ctl = Controller(cfg, watcher, toasts, huds, args.duration)
    q = queue.Queue()
    tray = setup_tray(root, q, lambda: ctl.cfg, lambda: huds.app)
    if tray is not None:
        ctl.on_reload = tray.update_menu

    def copy_text(text):
        root.clipboard_clear()
        root.clipboard_append(text)
    ctl.copy_text = copy_text
    own_pid = os.getpid()

    # どちらも途中で例外が起きても止まらないよう、次回の予約を finally で行う
    # （例外そのものは Tk が標準エラーに出す）
    def poll():
        try:
            while True:
                ctl.handle(*q.get_nowait())
        except queue.Empty:
            pass
        finally:
            root.after(30, poll)

    def poll_config():
        try:
            try:
                ctl.poll_config()
            finally:
                huds.screens_changed()
        finally:
            root.after(1000, poll_config)

    def poll_pointer():
        try:
            try:
                huds.poll_pointer()
            finally:
                check_front_app(huds, lambda previous: foreground_app(previous, own_pid),
                                tray.update_menu if tray is not None else None)
        finally:
            root.after(int(HOVER_POLL * 1000), poll_pointer)

    def demo_step(i):
        """デバイスなしで、ヒントのあるレイヤーを順に切り替える（最後に一度消す）"""
        layers = sorted(ctl.cfg.hints)
        if ctl.meter.value is None:
            ctl.handle("battery", 80)   # デモでも電池の表示を見られるように、仮の残量を渡す（切断のあとも渡し直す）
        if not layers:
            if i == 0:
                print("! 設定に hints がないので、ヒントは表示されません", flush=True)
            ctl.handle("layer", i % 2)
        elif i % (len(layers) + 1) == len(layers):
            ctl.handle("disconnect", None)
        else:
            ctl.handle("layer", layers[i % (len(layers) + 1)])
        root.after(DEMO_INTERVAL_MS, demo_step, i + 1)

    if args.demo:
        root.after(500, demo_step, 0)
    else:
        threading.Thread(target=hid_loop, args=(q,), daemon=True).start()
    root.after(30, poll)
    root.after(1000, poll_config)
    root.after(int(HOVER_POLL * 1000), poll_pointer)
    try:
        root.mainloop()
    finally:
        if tray:
            tray.stop()


if __name__ == "__main__":
    main()
