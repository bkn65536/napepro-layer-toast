#!/usr/bin/env python3
"""
Nape Pro Layer Toast (macOS)

Nape Pro のレイヤー切替を Raw HID で受け取り、画面下中央にトースト表示する常駐ツール。
layers.json に hints を書くと、今いるレイヤーのボタン割り当てを画面右端に表示し続ける。
メニューバーの NP から、ヒントの表示・スタイル・表示位置・表示する画面などを切り替えられる（layers.json に保存する）。

準備:
    brew install hidapi
    pip3 install pyobjc-framework-Cocoa      # Homebrew python なら --break-system-packages を付ける

起動:
    python3 napepro_toast.py
    python3 napepro_toast.py --config layers.json --duration 1.2
    python3 napepro_toast.py --demo          # デバイスなしで見た目を確認する

同じフォルダに napepro_common.py と napepro_hud_mac.py が必要。

設定 (layers.json):
    {
      "names": {"0": "Base", "1": "Nav", "8": "Gesture", "9": "Scroll"},
      "show_gesture_scroll": true,
      "duration": 1.0,
      "hints": {"1": [["M1", "コピー"], ["M2", "ペースト"]]},
      "hint_style": "tactical"
    }
設定ファイルは保存するたびに読み直すので、再起動は要らない。
"""
import argparse
import ctypes
import ctypes.util
import os
import sys
import threading
import time
import traceback

import objc
from AppKit import (
    NSApplication, NSApplicationDidChangeScreenParametersNotification, NSPanel, NSTextField, NSColor,
    NSFont, NSMenu, NSMenuItem, NSPasteboard, NSPasteboardTypeString,
    NSStatusBar, NSAnimationContext, NSBackingStoreBuffered, NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel, NSStatusWindowLevel, NSApplicationActivationPolicyAccessory,
    NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorStationary, NSVariableStatusItemLength,
    NSWorkspace, NSWorkspaceApplicationKey, NSWorkspaceDidActivateApplicationNotification,
)
from Foundation import NSMakeRect, NSNotificationCenter, NSObject, NSTimer
from PyObjCTools import AppHelper

from napepro_common import (
    GESTURE_LAYER, HOVER_POLL, KEYCHRON_VID, MENU_ITEMS, RAW_USAGE_PAGE, SCROLL_LAYER,
    BatteryMeter, ConfigError, ConfigWatcher, DeviceState, FrontApp, HintGroup, MenuToggle, ToastGroup,
    dpi_changed, dpi_text, duration_arg, front_app_label, last_battery, last_state, load_config, parse_config, pick_raw_device,
    save_config_value, toast_text,
)
from napepro_hud_mac import HintHUD, pointer_location, screen_infos

DEMO_INTERVAL = 2.5     # --demo でレイヤーを切り替える間隔（秒）

# ---------------------------------------------------------------- hidapi (ctypes)

class DeviceInfo(ctypes.Structure):
    pass


DeviceInfo._fields_ = [
    ("path", ctypes.c_char_p), ("vendor_id", ctypes.c_ushort), ("product_id", ctypes.c_ushort),
    ("serial_number", ctypes.c_wchar_p), ("release_number", ctypes.c_ushort),
    ("manufacturer_string", ctypes.c_wchar_p), ("product_string", ctypes.c_wchar_p),
    ("usage_page", ctypes.c_ushort), ("usage", ctypes.c_ushort), ("interface_number", ctypes.c_int),
    ("next", ctypes.POINTER(DeviceInfo)),
]


def load_hidapi():
    names = ["/opt/homebrew/lib/libhidapi.dylib", "/usr/local/lib/libhidapi.dylib"]
    found = ctypes.util.find_library("hidapi")
    if found:
        names.append(found)
    for name in names:
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    else:
        sys.exit("libhidapi が見つかりません。`brew install hidapi` を実行してください。")
    lib.hid_enumerate.argtypes = [ctypes.c_ushort, ctypes.c_ushort]
    lib.hid_enumerate.restype = ctypes.POINTER(DeviceInfo)
    lib.hid_free_enumeration.argtypes = [ctypes.POINTER(DeviceInfo)]
    lib.hid_open_path.argtypes = [ctypes.c_char_p]
    lib.hid_open_path.restype = ctypes.c_void_p
    lib.hid_read_timeout.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
    lib.hid_read_timeout.restype = ctypes.c_int
    lib.hid_close.argtypes = [ctypes.c_void_p]
    lib.hid_init()
    try:
        lib.hid_darwin_set_open_exclusive.argtypes = [ctypes.c_int]
        lib.hid_darwin_set_open_exclusive(0)
    except AttributeError:
        pass
    return lib


def find_raw_device(lib):
    """Raw HID インターフェースを探し、(製品名, パス) を返す。見つからなければ None"""
    head = lib.hid_enumerate(KEYCHRON_VID, 0)
    cur, found = head, []
    while cur:
        d = cur.contents
        if d.usage_page == RAW_USAGE_PAGE:
            found.append((d.product_string or "", d.path))
        cur = d.next
    lib.hid_free_enumeration(head)
    return pick_raw_device(found)


# ---------------------------------------------------------------- toast window

class Toast(NSObject):
    def initWithDuration_(self, duration):
        self = objc.super(Toast, self).init()
        if self is None:
            return None
        self.duration = duration
        self.timer = None
        self.hide_timer = None
        self.height = 64
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 200, self.height),
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered, False)
        p = self.panel
        p.setOpaque_(False)
        p.setBackgroundColor_(NSColor.clearColor())
        p.setLevel_(NSStatusWindowLevel)
        p.setIgnoresMouseEvents_(True)
        p.setHasShadow_(True)
        p.setHidesOnDeactivate_(False)
        p.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | NSWindowCollectionBehaviorFullScreenAuxiliary
                                 | NSWindowCollectionBehaviorStationary)
        cv = p.contentView()
        cv.setWantsLayer_(True)
        cv.layer().setCornerRadius_(16)
        cv.layer().setBackgroundColor_(NSColor.colorWithCalibratedWhite_alpha_(0.08, 0.88).CGColor())
        self.label = NSTextField.labelWithString_("")
        self.label.setFont_(NSFont.boldSystemFontOfSize_(24))
        self.label.setTextColor_(NSColor.whiteColor())
        self.label.setAlignment_(1)  # center
        cv.addSubview_(self.label)
        return self

    @objc.python_method
    def show(self, text, work):
        self.label.setStringValue_(text)
        self.label.sizeToFit()
        w = max(160, int(self.label.frame().size.width) + 56)
        h = self.height
        self.label.setFrame_(NSMakeRect(0, (h - self.label.frame().size.height) / 2, w, self.label.frame().size.height))
        x0, y0, area_w, _ = work
        x = x0 + (area_w - w) / 2
        y = y0 + 90
        self.panel.setFrame_display_(NSMakeRect(x, y, w, h), True)
        if self.timer:
            self.timer.invalidate()
        if self.hide_timer:
            self.hide_timer.invalidate()
            self.hide_timer = None
        # フェードアウトの途中でも確実に止まるよう、animator 経由で即座に不透明へ戻す
        self._animate_alpha(1.0, 0.0)
        self.panel.orderFrontRegardless()
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            self.duration, self, "fadeOut:", None, False)

    def _animate_alpha(self, alpha, seconds):
        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(seconds)
        self.panel.animator().setAlphaValue_(alpha)
        NSAnimationContext.endGrouping()

    def fadeOut_(self, _timer):
        self.timer = None
        self._animate_alpha(0.0, 0.35)
        self.hide_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.4, self, "hide:", None, False)

    def hide_(self, _timer):
        self.hide_timer = None
        if self.panel.alphaValue() == 0.0:
            self.panel.orderOut_(None)

    @objc.python_method
    def close(self):
        """窓を閉じる。動いているタイマーも止める"""
        if self.timer:
            self.timer.invalidate()
            self.timer = None
        if self.hide_timer:
            self.hide_timer.invalidate()
            self.hide_timer = None
        self.panel.orderOut_(None)


MENU_ON, MENU_OFF = 1, 0    # NSControlStateValueOn / NSControlStateValueOff


def build_menu(actions):
    """MENU_ITEMS からメニューバーのメニューを作る

    選べる項目は actions.menu_entries に [(項目, キー, 値, オン／オフか), ...] として覚え、tag をその添字にする。
    オン／オフの項目の値は True（チェックの判定用）で、選ばれたら今の値を反転して保存する。
    先頭には前面のアプリの項目（actions.app_item）と区切り線を置く。表示は開く直前に付け直す。
    """
    menu = NSMenu.alloc().init()
    menu.setAutoenablesItems_(False)    # 前面のアプリの項目を選べるかどうかを自分で決める
    entries = []

    app_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(front_app_label(None), "copyApp:", "")
    app_item.setTarget_(actions)
    app_item.setEnabled_(False)
    menu.addItem_(app_item)
    menu.addItem_(NSMenuItem.separatorItem())
    actions.app_item = app_item

    def add_entry(parent, title, key, value, toggle):
        item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "menuSelect:", "")
        item.setTarget_(actions)
        item.setTag_(len(entries))
        parent.addItem_(item)
        entries.append((item, key, value, toggle))

    for entry in MENU_ITEMS:
        if entry is None:
            menu.addItem_(NSMenuItem.separatorItem())
        elif isinstance(entry, MenuToggle):
            add_entry(menu, entry.label, entry.key, True, True)
        else:
            parent = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(entry.label, None, "")
            submenu = NSMenu.alloc().initWithTitle_(entry.label)
            for value, label in entry.options:
                add_entry(submenu, label, entry.key, value, False)
            parent.setSubmenu_(submenu)
            menu.addItem_(parent)
    menu.addItem_(NSMenuItem.separatorItem())
    quit_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Quit Nape Pro Toast", "quit:", "q")
    quit_item.setTarget_(actions)
    menu.addItem_(quit_item)
    menu.setDelegate_(actions)      # 開く直前に menuNeedsUpdate: でチェックを付け直す
    actions.menu_entries = entries
    return menu


def update_menu_states(entries, cfg):
    """いまの設定の値と同じ項目にチェックを付ける"""
    for item, key, value, _toggle in entries:
        item.setState_(MENU_ON if getattr(cfg, key) == value else MENU_OFF)


def update_app_item(item, app):
    """前面のアプリの項目の表示を付け直す。分からなければ選べなくする"""
    item.setTitle_(front_app_label(app))
    item.setEnabled_(app is not None)


def front_app_of(running):
    """NSRunningApplication から FrontApp を作る。識別子が何も取れなければ None"""
    bundle = running.bundleIdentifier()
    name = running.localizedName()
    bundle = str(bundle) if bundle else None
    name = str(name) if name else None
    ids = tuple(x for x in (bundle, name) if x)
    if not ids:
        return None
    return FrontApp(ids=ids, name=name or bundle, ident=bundle or name)


def copy_to_pasteboard(text):
    board = NSPasteboard.generalPasteboard()
    board.clearContents()
    board.setString_forType_(text, NSPasteboardTypeString)


class AppActions(NSObject):
    """メニュー項目と、画面構成・前面のアプリの変更通知の受け手。ctl に Controller、huds に HintGroup を持つ"""

    def quit_(self, _sender):
        NSApplication.sharedApplication().terminate_(None)

    def screensChanged_(self, _notification):
        try:
            self.on_screens_changed()
        except Exception:
            traceback.print_exc()

    def menuSelect_(self, sender):
        """メニューで選ばれた値を保存する（メインスレッドで呼ばれる）"""
        try:
            _item, key, value, toggle = self.menu_entries[sender.tag()]
            if toggle:
                value = not getattr(self.ctl.cfg, key)
            self.ctl.set_value(key, value)
        except Exception:
            traceback.print_exc()

    def menuNeedsUpdate_(self, _menu):
        """メニューを開く直前に、チェックと前面のアプリの表示をいまの状態に合わせる"""
        try:
            update_menu_states(self.menu_entries, self.ctl.cfg)
        except Exception:
            traceback.print_exc()
        try:
            update_app_item(self.app_item, self.huds.app)
        except Exception:
            traceback.print_exc()

    def appActivated_(self, notification):
        """前面のアプリが変わった（NSWorkspace の通知）。自分が前面になったときは直前のアプリを保つ"""
        try:
            running = notification.userInfo()[NSWorkspaceApplicationKey]
            if running.processIdentifier() == os.getpid():
                return
            self.huds.set_app(front_app_of(running))
        except Exception:
            traceback.print_exc()

    def copyApp_(self, _sender):
        """前面のアプリの識別子をクリップボードに写す（layers.json の apps のキーに使う）"""
        try:
            app = self.huds.app
            if app is not None:
                copy_to_pasteboard(app.ident)
        except Exception:
            traceback.print_exc()


# ---------------------------------------------------------------- controller (main thread)

def report_warnings(cfg):
    for warning in cfg.warnings:
        print("! 設定:", warning, flush=True)


class Controller:
    """デバイスからの通知と設定の変更を、トーストとヒント窓に伝える。メインスレッドで動く"""

    def __init__(self, cfg, watcher, toast, hud, duration_override):
        self.cfg = cfg
        self.watcher = watcher
        self.toast = toast
        self.hud = hud
        self.duration_override = duration_override
        self.meter = BatteryMeter()     # バッテリー残量の揺れをならす

    def on_connect(self):
        # デバイスは変更時しか通知しないので、接続直後はレイヤー 0 にいるものとして扱う
        self.hud.set_layer(0)

    def on_disconnect(self):
        self.hud.set_layer(None)
        self.meter.reset()
        self.hud.set_battery(None)

    def on_layer(self, layer):
        if self.cfg.show_gesture_scroll or layer not in (GESTURE_LAYER, SCROLL_LAYER):
            self.toast.show(toast_text(self.cfg, layer))
        self.hud.set_layer(layer)

    def on_dpi(self, dpi):
        if self.cfg.show_dpi:
            self.toast.show(dpi_text(dpi))

    def on_battery(self, percent):
        self.meter.add(percent)
        self.hud.set_battery(self.meter.value)

    def set_value(self, key, value):
        """メニューで選んだ値を layers.json に保存し、すぐに反映する

        poll_config() は自分を1秒後に予約し直すので呼ばず、_reload_config() で読み直す。
        """
        try:
            save_config_value(self.watcher.path, key, value)
        except ConfigError as e:
            print("! メニューの変更を保存できません:", e, flush=True)
            return
        self._reload_config()

    def poll_config(self):
        # 途中で例外が起きても、設定の読み直しを止めない
        try:
            self._reload_config()
        except Exception:
            traceback.print_exc()
        finally:
            AppHelper.callLater(1.0, self.poll_config)

    def _reload_config(self):
        cfg = self.watcher.poll()
        error = self.watcher.take_error()
        if error:
            print("! 設定を読めないので、直前の設定のまま続けます:", error, flush=True)
        if cfg is not None:
            print("+ 設定を読み直しました", flush=True)
            report_warnings(cfg)
            self.cfg = cfg
            self.toast.mode = cfg.toast_display
            self.toast.duration = self.duration_override if self.duration_override is not None else cfg.duration
            self.hud.apply_config(cfg)


def poll_pointer(huds):
    """follow のとき、ポインタのある画面へヒント窓を移す。例外が起きても止めない"""
    try:
        huds.poll_pointer()
    except Exception:
        traceback.print_exc()
    finally:
        AppHelper.callLater(HOVER_POLL, poll_pointer, huds)


# ---------------------------------------------------------------- HID reader thread

def hid_loop(lib, ctl):
    buf = ctypes.create_string_buffer(64)
    waiting = False
    while True:
        device = find_raw_device(lib)
        if not device:
            if not waiting:
                print("! Nape Pro が見つかりません。USB か 2.4GHz レシーバーでの接続を待ちます（Bluetooth は非対応）", flush=True)
                waiting = True
            time.sleep(2)
            continue
        waiting = False
        product, path = device
        dev = lib.hid_open_path(path)
        if not dev:
            print("! Nape Pro を開けません（入力監視の許可が必要かもしれません）。5秒後に再試行", flush=True)
            time.sleep(5)
            continue
        print(f"+ 接続しました: {product}", flush=True)
        AppHelper.callAfter(ctl.on_connect)
        # 接続直後はレイヤー 0 にいるものとして扱う（on_connect と同じ前提）。DPI の段階はまだ分からない
        prev = DeviceState(layer=0, dpi=None)
        while True:
            n = lib.hid_read_timeout(dev, buf, len(buf), 500)
            if n < 0:
                print("- 切断されました。再接続を待ちます", flush=True)
                break
            if n == 0:
                continue
            reports = [buf.raw[:n]]
            # 直後に連続して来るレポートをまとめ、最後の状態通知（a3）と最後の残量（a7 30）だけ使う
            while True:
                m = lib.hid_read_timeout(dev, buf, len(buf), 25)
                if m <= 0:
                    break
                reports.append(buf.raw[:m])
            battery = last_battery(reports)
            if battery is not None:
                AppHelper.callAfter(ctl.on_battery, battery)
            state = last_state(reports)
            if state is None:
                continue
            if prev is None or state.layer != prev.layer:
                AppHelper.callAfter(ctl.on_layer, state.layer)
            elif dpi_changed(prev, state):
                AppHelper.callAfter(ctl.on_dpi, state.dpi)
            prev = state
        lib.hid_close(dev)
        AppHelper.callAfter(ctl.on_disconnect)
        time.sleep(1)


# ---------------------------------------------------------------- demo

def demo_step(ctl, i):
    """デバイスなしで、ヒントのあるレイヤーを順に切り替える（最後に一度消す）"""
    layers = sorted(ctl.cfg.hints)
    if ctl.meter.value is None:
        ctl.on_battery(80)  # デモでも電池の表示を見られるように、仮の残量を渡す（切断のあとも渡し直す）
    if not layers:
        if i == 0:
            print("! 設定に hints がないので、ヒントは表示されません", flush=True)
        ctl.on_layer(i % 2)
    else:
        step = i % (len(layers) + 1)
        if step == len(layers):
            ctl.on_disconnect()
        else:
            ctl.on_layer(layers[step])
    AppHelper.callLater(DEMO_INTERVAL, demo_step, ctl, i + 1)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "layers.json"))
    ap.add_argument("--duration", type=duration_arg, default=None, help="表示秒数（設定ファイルより優先）")
    ap.add_argument("--demo", action="store_true", help="デバイスなしでレイヤーを順に切り替え、見た目を確認する")
    args = ap.parse_args()

    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        print(f"! {e}\n  既定の設定で起動します。直して保存すれば読み直します", flush=True)
        cfg = parse_config({})
    report_warnings(cfg)
    watcher = ConfigWatcher(args.config)
    duration = args.duration if args.duration is not None else cfg.duration

    lib = None if args.demo else load_hidapi()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    toasts = ToastGroup(cfg.toast_display, duration, lambda d: Toast.alloc().initWithDuration_(d),
                        screen_infos, pointer_location)
    huds = HintGroup(cfg, HintHUD, screen_infos, pointer_location)
    ctl = Controller(cfg, watcher, toasts, huds, args.duration)

    actions = AppActions.alloc().init()
    actions.ctl = ctl
    actions.on_screens_changed = huds.screens_changed
    actions.huds = huds
    NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
        actions, "screensChanged:", NSApplicationDidChangeScreenParametersNotification, None)

    # 前面のアプリ。起動時に一度取り、その後は切り替わりの通知で受け取る
    workspace = NSWorkspace.sharedWorkspace()
    workspace.notificationCenter().addObserver_selector_name_object_(
        actions, "appActivated:", NSWorkspaceDidActivateApplicationNotification, None)
    first = workspace.frontmostApplication()
    if first is not None and first.processIdentifier() != os.getpid():
        huds.set_app(front_app_of(first))

    # メニューバーの「NP」。設定の切り替えと終了
    status = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
    status.button().setTitle_("NP")
    status.setMenu_(build_menu(actions))
    actions.status = status  # GC 防止

    if args.demo:
        AppHelper.callLater(0.5, demo_step, ctl, 0)
    else:
        threading.Thread(target=hid_loop, args=(lib, ctl), daemon=True).start()
    AppHelper.callLater(1.0, ctl.poll_config)
    AppHelper.callLater(HOVER_POLL, poll_pointer, huds)
    app.run()


if __name__ == "__main__":
    main()
