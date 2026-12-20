"""
Nape Pro Layer Toast: macOS のヒント窓

今いるレイヤーのボタン割り当てを、画面右端に薄く表示し続ける。
見た目は layers.json の hint_style で選ぶ（tactical / sumi / cyber / plain）。

    hud = HintHUD(cfg, work)    # メインスレッドで作る。work は窓を置く作業領域 (x, y, 幅, 高さ)
    hud.move_to(work)       # 別の作業領域へ移す（滑り込みはやり直さない）
    hud.close()             # 窓を閉じる
    hud.set_layer(1)        # レイヤー 1 のヒントを出す。ヒントがなければ消える
    hud.set_layer(None)     # 消す
    hud.set_battery(92)     # バッテリー残量（%）。None なら出さない
    hud.apply_config(cfg)   # 設定を差し替えて描き直す

窓はマウス操作を下のアプリへ素通しする。ポインタが重なっている間は薄くなり、下の内容が見える
（濃さは hint_hover_opacity）。

描画は AppKit だけで行う（Quartz のラッパーは不要）。
座標は左上原点（isFlipped）で、寸法は docs/mockups/hint-overlay.html に合わせてある。
"""
from __future__ import annotations

import math
import time
import unicodedata

from AppKit import (
    NSAffineTransform, NSAnimationContext, NSAppearance, NSAttributedString, NSBackingStoreBuffered,
    NSBezierPath, NSBitmapImageFileTypePNG, NSColor, NSColorSpace, NSEvent, NSFont, NSFontAttributeName,
    NSForegroundColorAttributeName, NSGradient, NSGraphicsContext, NSImage, NSKernAttributeName, NSPanel,
    NSScreen, NSShadow, NSShadowAttributeName, NSStatusWindowLevel, NSView, NSVisualEffectBlendingModeBehindWindow,
    NSVisualEffectMaterialHUDWindow, NSVisualEffectStateActive, NSVisualEffectView,
    NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorStationary, NSWindowStyleMaskBorderless, NSWindowStyleMaskNonactivatingPanel,
    NSWorkspace,
)
from Foundation import NSMakeRect
from PyObjCTools import AppHelper

from napepro_common import (
    BATTERY_GAP, BATTERY_ICON_H, BATTERY_ICON_W, BATTERY_NUB_W, HOVER_POLL, LOW_BATTERY_COLOR, ScreenInfo,
    battery_block_width, battery_icon, battery_low, battery_text, hex_to_rgb, hint_view, hover_factor,
    same_hint_display,
)

SKEW = math.tan(math.radians(9))    # tactical の傾き
ROW_STAGGER = 0.03                  # 行ごとの滑り込みの遅れ（秒）
ROW_SLIDE = 0.26                    # 1行の滑り込みにかける時間（秒）
ROW_SHIFT = 14.0                    # 滑り込みの開始位置（右へ何 px ずらすか）
BLUR_SCRIM = 0.7                    # ぼかし有効時、ぼかし自体が暗いぶん背景色を薄める係数
SHOW_FADE = 0.14                    # 出るときのフェード（秒）
HOVER_FADE = 0.15                   # ポインタが重なる・離れるときのフェード（秒）

PAPER = "#F4F2EC"
DIN_COND = ("DINCondensed-Bold", "AvenirNextCondensed-Bold")
DIN_ALT = ("DINAlternate-Bold", "AvenirNextCondensed-Bold")
SANS_W5 = ("HiraginoSans-W5", "HiraKakuProN-W6")
SANS_W6 = ("HiraginoSans-W6", "HiraKakuProN-W6")
MINCHO = ("HiraMinProN-W6", "HiraMinPro-W6")


def pointer_location():
    """ポインタの位置 (x, y)。窓の frame と同じ、左下原点の画面座標

    mouseLocation の y は画面ごとに (下端, 上端] の範囲で返る（最上段の画素が上端ちょうど）。
    画面の判定は [下端, 上端) で行うため、y を半画素下げて画素の中心にそろえる。
    """
    point = NSEvent.mouseLocation()
    return point.x, point.y - 0.5


def screen_infos():
    """つながっている画面の一覧（ScreenInfo の並び）。先頭はメニューバーのある画面"""
    def rect(r):
        return (r.origin.x, r.origin.y, r.size.width, r.size.height)
    return [ScreenInfo(frame=rect(s.frame()), work=rect(s.visibleFrame())) for s in NSScreen.screens()]


# ---------------------------------------------------------------- 描画の小道具

def rgba(color, alpha=1.0):
    r, g, b = hex_to_rgb(color)
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, alpha)


def white(alpha):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(1.0, 1.0, 1.0, alpha)


def black(alpha):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(0.0, 0.0, 0.0, alpha)


def faded(color, k):
    """色の不透明度に k を掛ける（滑り込み中のフェード用）"""
    return color if k >= 1.0 else color.colorWithAlphaComponent_(color.alphaComponent() * k)


_fonts = {}


def font(size, names):
    """候補の先頭から探して最初に見つかった書体。なければシステムの太字"""
    key = (names, size)
    if key not in _fonts:
        found = None
        for name in names:
            found = NSFont.fontWithName_size_(name, size)
            if found is not None:
                break
        _fonts[key] = found or NSFont.boldSystemFontOfSize_(size)
    return _fonts[key]


def make_shadow(color, blur, dy=0.0):
    shadow = NSShadow.alloc().init()
    shadow.setShadowOffset_((0.0, dy))
    shadow.setShadowBlurRadius_(blur)
    shadow.setShadowColor_(color)
    return shadow


def polygon(points):
    path = NSBezierPath.bezierPath()
    path.moveToPoint_(points[0])
    for point in points[1:]:
        path.lineToPoint_(point)
    path.closePath()
    return path


def rounded(x, y, w, h, radius):
    return NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, w, h), radius, radius)


def fill_rect(x, y, w, h, color):
    color.setFill()
    NSBezierPath.fillRect_(NSMakeRect(x, y, w, h))


def fade_in_gradient(color, solid_at, alpha):
    """左端は透明、solid_at（0〜1）の位置から右は color の横グラデーション"""
    r, g, b = hex_to_rgb(color)
    clear = NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 0.0)
    solid = NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, alpha)
    return NSGradient.alloc().initWithColors_atLocations_colorSpace_(
        [clear, solid, solid], [0.0, solid_at, 1.0], NSColorSpace.sRGBColorSpace())


class Label:
    """1行の文字。幅を測っておき、ベースライン位置を指定して描く"""

    def __init__(self, string, fnt, color, kern=0.0, shadow=None):
        self.string = string
        self.font = fnt
        self.color = color
        self.kern = kern
        self.shadow = shadow            # (色, ぼかし, 縦ずれ) または None
        self.cap = fnt.capHeight()
        self._attr = self._build(1.0)
        self.width = self._attr.size().width - kern    # 末尾の字間は幅に含めない

    def _build(self, k):
        attrs = {NSFontAttributeName: self.font, NSForegroundColorAttributeName: faded(self.color, k)}
        if self.kern:
            attrs[NSKernAttributeName] = self.kern
        if self.shadow is not None:
            color, blur, dy = self.shadow
            attrs[NSShadowAttributeName] = make_shadow(faded(color, k), blur, dy)
        return NSAttributedString.alloc().initWithString_attributes_(self.string, attrs)

    def draw(self, x, baseline, k=1.0):
        attr = self._attr if k >= 1.0 else self._build(k)
        # options=0 のとき原点はベースライン
        attr.drawWithRect_options_(NSMakeRect(x, baseline, 0.0, 0.0), 0)

    def draw_mid(self, x, y, h, k=1.0):
        """高さ h の箱の中で、大文字の高さを基準に上下中央へ置く"""
        self.draw(x, y + (h + self.cap) / 2.0, k)


# ---------------------------------------------------------------- スタイル

class Style:
    """4スタイル共通の部分: 行（キー + 機能名）の寸法取りと描画"""

    margin_x = 24       # 画面右端からの距離
    margin_y = 24       # 画面下端（または上端）からの距離
    outset = 0          # 発光などのために窓の周囲へ足す透明な余白

    KEY_H = 22
    KEY_MIN_W = 32
    KEY_PAD_X = 7
    ROW_GAP = 6
    COL_GAP = 12

    def __init__(self, view, opacity, show_battery=False, battery=None):
        self.view = view
        self.a = opacity
        self.show_battery = show_battery
        self.battery = battery      # 残量（%）。分からなければ None。描くたびに読むので、あとから差し替えてよい
        self.tint = rgba(view.color)
        self.keys = [self.key_label(key) for key, _ in view.rows]
        self.acts = [self.act_label(act) for _, act in view.rows]
        self.key_ws = [max(self.KEY_MIN_W, math.ceil(k.width) + 2 * self.KEY_PAD_X) for k in self.keys]
        self.col1 = max(self.key_ws)
        self.col2 = math.ceil(max(a.width for a in self.acts))
        self.rows_w = self.col1 + self.COL_GAP + self.col2
        n = len(self.keys)
        self.rows_h = n * self.KEY_H + (n - 1) * self.ROW_GAP
        self.rows_x = 0.0
        self.rows_y = 0.0
        self.size = (0.0, 0.0)
        self.layout()

    def key_x(self, i):
        return self.rows_x

    def draw_rows(self, progress):
        for i, (key, act) in enumerate(zip(self.keys, self.acts)):
            k, dx = progress(i)
            if k <= 0.0:
                continue
            y = self.rows_y + i * (self.KEY_H + self.ROW_GAP)
            self.draw_key(key, self.key_x(i) + dx, y, self.key_ws[i], k)
            act.draw_mid(self.rows_x + self.col1 + self.COL_GAP + dx, y, self.KEY_H, k)

    def battery_width(self, fnt):
        """電池のアイコンと数字に確保する幅。数字は 100% の幅で取る。show_battery が false なら 0"""
        if not self.show_battery:
            return 0.0
        return battery_block_width(math.ceil(Label("100%", fnt, white(1.0)).width))

    def battery_color(self, normal):
        """残量の表示の色。少なければ赤"""
        return rgba(LOW_BATTERY_COLOR) if battery_low(self.battery) else normal

    def draw_battery_icon(self, x, y, color):
        """本体の左上 (x, y) に電池のアイコンを描く"""
        body, nub, fill = battery_icon(x, y, self.battery)
        bx, by, bw, bh = body
        edge = NSBezierPath.bezierPathWithRect_(NSMakeRect(bx + 0.5, by + 0.5, bw - 1, bh - 1))
        edge.setLineWidth_(1.0)
        color.setStroke()
        edge.stroke()
        fill_rect(*nub, color)
        if fill[2] > 0:
            fill_rect(*fill, color)

    def draw_battery(self, right, mid_y, fnt, color):
        """確保した幅の右端 right、縦の中心 mid_y に、アイコンと数字を横に並べて描く。残量が分からなければ描かない"""
        if not self.show_battery or self.battery is None:
            return
        color = self.battery_color(color)
        x = right - self.battery_width(fnt)
        top = mid_y - BATTERY_ICON_H / 2.0
        self.draw_battery_icon(x, top, color)
        Label(battery_text(self.battery), fnt, color).draw_mid(
            x + BATTERY_ICON_W + BATTERY_NUB_W + BATTERY_GAP, top, BATTERY_ICON_H)


class PlainStyle(Style):
    KEY_H, KEY_MIN_W, KEY_PAD_X, ROW_GAP, COL_GAP = 23, 32, 7, 7, 10
    PAD_T, PAD_R, PAD_B, PAD_L = 12, 18, 14, 14
    NAME_H = 12.5

    def key_label(self, text):
        return Label(text, font(12.5, DIN_ALT), rgba("#1E2226"))

    def act_label(self, text):
        return Label(text, font(14, SANS_W5), rgba(PAPER))

    def layout(self):
        self.name = Label(self.view.name, font(12.5, SANS_W6), rgba("#DDE1E4"))
        self.bat_font = font(12.5, DIN_ALT)
        bat_w = self.battery_width(self.bat_font)
        self.rows_x = self.PAD_L
        self.rows_y = self.PAD_T + self.NAME_H + 10
        head_w = math.ceil(self.name.width) + 1 + (16 + bat_w if bat_w else 0)
        self.inner_w = max(self.rows_w, head_w)
        self.size = (self.PAD_L + self.inner_w + self.PAD_R, self.rows_y + self.rows_h + self.PAD_B)

    def draw(self, progress):
        w, h = self.size
        rgba("#1E2226", self.a).setFill()
        rounded(0, 0, w, h, 14).fill()
        white(0.08).setStroke()
        edge = rounded(0.5, 0.5, w - 1, h - 1, 13.5)
        edge.setLineWidth_(1.0)
        edge.stroke()
        self.name.draw_mid(self.PAD_L + 1, self.PAD_T, self.NAME_H)
        self.draw_battery(self.PAD_L + self.inner_w, self.PAD_T + self.NAME_H / 2.0, self.bat_font, rgba("#DDE1E4"))
        self.draw_rows(progress)

    def draw_key(self, label, x, y, w, k):
        cap = rounded(x, y, w, self.KEY_H, 6)
        faded(self.tint, k).setFill()
        cap.fill()
        NSGraphicsContext.saveGraphicsState()
        cap.addClip()
        fill_rect(x, y + self.KEY_H - 2, w, 2, black(0.2 * k))    # キーの下端の陰
        NSGraphicsContext.restoreGraphicsState()
        label.draw_mid(x + (w - label.width) / 2.0, y + 0.5, self.KEY_H, k)

    def draw_mask(self):
        w, h = self.size
        black(1.0).setFill()
        rounded(0, 0, w, h, 14).fill()


class TacticalStyle(Style):
    margin_x, margin_y = 0, 30
    KEY_H, KEY_MIN_W, KEY_PAD_X, ROW_GAP, COL_GAP = 22, 40, 8, 6, 12
    PAD_T, PAD_R, PAD_B, PAD_L = 14, 34, 16, 96
    HEAD_H = 37
    BG = "#090D11"

    def key_label(self, text):
        return Label(text, font(16, DIN_COND), rgba("#0A0E12"), kern=0.8)

    def act_label(self, text):
        return Label(text, font(14, SANS_W6), rgba(PAPER), kern=0.7, shadow=(black(0.6), 3.0, -1.0))

    def layout(self):
        self.num = Label(self.view.number, font(50, DIN_COND), self.tint)
        self.name = Label(self.view.name.upper(), font(18, DIN_COND), rgba(PAPER), kern=3.24)
        self.bat_font = font(15, DIN_COND)
        bat_w = self.battery_width(self.bat_font)
        head_w = math.ceil(self.num.width) + 10 + math.ceil(self.name.width) + 28 + (bat_w + 16 if bat_w else 0)
        self.inner_w = max(head_w, self.rows_w)
        self.rows_x = self.PAD_L
        self.rows_y = self.PAD_T + self.HEAD_H + 11
        self.size = (self.PAD_L + self.inner_w + self.PAD_R, self.rows_y + self.rows_h + self.PAD_B)

    def draw(self, progress):
        w, h = self.size
        fade_in_gradient(self.BG, 0.44, self.a).drawInRect_angle_(NSMakeRect(0, 0, w, h), 0.0)
        fill_rect(w - 5, 0, 5, h, self.tint)

        # 中身を右上基準で傾ける: x' = x - SKEW * (y - PAD_T)
        NSGraphicsContext.saveGraphicsState()
        skew = NSAffineTransform.transform()
        skew.setTransformStruct_((1.0, 0.0, -SKEW, 1.0, SKEW * self.PAD_T, 0.0))
        skew.concat()
        head_bottom = self.PAD_T + self.HEAD_H
        self.num.draw(self.PAD_L, head_bottom)
        name_x = self.PAD_L + math.ceil(self.num.width) + 10
        self.name.draw(name_x, head_bottom - 7)
        fill_rect(name_x, head_bottom - 1, self.PAD_L + self.inner_w - name_x, 1, white(0.5))
        self.draw_battery(self.PAD_L + self.inner_w, head_bottom - 7 - self.name.cap / 2.0, self.bat_font, rgba(PAPER))
        self.draw_rows(progress)
        NSGraphicsContext.restoreGraphicsState()

    def draw_key(self, label, x, y, w, k):
        h = self.KEY_H
        faded(self.tint, k).setFill()
        polygon([(x + 6, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y + 6)]).fill()
        label.draw_mid(x + (w - label.width) / 2.0, y + 1, h, k)

    def draw_mask(self):
        w, h = self.size
        fade_in_gradient("#000000", 0.44, 1.0).drawInRect_angle_(NSMakeRect(0, 0, w, h), 0.0)


class SumiStyle(Style):
    margin_x, margin_y = 0, 30
    KEY_H, KEY_MIN_W, KEY_PAD_X, ROW_GAP, COL_GAP = 28, 28, 7, 8, 12
    PAD_T, PAD_B, PAD_L = 16, 18, 104
    BANNER_W, BANNER_RIGHT, BANNER_GAP = 27, 26, 18
    BANNER_PAD_T, BANNER_PAD_B, BANNER_NOTCH = 12, 20, 9
    BANNER_SIZE = 15
    BANNER_TRACK = 0.22 * 15    # 字間
    BG = "#0F0C09"
    GOLD = "#C8A45A"
    IVORY = "#F3EBDA"
    BATTERY_TOP = 10            # 短冊の下端から電池のアイコンまで
    BATTERY_TEXT_GAP = 5        # アイコンから数字まで
    BATTERY_TEXT_H = 13

    def key_label(self, text):
        return Label(text, font(12.5, MINCHO), rgba(self.IVORY))

    def act_label(self, text):
        return Label(text, font(15, MINCHO), rgba(self.IVORY), kern=1.5, shadow=(black(0.7), 3.0, -1.0))

    def key_x(self, i):
        return self.rows_x + (self.col1 - self.key_ws[i]) / 2.0    # 輪は列の中で中央寄せ

    def layout(self):
        # 短冊の文字: 全角は正立で1字ずつ、半角の連なりは時計回りに倒して置く
        ink = rgba("#17120C")
        fnt = font(self.BANNER_SIZE, MINCHO)
        self.banner_items = []      # (種別, Label, 縦方向に占める長さ)
        for ch in self.view.daiji:
            self.banner_items.append(("up", Label(ch, fnt, ink), self.BANNER_SIZE + self.BANNER_TRACK))
        self.banner_items.append(("gap", None, 9.0))
        run = ""
        for ch in self.view.name + "\0":
            wide = ch != "\0" and unicodedata.east_asian_width(ch) in ("W", "F")
            if run and (wide or ch == "\0"):
                label = Label(run, fnt, ink, kern=self.BANNER_TRACK)
                self.banner_items.append(("side", label, label.width + self.BANNER_TRACK))
                run = ""
            if wide:
                self.banner_items.append(("up", Label(ch, fnt, ink), self.BANNER_SIZE + self.BANNER_TRACK))
            elif ch != "\0":
                run += ch
        text_len = sum(item[2] for item in self.banner_items)
        self.banner_h = self.BANNER_PAD_T + text_len + self.BANNER_PAD_B

        self.bat_font = font(13, DIN_COND)
        battery_h = (self.BATTERY_TOP + BATTERY_ICON_H + self.BATTERY_TEXT_GAP + self.BATTERY_TEXT_H
                     if self.show_battery else 0)
        inner_h = max(self.rows_h, self.banner_h + battery_h - self.PAD_T)
        self.rows_x = self.PAD_L
        self.rows_y = self.PAD_T + (inner_h - self.rows_h) / 2.0
        self.banner_x = self.PAD_L + self.rows_w + self.BANNER_GAP
        self.size = (self.banner_x + self.BANNER_W + self.BANNER_RIGHT, self.PAD_T + inner_h + self.PAD_B)

    def draw(self, progress):
        w, h = self.size
        fade_in_gradient(self.BG, 0.46, self.a).drawInRect_angle_(NSMakeRect(0, 0, w, h), 0.0)
        line = fade_in_gradient(self.GOLD, 0.55, 1.0)
        line.drawInRect_angle_(NSMakeRect(0, 0, w, 1), 0.0)
        line.drawInRect_angle_(NSMakeRect(0, h - 1, w, 1), 0.0)
        self.draw_banner()
        self.draw_battery_below_banner()
        self.draw_rows(progress)

    def draw_banner(self):
        x, bw, bh = self.banner_x, self.BANNER_W, self.banner_h
        self.tint.setFill()
        polygon([(x, 0), (x + bw, 0), (x + bw, bh), (x + bw / 2.0, bh - self.BANNER_NOTCH), (x, bh)]).fill()
        cx = x + bw / 2.0
        y = self.BANNER_PAD_T
        for kind, label, length in self.banner_items:
            if kind == "up":
                label.draw(cx - label.width / 2.0, y + self.BANNER_SIZE * 0.88)
            elif kind == "side":
                NSGraphicsContext.saveGraphicsState()
                turn = NSAffineTransform.transform()
                turn.translateXBy_yBy_(cx, y)
                turn.rotateByDegrees_(90.0)     # 左上原点なので見た目は時計回り
                turn.concat()
                label.draw(0.0, label.cap / 2.0)
                NSGraphicsContext.restoreGraphicsState()
            y += length

    def draw_battery_below_banner(self):
        """短冊の下に、アイコンと、その下に数字を、短冊の中心に合わせて描く。残量が分からなければ描かない"""
        if not self.show_battery or self.battery is None:
            return
        color = self.battery_color(rgba(self.IVORY))
        cx = self.banner_x + self.BANNER_W / 2.0
        top = self.banner_h + self.BATTERY_TOP
        self.draw_battery_icon(cx - (BATTERY_ICON_W + BATTERY_NUB_W) / 2.0, top, color)
        label = Label(battery_text(self.battery), self.bat_font, color)
        label.draw_mid(cx - label.width / 2.0, top + BATTERY_ICON_H + self.BATTERY_TEXT_GAP, self.BATTERY_TEXT_H)

    def draw_key(self, label, x, y, w, k):
        h = self.KEY_H
        ring = rounded(x + 0.75, y + 0.75, w - 1.5, h - 1.5, (h - 1.5) / 2.0)
        rgba(self.BG, 0.35 * k).setFill()
        ring.fill()
        faded(self.tint, k).setStroke()
        ring.setLineWidth_(1.5)
        ring.stroke()
        label.draw_mid(x + (w - label.width) / 2.0, y + 0.5, h, k)

    def draw_mask(self):
        w, h = self.size
        fade_in_gradient("#000000", 0.46, 1.0).drawInRect_angle_(NSMakeRect(0, 0, w, h), 0.0)


class CyberStyle(Style):
    outset = 16
    KEY_H, KEY_MIN_W, KEY_PAD_X, ROW_GAP, COL_GAP = 22, 38, 7, 6, 12
    PAD_T, PAD_R, PAD_B, PAD_L = 34, 22, 16, 18
    CUT = 14
    TAG_X, TAG_H = 14, 23
    BG = "#070B14"

    def key_label(self, text):
        return Label(text, font(15, DIN_COND), self.tint, kern=1.2)

    def act_label(self, text):
        return Label(text, font(14, SANS_W5), rgba("#EAF4FF"), kern=0.7,
                     shadow=(self.tint.colorWithAlphaComponent_(0.55), 9.0, 0.0))

    def layout(self):
        ink = rgba("#070B14")
        self.tag_num = Label(self.view.number, font(15, DIN_COND), ink, kern=2.7)
        self.tag_name = Label(self.view.name.upper(), font(15, DIN_COND), ink, kern=2.7)
        self.tag_w = 10 + math.ceil(self.tag_num.width) + 9 + math.ceil(self.tag_name.width) + 20
        self.bat_font = font(13, DIN_COND)
        bat_w = self.battery_width(self.bat_font)
        widths = [self.PAD_L + self.rows_w + self.PAD_R, self.TAG_X + self.tag_w + 24]
        if bat_w:
            widths.append(self.TAG_X + self.tag_w + 16 + bat_w + self.PAD_R)    # タグと重ならないように
        self.frame_w = max(widths)
        self.frame_h = self.PAD_T + self.rows_h + self.PAD_B
        self.rows_x = self.outset + self.PAD_L
        self.rows_y = self.outset + self.PAD_T
        self.size = (self.frame_w + 2 * self.outset, self.frame_h + 2 * self.outset)

    def frame_path(self, inset=0.0):
        o, c = self.outset + inset, self.CUT
        w, h = self.frame_w - 2 * inset, self.frame_h - 2 * inset
        return polygon([(o + c, o), (o + w, o), (o + w, o + h - c), (o + w - c, o + h), (o, o + h), (o, o + c)])

    def draw(self, progress):
        o = self.outset
        rgba(self.BG, self.a).setFill()
        self.frame_path().fill()

        # 枠線。影を光として使う
        NSGraphicsContext.saveGraphicsState()
        make_shadow(self.tint.colorWithAlphaComponent_(0.8), 7.0).set()
        self.tint.setStroke()
        edge = self.frame_path(0.75)
        edge.setLineWidth_(1.5)
        edge.stroke()
        NSGraphicsContext.restoreGraphicsState()

        tx, th = o + self.TAG_X, self.TAG_H
        self.tint.setFill()
        polygon([(tx, o), (tx + self.tag_w, o), (tx + self.tag_w - 10, o + th), (tx, o + th)]).fill()
        self.tag_num.draw_mid(tx + 10, o + 1, th)
        self.tag_name.draw_mid(tx + 10 + math.ceil(self.tag_num.width) + 9, o + 1, th)
        self.draw_battery(o + self.frame_w - self.PAD_R, o + th / 2.0 + 1, self.bat_font, rgba("#EAF4FF"))
        self.draw_rows(progress)

    def draw_key(self, label, x, y, w, k):
        h = self.KEY_H
        box = NSBezierPath.bezierPathWithRect_(NSMakeRect(x + 0.5, y + 0.5, w - 1, h - 1))
        self.tint.colorWithAlphaComponent_(0.16 * k).setFill()
        box.fill()
        NSGraphicsContext.saveGraphicsState()
        make_shadow(self.tint.colorWithAlphaComponent_(0.45 * k), 7.0).set()
        faded(self.tint, k).setStroke()
        box.setLineWidth_(1.0)
        box.stroke()
        NSGraphicsContext.restoreGraphicsState()
        label.draw_mid(x + (w - label.width) / 2.0, y + 1, h, k)

    def draw_mask(self):
        black(1.0).setFill()
        self.frame_path().fill()


STYLE_CLASSES = {"tactical": TacticalStyle, "sumi": SumiStyle, "cyber": CyberStyle, "plain": PlainStyle}


# ---------------------------------------------------------------- 窓

class NapeProHintCanvas(NSView):
    """ヒントを描くビュー。描画の中身は painter（Python の関数）に任せる"""

    def isFlipped(self):
        return True

    def drawRect_(self, rect):
        painter = getattr(self, "painter", None)
        if painter is not None:
            painter()


class HintHUD:
    """ヒント窓の本体。メインスレッドから使う"""

    def __init__(self, cfg, work):
        self.cfg = cfg
        self.work = work            # 窓を置く作業領域 (x, y, 幅, 高さ)。左下原点の画面座標
        self.layer = None
        self.battery = None         # バッテリー残量（%）。分からなければ None
        self.style = None
        self._shown = False
        self._anim_start = None     # 滑り込みの開始時刻。None なら静止
        self._anim_len = 0.0
        self._token = 0             # 古いタイマーを無効にするための世代番号
        self._backdrop = None       # render_png 用の背景色
        self._hover = 1.0           # 窓の濃さの倍率。ポインタが重なっている間だけ 1 より小さい
        self._watch_token = 0       # 古いポインタ監視を止めるための世代番号

        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 200, 100),
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered, False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setLevel_(NSStatusWindowLevel)
        panel.setIgnoresMouseEvents_(True)
        panel.setHasShadow_(False)
        panel.setHidesOnDeactivate_(False)
        panel.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | NSWindowCollectionBehaviorFullScreenAuxiliary
                                     | NSWindowCollectionBehaviorStationary)
        panel.setAlphaValue_(0.0)
        self.panel = panel

        content = panel.contentView()
        self.effect = NSVisualEffectView.alloc().initWithFrame_(content.bounds())
        self.effect.setMaterial_(NSVisualEffectMaterialHUDWindow)
        self.effect.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
        self.effect.setState_(NSVisualEffectStateActive)
        self.effect.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameVibrantDark"))
        content.addSubview_(self.effect)
        self.canvas = NapeProHintCanvas.alloc().initWithFrame_(content.bounds())
        self.canvas.painter = self._paint
        content.addSubview_(self.canvas)

    # ---- 公開

    def apply_config(self, cfg):
        old = self.cfg
        self.cfg = cfg
        if not same_hint_display(old, cfg, self.layer):
            self._refresh()

    def set_layer(self, layer):
        if layer == self.layer and (self.style is not None) == self._shown:
            return
        self.layer = layer
        self._refresh()

    def set_battery(self, percent):
        """残量を覚え、表示中なら描き直す。幅は確保してあるので窓の大きさは変わらず、滑り込みもやり直さない"""
        if percent == self.battery:
            return
        self.battery = percent
        if self.style is not None:
            self.style.battery = percent
            self.canvas.setNeedsDisplay_(True)

    def move_to(self, work):
        """別の作業領域へ窓を移す。表示中なら位置だけを変え、滑り込みはやり直さない"""
        self.work = work
        if self.style is not None:
            w, h = self.style.size
            self._place(math.ceil(w), math.ceil(h))

    def close(self):
        """窓を閉じる。動いているタイマーは世代番号を進めて止める"""
        self.style = None
        self._shown = False
        self._token += 1
        self._watch_token += 1
        self.panel.orderOut_(None)
        canvas = getattr(self, "canvas", None)
        if canvas is not None:
            canvas.painter = None   # self._paint との循環参照を切る

    def render_png(self, path, backdrop=None):
        """確認用: いまの内容を PNG に書き出す。backdrop は背景色 (#RRGGBB)"""
        if self.style is None:
            raise ValueError("表示するヒントがありません")
        self._anim_start = None
        self._backdrop = backdrop
        bounds = self.canvas.bounds()
        rep = self.canvas.bitmapImageRepForCachingDisplayInRect_(bounds)
        self.canvas.cacheDisplayInRect_toBitmapImageRep_(bounds, rep)
        self._backdrop = None
        rep.representationUsingType_properties_(NSBitmapImageFileTypePNG, None).writeToFile_atomically_(path, True)

    # ---- 内部

    def _refresh(self):
        view = hint_view(self.cfg, self.layer)
        if view is None:
            self._hide()
            return
        blur = self.cfg.hint_blur
        opacity = self.cfg.hint_opacity * (BLUR_SCRIM if blur else 1.0)
        self.style = STYLE_CLASSES[self.cfg.hint_style](view, opacity, self.cfg.show_battery, self.battery)
        w, h = self.style.size
        w, h = math.ceil(w), math.ceil(h)

        self._place(w, h)
        bounds = NSMakeRect(0, 0, w, h)
        self.effect.setFrame_(bounds)
        self.canvas.setFrame_(bounds)
        self.effect.setHidden_(not blur)
        if blur:
            self.effect.setMaskImage_(self._mask_image(w, h))

        self._token += 1
        reduce_motion = NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()
        if reduce_motion:
            self._anim_start = None
        else:
            self._anim_start = time.monotonic()
            self._anim_len = ROW_SLIDE + ROW_STAGGER * (len(view.rows) - 1)
            AppHelper.callLater(1.0 / 60.0, self._tick, self._token)
        self.canvas.setNeedsDisplay_(True)

        if not self._shown:
            self._shown = True
            self._hover = self._hover_now()
            self.panel.orderFrontRegardless()
            self._fade_to(self._hover, SHOW_FADE)
            self._watch_token += 1
            AppHelper.callLater(HOVER_POLL, self._watch_pointer, self._watch_token)

    def _place(self, w, h):
        """作業領域の右下（または右上）に窓を置く"""
        x0, y0, area_w, area_h = self.work
        out = self.style.outset
        x = x0 + area_w - self.style.margin_x - w + out
        if self.cfg.hint_position == "top-right":
            y = y0 + area_h - self.style.margin_y - h + out
        else:
            y = y0 + self.style.margin_y - out
        self.panel.setFrame_display_(NSMakeRect(x, y, w, h), False)

    def _hide(self):
        self.style = None
        self._anim_start = None
        self._token += 1
        if not self._shown:
            return
        self._shown = False
        self._fade_to(0.0, 0.2)
        AppHelper.callLater(0.25, self._order_out, self._token)

    def _order_out(self, token):
        if token == self._token and not self._shown:
            self.panel.orderOut_(None)

    def _watch_pointer(self, token):
        """ポインタが重なったら薄くし、離れたら戻す。表示している間、一定間隔で自分を呼び直す

        窓はマウス操作を素通しするので、出入りの通知は届かない。そのため位置を見に行く。
        """
        if token != self._watch_token or not self._shown:
            return
        factor = self._hover_now()
        if factor != self._hover:
            self._hover = factor
            self._fade_to(factor, HOVER_FADE)
        AppHelper.callLater(HOVER_POLL, self._watch_pointer, token)

    def _hover_now(self):
        # 発光などのための透明な余白 (outset) は除き、見えている部分だけで判定する
        frame = self.panel.frame()
        out = self.style.outset if self.style is not None else 0
        visible = (frame.origin.x + out, frame.origin.y + out,
                   frame.size.width - 2 * out, frame.size.height - 2 * out)
        return hover_factor(self.cfg, visible, pointer_location())

    def _fade_to(self, alpha, seconds):
        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(seconds)
        self.panel.animator().setAlphaValue_(alpha)
        NSAnimationContext.endGrouping()

    def _tick(self, token):
        if token != self._token or self._anim_start is None:
            return
        if time.monotonic() - self._anim_start >= self._anim_len:
            self._anim_start = None
        else:
            AppHelper.callLater(1.0 / 60.0, self._tick, token)
        self.canvas.setNeedsDisplay_(True)

    def _progress(self, i):
        """i 行目の (不透明度, 右へのずれ)。滑り込みが終わっていれば (1, 0)"""
        if self._anim_start is None:
            return 1.0, 0.0
        t = (time.monotonic() - self._anim_start - ROW_STAGGER * i) / ROW_SLIDE
        t = min(1.0, max(0.0, t))
        eased = 1.0 - (1.0 - t) ** 3
        return eased, (1.0 - eased) * ROW_SHIFT

    def _paint(self):
        if self._backdrop is not None:
            rgba(self._backdrop).setFill()
            NSBezierPath.fillRect_(self.canvas.bounds())
        if self.style is not None:
            self.style.draw(self._progress)

    def _mask_image(self, w, h):
        """ぼかしをかける範囲。不透明な部分だけがぼける"""
        style = self.style

        def draw(rect):
            style.draw_mask()
            return True

        return NSImage.imageWithSize_flipped_drawingHandler_((w, h), True, draw)
