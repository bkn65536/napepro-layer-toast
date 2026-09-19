#!/usr/bin/env python3
"""
Nape Pro Layer Toast (macOS)

Nape Pro のレイヤー切替を Raw HID で受け取り、画面下中央にトースト表示する常駐ツール。

準備:
    brew install hidapi
    pip3 install pyobjc-framework-Cocoa      # Homebrew python なら --break-system-packages を付ける

起動:
    python3 napepro_toast.py
    python3 napepro_toast.py --config layers.json --duration 1.2

設定 (layers.json):
    {
      "names": {"0": "Base", "1": "Nav", "8": "Gesture", "9": "Scroll"},
      "show_gesture_scroll": true,
      "duration": 1.0
    }
"""
import argparse
import ctypes
import ctypes.util
import json
import os
import sys
import threading
import time

import objc
from AppKit import (
    NSApplication, NSPanel, NSTextField, NSColor, NSFont, NSScreen, NSMenu, NSMenuItem,
    NSStatusBar, NSAnimationContext, NSBackingStoreBuffered, NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel, NSStatusWindowLevel, NSApplicationActivationPolicyAccessory,
    NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorStationary, NSVariableStatusItemLength,
)
from Foundation import NSObject, NSTimer, NSMakeRect

KEYCHRON_VID = 0x3434
RAW_USAGE_PAGE = 0xFF60
MSG_LAYER = 0xA3
GESTURE_LAYER = 8   # 内部番号 9 (MO(9))
SCROLL_LAYER = 9    # 内部番号 10 (MO(10))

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


def find_raw_path(lib):
    head = lib.hid_enumerate(KEYCHRON_VID, 0)
    cur, path = head, None
    while cur:
        d = cur.contents
        if d.usage_page == RAW_USAGE_PAGE and "nape" in (d.product_string or "").lower():
            path = d.path
            break
        cur = d.next
    lib.hid_free_enumeration(head)
    return path


# ---------------------------------------------------------------- toast window

class Toast(NSObject):
    def initWithDuration_(self, duration):
        self = objc.super(Toast, self).init()
        if self is None:
            return None
        self.duration = duration
        self.timer = None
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

    def showText_(self, text):
        self.label.setStringValue_(text)
        self.label.sizeToFit()
        w = max(160, int(self.label.frame().size.width) + 56)
        h = self.height
        self.label.setFrame_(NSMakeRect(0, (h - self.label.frame().size.height) / 2, w, self.label.frame().size.height))
        screen = NSScreen.mainScreen().visibleFrame()
        x = screen.origin.x + (screen.size.width - w) / 2
        y = screen.origin.y + 90
        self.panel.setFrame_display_(NSMakeRect(x, y, w, h), True)
        if self.timer:
            self.timer.invalidate()
        self.panel.setAlphaValue_(1.0)
        self.panel.orderFrontRegardless()
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            self.duration, self, "fadeOut:", None, False)

    def fadeOut_(self, _timer):
        self.timer = None
        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(0.35)
        self.panel.animator().setAlphaValue_(0.0)
        NSAnimationContext.endGrouping()
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.4, self, "hide:", None, False)

    def hide_(self, _timer):
        if self.panel.alphaValue() == 0.0:
            self.panel.orderOut_(None)

    def quit_(self, _sender):
        NSApplication.sharedApplication().terminate_(None)


# ---------------------------------------------------------------- HID reader thread

def hid_loop(lib, toast, names, show_gs):
    buf = ctypes.create_string_buffer(64)
    last_layer = None
    while True:
        path = find_raw_path(lib)
        if not path:
            time.sleep(2)
            continue
        dev = lib.hid_open_path(path)
        if not dev:
            print("! Nape Pro を開けません（入力監視の許可が必要かもしれません）。5秒後に再試行", flush=True)
            time.sleep(5)
            continue
        print("+ Nape Pro に接続しました", flush=True)
        last_layer = None
        while True:
            n = lib.hid_read_timeout(dev, buf, len(buf), 500)
            if n < 0:
                print("- 切断されました。再接続を待ちます", flush=True)
                break
            if n == 0:
                continue
            report = buf.raw[:n]
            # 直後に連続して来るレポートをまとめ、最後のレイヤー通知だけ使う
            while True:
                m = lib.hid_read_timeout(dev, buf, len(buf), 25)
                if m <= 0:
                    break
                report = buf.raw[:m]
            if len(report) < 2 or report[0] != MSG_LAYER or report[1] == 0:
                continue
            layer = report[1] - 1
            if layer == last_layer:
                continue
            last_layer = layer
            if layer in (GESTURE_LAYER, SCROLL_LAYER) and not show_gs:
                continue
            name = names.get(str(layer))
            text = f"Layer {layer}" + (f"  {name}" if name else "")
            toast.performSelectorOnMainThread_withObject_waitUntilDone_("showText:", text, False)
        lib.hid_close(dev)
        time.sleep(1)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "layers.json"))
    ap.add_argument("--duration", type=float, default=None, help="表示秒数（設定ファイルより優先）")
    args = ap.parse_args()

    cfg = {}
    if os.path.exists(args.config):
        with open(args.config, encoding="utf-8") as f:
            cfg = json.load(f)
    names = {str(k): v for k, v in cfg.get("names", {}).items()}
    names.setdefault(str(GESTURE_LAYER), "Gesture")
    names.setdefault(str(SCROLL_LAYER), "Scroll")
    show_gs = cfg.get("show_gesture_scroll", True)
    duration = args.duration if args.duration is not None else cfg.get("duration", 1.0)

    lib = load_hidapi()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    toast = Toast.alloc().initWithDuration_(duration)

    # メニューバーに小さな項目（終了用）
    status = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
    status.button().setTitle_("NP")
    menu = NSMenu.alloc().init()
    menu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Quit Nape Pro Toast", "quit:", "q"))
    menu.itemAtIndex_(0).setTarget_(toast)
    status.setMenu_(menu)
    toast.status = status  # GC 防止

    threading.Thread(target=hid_loop, args=(lib, toast, names, show_gs), daemon=True).start()
    app.run()


if __name__ == "__main__":
    main()
