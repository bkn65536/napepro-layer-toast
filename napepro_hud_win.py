"""
Nape Pro Layer Toast: Windows のヒント窓（簡易描画）

今いるレイヤーのボタン割り当てを、画面右端に表示し続ける。
見た目は layers.json の hint_style で選ぶ（tactical / sumi / cyber / plain）。

    hud = HintHUD(root, cfg, work)  # work は窓を置く作業領域 (x, y, 幅, 高さ)。左上原点の画面座標
    hud.move_to(work)       # 別の作業領域へ移す
    hud.close()             # 窓を閉じる
    hud.set_layer(1)        # レイヤー 1 のヒントを出す。ヒントがなければ消える
    hud.set_layer(None)     # 消す
    hud.set_battery(92)       # バッテリー残量（%）。None なら出さない
    hud.apply_config(cfg)   # 設定を差し替えて描き直す

窓はマウス操作を下のアプリへ素通しする。ポインタが重なっている間は薄くなり、下の内容が見える
（濃さは hint_hover_opacity）。

tkinter の Canvas で描くため、macOS 版より簡素になる:
  - 左へ溶ける帯は単色の帯になる
  - 発光、背景のぼかし、文字の傾き、滑り込みの動きはない（濃さもフェードせず、すぐ切り替わる）
  - 窓全体が同じ薄さになる（hint_opacity は文字にも効く）
"""
from __future__ import annotations

import sys
import tkinter as tk
import traceback
import unicodedata
from tkinter import font as tkfont

from napepro_common import (
    BATTERY_GAP, BATTERY_ICON_H, BATTERY_ICON_W, BATTERY_NUB_W, HOVER_POLL, LOW_BATTERY_COLOR, FrontApp, ScreenInfo,
    battery_block_width, battery_icon, battery_low, battery_text, hex_to_rgb, hint_view, hover_factor,
    same_hint_display,
)

CHROMA = "#010203"      # この色で塗った部分は透明に抜ける（-transparentcolor）
PAPER = "#F4F2EC"

COND = "Bahnschrift Condensed"
ALT = "Bahnschrift"
SANS = "Yu Gothic UI"
MINCHO = "Yu Mincho"

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
SPI_GETWORKAREA = 0x0030
MONITORINFOF_PRIMARY = 0x00000001
HOVER_POLL_MS = int(HOVER_POLL * 1000)


def mix(color, base, amount):
    """base の上に color を amount（0〜1）の濃さで重ねた色"""
    c, b = hex_to_rgb(color), hex_to_rgb(base)
    return "#" + "".join(f"{round((cv * amount + bv * (1 - amount)) * 255):02X}" for cv, bv in zip(c, b))


def work_area(root):
    """タスクバーを除いた作業領域 (left, top, right, bottom)"""
    try:
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 48


def _rect(r):
    """RECT (left, top, right, bottom) を (x, y, 幅, 高さ) にする"""
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


_MONITOR_API = None         # モニター列挙に使う ctypes の部品。最初の呼び出しで一度だけ作る
_MONITOR_API_FAILED = False # 作れなかった（警告は一度だけ出す）


def _monitor_api():
    """MONITORINFO・コールバックの型・user32 を (MONITORINFO, enum_proc, user32) で返す。一度だけ作る

    呼ぶたびに Structure を作ると ctypes が型を持ち続けて増えるため、ここで一度だけ作る。
    macOS など Windows 以外では ctypes.windll がなく、作れずに例外になる。
    """
    global _MONITOR_API
    if _MONITOR_API is None:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE,
                                       ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
        # 64bit のハンドルが切り詰められないよう引数型を指定する
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                               enum_proc, wintypes.LPARAM]
        user32.EnumDisplayMonitors.restype = wintypes.BOOL
        _MONITOR_API = (MONITORINFO, enum_proc, user32)
    return _MONITOR_API


def screen_infos(root):
    """モニターの一覧（ScreenInfo の並び）。プライマリモニターを先頭にする

    取れなければ、従来どおり作業領域と画面サイズから1画面ぶんを作る。
    """
    global _MONITOR_API_FAILED
    try:
        import ctypes

        MONITORINFO, enum_proc, user32 = _monitor_api()
        found = []

        def on_monitor(hmonitor, _hdc, _rect_ptr, _data):
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                primary = bool(info.dwFlags & MONITORINFOF_PRIMARY)
                found.append((primary, ScreenInfo(frame=_rect(info.rcMonitor), work=_rect(info.rcWork))))
            return True

        user32.EnumDisplayMonitors(None, None, enum_proc(on_monitor), 0)
        if found:
            found.sort(key=lambda item: not item[0])    # プライマリを先頭に（ほかは列挙順のまま）
            return [screen for _, screen in found]
    except Exception:
        if not _MONITOR_API_FAILED:
            _MONITOR_API_FAILED = True
            print("! モニターの一覧を取れないため、1画面として扱います:", file=sys.stderr, flush=True)
            traceback.print_exc()
    left, top, right, bottom = work_area(root)
    return [ScreenInfo(frame=(0, 0, root.winfo_screenwidth(), root.winfo_screenheight()),
                       work=(left, top, right - left, bottom - top))]


# 前面にあっても、前のアプリを保つ窓のクラス（タスクバー・トレイ。トレイのメニューを開くと前面が移るため）
IGNORED_FOREGROUND_CLASSES = frozenset({
    "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland",
})
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_FOREGROUND_API = None
_FOREGROUND_API_FAILED = False


def ignore_foreground(class_name, pid, own_pid):
    """前面の窓を無視して直前のアプリを保つか。class_name が None なら前面の窓がない"""
    return class_name is None or pid == own_pid or class_name in IGNORED_FOREGROUND_CLASSES


def _foreground_api():
    """前面のアプリを調べる Win32 API。型は初回だけ設定する"""
    global _FOREGROUND_API
    if _FOREGROUND_API is None:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        _FOREGROUND_API = (ctypes, wintypes, user32, kernel32)
    return _FOREGROUND_API


def _exe_name(ctypes, wintypes, kernel32, pid):
    """プロセスの実行ファイル名。取れなければ None（管理者権限で動くアプリなど）"""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            return None
    finally:
        kernel32.CloseHandle(handle)
    return path.value.rsplit("\\", 1)[-1] or None


def foreground_app(previous, own_pid):
    """前面のアプリ（FrontApp）を返す。無視する窓のときは previous、名前が取れなければ None"""
    global _FOREGROUND_API_FAILED
    if _FOREGROUND_API_FAILED:
        return None
    try:
        ctypes, wintypes, user32, kernel32 = _foreground_api()
        hwnd = user32.GetForegroundWindow()
        class_name, pid = None, 0       # 前面の窓がなければ None のまま
        if hwnd:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buf, 256)
            class_name = buf.value
            pid_value = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_value))
            pid = pid_value.value
        if ignore_foreground(class_name, pid, own_pid):
            return previous
        exe = _exe_name(ctypes, wintypes, kernel32, pid)
        return FrontApp(ids=(exe,), name=exe, ident=exe) if exe else None
    except Exception:
        _FOREGROUND_API_FAILED = True
        print("! 前面のアプリを調べられないため、アプリ用のヒントは使いません:", file=sys.stderr, flush=True)
        traceback.print_exc()
        return None


class HintHUD:
    def __init__(self, root, cfg, work):
        self.root = root
        self.cfg = cfg
        self.work = work            # 窓を置く作業領域 (x, y, 幅, 高さ)。左上原点の画面座標
        self._margins = (0, 0)      # 作業領域の端からの余白 (横, 縦)。描画のたびに決まる
        self.layer = None
        self.battery = None         # バッテリー残量（%）。分からなければ None
        self._fonts = {}
        self._frame = None          # 表示中の窓の (x, y, 幅, 高さ)。消えている間は None
        self._alpha = None          # いま窓に設定してある濃さ
        self._watching = False      # ポインタの監視が動いているか
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self._set_attribute("-transparentcolor", CHROMA)
        self.canvas = tk.Canvas(self.win, highlightthickness=0, bd=0, bg=CHROMA)
        self.canvas.pack(fill="both", expand=True)
        self._painters = {"tactical": self._paint_tactical, "sumi": self._paint_sumi,
                          "cyber": self._paint_cyber, "plain": self._paint_plain}

    # ---- 公開

    def apply_config(self, cfg):
        old = self.cfg
        self.cfg = cfg
        if not same_hint_display(old, cfg, self.layer):
            self._refresh()

    def set_layer(self, layer):
        self.layer = layer
        self._refresh()

    def set_battery(self, percent):
        """残量を覚え、表示中なら描き直す（幅は確保してあるので窓の大きさは変わらない）"""
        if percent == self.battery:
            return
        self.battery = percent
        if self._frame is not None:
            self._refresh()

    def move_to(self, work):
        """別の作業領域へ窓を移す"""
        self.work = work
        if self._frame is not None:
            _, _, w, h = self._frame
            self._place(w, h)

    def close(self):
        """窓を閉じる。ポインタの監視は _frame が None になったことで止まる"""
        self._frame = None
        self.win.destroy()

    # ---- 内部

    def _refresh(self):
        view = hint_view(self.cfg, self.layer)
        if view is None:
            self._frame = None
            self.win.withdraw()
            return
        self.canvas.delete("all")
        w, h, margin_x, margin_y = self._painters[self.cfg.hint_style](view)
        w, h = int(round(w)), int(round(h))
        self._margins = (margin_x, margin_y)
        self.canvas.config(width=w, height=h)
        self._place(w, h)
        self._alpha = self._alpha_now()
        self._set_attribute("-alpha", self._alpha)
        self.win.deiconify()
        self.win.lift()
        self._make_click_through()
        if not self._watching:
            self._watching = True
            self.root.after(HOVER_POLL_MS, self._watch_pointer)

    def _place(self, w, h):
        """作業領域の右下（または右上）に窓を置く。左や上のモニターでは座標が負になる（+-1920 の形で渡す）"""
        margin_x, margin_y = self._margins
        x0, y0, area_w, area_h = self.work
        x = int(x0 + area_w - margin_x - w)
        if self.cfg.hint_position == "top-right":
            y = int(y0 + margin_y)
        else:
            y = int(y0 + area_h - margin_y - h)
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self._frame = (x, y, w, h)

    def _watch_pointer(self):
        """ポインタが重なったら薄くし、離れたら戻す。表示している間、一定間隔で自分を呼び直す

        窓はマウス操作を素通しするので、出入りの通知は届かない。そのため位置を見に行く。
        """
        if self._frame is None:
            self._watching = False
            return
        alpha = self._alpha_now()
        if alpha != self._alpha:
            self._alpha = alpha
            self._set_attribute("-alpha", alpha)
            self._make_click_through()  # 濃さを変えても素通しのままにする
        self.root.after(HOVER_POLL_MS, self._watch_pointer)

    def _alpha_now(self):
        return self.cfg.hint_opacity * hover_factor(self.cfg, self._frame, self._pointer())

    def _pointer(self):
        """ポインタの位置 (x, y)。窓の位置と同じ、左上原点の画面座標"""
        return self.win.winfo_pointerxy()

    def _set_attribute(self, name, value):
        try:
            self.win.attributes(name, value)
        except tk.TclError:
            pass    # その属性がない環境では何もしない

    def _make_click_through(self):
        """マウス操作を下の窓へ通し、フォーカスも奪わないようにする"""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.GetParent.restype = ctypes.c_void_p
            user32.GetParent.argtypes = [ctypes.c_void_p]
            user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
            hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                                  style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        except Exception:
            pass    # 失敗しても表示は続ける（その場合は窓の上をクリックできない）

    def _font(self, family, px, bold=True):
        key = (family, px, bold)
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(root=self.root, family=family, size=-px,
                                           weight="bold" if bold else "normal")
        return self._fonts[key]

    def _rows(self, view, key_font, act_font, key_h, key_min_w, key_pad, row_gap, col_gap):
        """行（キー + 機能名）の寸法: (各キーの幅, キー列の幅, 全体の幅, 全体の高さ)"""
        key_ws = [max(key_min_w, key_font.measure(key) + 2 * key_pad) for key, _ in view.rows]
        col1 = max(key_ws)
        col2 = max(act_font.measure(act) for _, act in view.rows)
        n = len(view.rows)
        return key_ws, col1, col1 + col_gap + col2, n * key_h + (n - 1) * row_gap

    def _baseline_text(self, x, baseline, text, font, fill):
        """左端 x、ベースライン位置を指定して文字を置く"""
        self.canvas.create_text(x, baseline + font.metrics("descent"), text=text, font=font, fill=fill, anchor="sw")

    def _battery_width(self, font):
        """電池のアイコンと数字に確保する幅。数字は 100% の幅で取る。show_battery が false なら 0"""
        if not self.cfg.show_battery:
            return 0
        return battery_block_width(font.measure("100%"))

    def _battery_color(self, normal):
        """残量の表示の色。少なければ赤"""
        return LOW_BATTERY_COLOR if battery_low(self.battery) else normal

    def _battery_icon(self, x, y, color):
        """本体の左上 (x, y) に電池のアイコンを描く"""
        c = self.canvas
        (bx, by, bw, bh), (nx, ny, nw, nh), (fx, fy, fw, fh) = battery_icon(x, y, self.battery)
        c.create_rectangle(bx, by, bx + bw - 1, by + bh - 1, outline=color, width=1)
        c.create_rectangle(nx, ny, nx + nw, ny + nh, fill=color, outline="")
        if fw > 0:
            c.create_rectangle(fx, fy, fx + fw, fy + fh, fill=color, outline="")

    def _draw_battery(self, right, mid_y, font, color):
        """確保した幅の右端 right、縦の中心 mid_y に、アイコンと数字を横に並べて描く。残量が分からなければ描かない"""
        if not self.cfg.show_battery or self.battery is None:
            return
        color = self._battery_color(color)
        x = right - self._battery_width(font)
        self._battery_icon(x, mid_y - BATTERY_ICON_H / 2, color)
        self.canvas.create_text(x + BATTERY_ICON_W + BATTERY_NUB_W + BATTERY_GAP, mid_y,
                                text=battery_text(self.battery), font=font, fill=color, anchor="w")

    # ---- plain: 暗い箱 + 色面のキー

    def _paint_plain(self, view):
        c = self.canvas
        pad_t, pad_r, pad_b, pad_l = 12, 18, 14, 14
        key_h, row_gap, col_gap = 23, 7, 10
        key_font, act_font, name_font = self._font(ALT, 13), self._font(SANS, 14, bold=False), self._font(SANS, 13)
        key_ws, col1, rows_w, rows_h = self._rows(view, key_font, act_font, key_h, 32, 7, row_gap, col_gap)
        bat_font = self._font(ALT, 13)
        bat_w = self._battery_width(bat_font)
        w = pad_l + max(rows_w, name_font.measure(view.name) + 1 + (16 + bat_w if bat_w else 0)) + pad_r
        rows_y = pad_t + 13 + 10
        h = rows_y + rows_h + pad_b
        c.create_rectangle(0, 0, w, h, fill="#1E2226", outline="")
        c.create_text(pad_l + 1, pad_t + 6, text=view.name, font=name_font, fill="#DDE1E4", anchor="w")
        self._draw_battery(w - pad_r, pad_t + 6, bat_font, "#DDE1E4")
        for i, (key, act) in enumerate(view.rows):
            y = rows_y + i * (key_h + row_gap)
            kw = key_ws[i]
            c.create_rectangle(pad_l, y, pad_l + kw, y + key_h, fill=view.color, outline="")
            c.create_rectangle(pad_l, y + key_h - 2, pad_l + kw, y + key_h, fill=mix("#000000", view.color, 0.2), outline="")
            c.create_text(pad_l + kw / 2, y + key_h / 2, text=key, font=key_font, fill="#1E2226")
            c.create_text(pad_l + col1 + col_gap, y + key_h / 2, text=act, font=act_font, fill=PAPER, anchor="w")
        return w, h, 24, 24

    # ---- tactical: 暗い帯 + 大きい番号 + 角を落としたキー

    def _paint_tactical(self, view):
        c = self.canvas
        bg = "#090D11"
        pad_t, pad_r, pad_b, pad_l = 14, 34, 16, 24
        head_h, key_h, row_gap, col_gap = 37, 22, 6, 12
        num_font, name_font = self._font(COND, 50), self._font(COND, 18)
        key_font, act_font = self._font(COND, 16), self._font(SANS, 14)
        key_ws, col1, rows_w, rows_h = self._rows(view, key_font, act_font, key_h, 40, 8, row_gap, col_gap)
        name = view.name.upper()
        num_w = num_font.measure(view.number)
        bat_font = self._font(COND, 15)
        bat_w = self._battery_width(bat_font)
        inner_w = max(num_w + 10 + name_font.measure(name) + 28 + (bat_w + 16 if bat_w else 0), rows_w)
        w = pad_l + inner_w + pad_r
        rows_y = pad_t + head_h + 11
        h = rows_y + rows_h + pad_b
        c.create_rectangle(0, 0, w, h, fill=bg, outline="")
        c.create_rectangle(w - 5, 0, w, h, fill=view.color, outline="")
        head_bottom = pad_t + head_h
        self._baseline_text(pad_l, head_bottom, view.number, num_font, view.color)
        name_x = pad_l + num_w + 10
        self._baseline_text(name_x, head_bottom - 7, name, name_font, PAPER)
        c.create_rectangle(name_x, head_bottom - 1, pad_l + inner_w, head_bottom, fill=mix("#FFFFFF", bg, 0.5), outline="")
        self._draw_battery(pad_l + inner_w, head_bottom - 7 - name_font.metrics("ascent") * 0.35, bat_font, PAPER)
        for i, (key, act) in enumerate(view.rows):
            y = rows_y + i * (key_h + row_gap)
            kw = key_ws[i]
            c.create_polygon(pad_l + 6, y, pad_l + kw, y, pad_l + kw, y + key_h, pad_l, y + key_h, pad_l, y + 6,
                             fill=view.color, outline="")
            c.create_text(pad_l + kw / 2, y + key_h / 2 + 1, text=key, font=key_font, fill="#0A0E12")
            c.create_text(pad_l + col1 + col_gap, y + key_h / 2, text=act, font=act_font, fill=PAPER, anchor="w")
        return w, h, 0, 30

    # ---- sumi: 暗い帯 + 金の線 + 縦書きの短冊 + 輪のキー

    def _paint_sumi(self, view):
        c = self.canvas
        bg, gold, ivory, ink = "#0F0C09", "#C8A45A", "#F3EBDA", "#17120C"
        pad_t, pad_b, pad_l = 16, 18, 24
        banner_w, banner_right, banner_gap = 27, 26, 18
        key_h, row_gap, col_gap = 28, 8, 12
        key_font, act_font, banner_font = self._font(MINCHO, 13), self._font(MINCHO, 15), self._font(MINCHO, 15)
        key_ws, col1, rows_w, rows_h = self._rows(view, key_font, act_font, key_h, 28, 7, row_gap, col_gap)

        # 短冊の文字: 全角は正立で1字ずつ、半角の連なりは時計回りに倒す
        items = [("up", ch, 18) for ch in view.daiji] + [("gap", "", 9)]
        run = ""
        for ch in view.name + "\0":
            wide = ch != "\0" and unicodedata.east_asian_width(ch) in ("W", "F")
            if run and (wide or ch == "\0"):
                items.append(("side", run, banner_font.measure(run) + 3))
                run = ""
            if wide:
                items.append(("up", ch, 18))
            elif ch != "\0":
                run += ch
        banner_h = 12 + sum(length for _, _, length in items) + 20

        bat_font = self._font(COND, 13)
        battery_h = (10 + BATTERY_ICON_H + 5 + 13) if self.cfg.show_battery else 0
        inner_h = max(rows_h, banner_h + battery_h - pad_t)
        rows_y = pad_t + (inner_h - rows_h) // 2
        banner_x = pad_l + rows_w + banner_gap
        w = banner_x + banner_w + banner_right
        h = pad_t + inner_h + pad_b
        c.create_rectangle(0, 0, w, h, fill=bg, outline="")
        c.create_rectangle(0, 0, w, 1, fill=gold, outline="")
        c.create_rectangle(0, h - 1, w, h, fill=gold, outline="")

        c.create_polygon(banner_x, 0, banner_x + banner_w, 0, banner_x + banner_w, banner_h,
                         banner_x + banner_w / 2, banner_h - 9, banner_x, banner_h, fill=view.color, outline="")
        cx = banner_x + banner_w / 2
        y = 12
        for kind, text, length in items:
            if kind == "up":
                c.create_text(cx, y, text=text, font=banner_font, fill=ink, anchor="n")
            elif kind == "side":
                try:
                    c.create_text(cx, y + length / 2, text=text, font=banner_font, fill=ink, angle=270)
                except tk.TclError:     # 文字を回せない古い Tk では1字ずつ縦に並べる
                    step = length / max(1, len(text))
                    for j, ch in enumerate(text):
                        c.create_text(cx, y + j * step, text=ch, font=banner_font, fill=ink, anchor="n")
            y += length

        if self.cfg.show_battery and self.battery is not None:
            # 短冊の下に、アイコンと、その下に数字を、短冊の中心に合わせて描く
            color = self._battery_color(ivory)
            top = banner_h + 10
            self._battery_icon(cx - (BATTERY_ICON_W + BATTERY_NUB_W) / 2, top, color)
            c.create_text(cx, top + BATTERY_ICON_H + 5, text=battery_text(self.battery),
                          font=bat_font, fill=color, anchor="n")

        for i, (key, act) in enumerate(view.rows):
            y = rows_y + i * (key_h + row_gap)
            kw = key_ws[i]
            x = pad_l + (col1 - kw) / 2     # 輪は列の中で中央寄せ
            self._pill(x + 1, y + 1, kw - 2, key_h - 2, outline=view.color, fill="#1A1612")
            c.create_text(x + kw / 2, y + key_h / 2, text=key, font=key_font, fill=ivory)
            c.create_text(pad_l + col1 + col_gap, y + key_h / 2, text=act, font=act_font, fill=ivory, anchor="w")
        return w, h, 0, 30

    def _pill(self, x, y, w, h, outline, fill):
        """両端が半円の枠"""
        c = self.canvas
        if w <= h + 1:
            c.create_oval(x, y, x + w, y + h, outline=outline, width=2, fill=fill)
            return
        c.create_oval(x, y, x + h, y + h, outline="", fill=fill)
        c.create_oval(x + w - h, y, x + w, y + h, outline="", fill=fill)
        c.create_rectangle(x + h / 2, y, x + w - h / 2, y + h, outline="", fill=fill)
        c.create_arc(x, y, x + h, y + h, start=90, extent=180, style="arc", outline=outline, width=2)
        c.create_arc(x + w - h, y, x + w, y + h, start=270, extent=180, style="arc", outline=outline, width=2)
        c.create_line(x + h / 2, y, x + w - h / 2, y, fill=outline, width=2)
        c.create_line(x + h / 2, y + h, x + w - h / 2, y + h, fill=outline, width=2)

    # ---- cyber: 角を落とした枠 + タグ + 枠線のキー

    def _paint_cyber(self, view):
        c = self.canvas
        bg = "#070B14"
        pad_t, pad_r, pad_b, pad_l = 34, 22, 16, 18
        cut, tag_x, tag_h = 14, 14, 23
        key_h, row_gap, col_gap = 22, 6, 12
        tag_font, key_font, act_font = self._font(COND, 15), self._font(COND, 15), self._font(SANS, 14, bold=False)
        key_ws, col1, rows_w, rows_h = self._rows(view, key_font, act_font, key_h, 38, 7, row_gap, col_gap)
        tag = f"{view.number}  {view.name.upper()}"
        tag_w = 10 + tag_font.measure(tag) + 20
        bat_font = self._font(COND, 13)
        bat_w = self._battery_width(bat_font)
        widths = [pad_l + rows_w + pad_r, tag_x + tag_w + 24]
        if bat_w:
            widths.append(tag_x + tag_w + 16 + bat_w + pad_r)     # タグと重ならないように
        w = max(widths)
        h = pad_t + rows_h + pad_b
        c.create_polygon(cut, 1, w - 1, 1, w - 1, h - cut, w - cut, h - 1, 1, h - 1, 1, cut,
                         fill=bg, outline=view.color, width=2)
        c.create_polygon(tag_x, 0, tag_x + tag_w, 0, tag_x + tag_w - 10, tag_h, tag_x, tag_h, fill=view.color, outline="")
        c.create_text(tag_x + 10, tag_h / 2 + 1, text=tag, font=tag_font, fill="#070B14", anchor="w")
        self._draw_battery(w - pad_r, tag_h / 2 + 1, bat_font, "#EAF4FF")
        key_fill = mix(view.color, bg, 0.16)
        for i, (key, act) in enumerate(view.rows):
            y = pad_t + i * (key_h + row_gap)
            kw = key_ws[i]
            c.create_rectangle(pad_l, y, pad_l + kw - 1, y + key_h - 1, fill=key_fill, outline=view.color)
            c.create_text(pad_l + kw / 2, y + key_h / 2 + 1, text=key, font=key_font, fill=view.color)
            c.create_text(pad_l + col1 + col_gap, y + key_h / 2, text=act, font=act_font, fill="#EAF4FF", anchor="w")
        return w, h, 24, 24
