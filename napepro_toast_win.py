#!/usr/bin/env python3
"""
Nape Pro Layer Toast (Windows)

Nape Pro のレイヤー切替を Raw HID で受け取り、画面下中央にトースト表示する常駐ツール。

準備 (python.org の Python 3.9+ を想定。tkinter は標準添付):
    pip install hidapi

起動:
    pythonw napepro_toast_win.py            # コンソールなしで常駐
    python  napepro_toast_win.py --debug    # ログを見ながら試す

終了:
    タスクトレイの NP アイコンから Quit（pystray + pillow を入れた場合）
    それ以外はタスクマネージャーで python/pythonw を終了

設定 (layers.json): mac 版と共通
"""
import argparse
import json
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
    sys.exit("hidapi が見つかりません。`pip install hidapi` を実行してください。")

KEYCHRON_VID = 0x3434
RAW_USAGE_PAGE = 0xFF60
MSG_LAYER = 0xA3
GESTURE_LAYER = 8
SCROLL_LAYER = 9

DEBUG = False


def log(*a):
    if DEBUG:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- HID

def find_raw_path():
    for d in hid.enumerate(KEYCHRON_VID, 0):
        if d.get("usage_page") == RAW_USAGE_PAGE and "nape" in (d.get("product_string") or "").lower():
            return d["path"]
    return None


def hid_loop(q, names, show_gs):
    last_layer = None
    while True:
        path = find_raw_path()
        if not path:
            time.sleep(2)
            continue
        dev = hid.device()
        try:
            dev.open_path(path)
        except OSError as e:
            log("open failed:", e)
            time.sleep(5)
            continue
        log("connected")
        last_layer = None
        try:
            while True:
                report = dev.read(64, timeout_ms=500)
                if not report:
                    continue
                # 直後に連続して来るレポートをまとめ、最後だけ使う
                while True:
                    more = dev.read(64, timeout_ms=25)
                    if not more:
                        break
                    report = more
                log("report:", " ".join(f"{b:02x}" for b in report[:8]))
                if len(report) < 2 or report[0] != MSG_LAYER or report[1] == 0:
                    continue
                layer = report[1] - 1
                if layer == last_layer:
                    continue
                last_layer = layer
                if layer in (GESTURE_LAYER, SCROLL_LAYER) and not show_gs:
                    continue
                name = names.get(str(layer))
                q.put(f"Layer {layer}" + (f"  {name}" if name else ""))
        except OSError as e:
            log("disconnected:", e)
        finally:
            dev.close()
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

    def show(self, text):
        if self.after_id:
            self.root.after_cancel(self.after_id)
            self.after_id = None
        self.label.config(text=text)
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = (sw - w) // 2, sh - h - 110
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


def setup_tray(root):
    """pystray があればトレイアイコンを出す（任意）"""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    img = Image.new("RGB", (64, 64), "#141414")
    d = ImageDraw.Draw(img)
    d.rectangle((8, 8, 56, 56), outline="white", width=4)
    d.text((18, 22), "NP", fill="white")
    icon = pystray.Icon("napepro-toast", img, "Nape Pro Toast",
                        menu=pystray.Menu(pystray.MenuItem("Quit", lambda: root.after(0, root.destroy))))
    threading.Thread(target=icon.run, daemon=True).start()
    return icon


# ---------------------------------------------------------------- main

def main():
    global DEBUG
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "layers.json"))
    ap.add_argument("--duration", type=float, default=None)
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    DEBUG = args.debug

    cfg = {}
    if os.path.exists(args.config):
        with open(args.config, encoding="utf-8") as f:
            cfg = json.load(f)
    names = {str(k): v for k, v in cfg.get("names", {}).items()}
    names.setdefault(str(GESTURE_LAYER), "Gesture")
    names.setdefault(str(SCROLL_LAYER), "Scroll")
    show_gs = cfg.get("show_gesture_scroll", True)
    duration = args.duration if args.duration is not None else cfg.get("duration", 1.0)

    root = tk.Tk()
    root.withdraw()
    toast = Toast(root, duration)
    tray = setup_tray(root)

    q = queue.Queue()
    threading.Thread(target=hid_loop, args=(q, names, show_gs), daemon=True).start()

    def poll():
        try:
            while True:
                toast.show(q.get_nowait())
        except queue.Empty:
            pass
        root.after(30, poll)

    root.after(30, poll)
    try:
        root.mainloop()
    finally:
        if tray:
            tray.stop()


if __name__ == "__main__":
    main()
