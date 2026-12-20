"""
Nape Pro Layer Toast: OS に依存しない共通処理

設定ファイル (layers.json) の読込・検証・再読込・値の書き換え、レイヤーの色の割当、
ヒント表示用のデータ生成、Raw HID レポートの解析を受け持つ。
標準ライブラリだけで動き、GUI には触れない。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass, field, replace
from typing import Optional

KEYCHRON_VID = 0x3434
RAW_USAGE_PAGE = 0xFF60
MSG_LAYER = 0xA3
MSG_BATTERY = 0xA7
BATTERY_REPORT = 0x30   # a7 30 <残量%> がデバイスから自発的に届く（2026-12-20 の実測）
BATTERY_SAMPLES = 5     # 残量の揺れをならすのに使う直近の回数
LOW_BATTERY = 20        # この % 以下なら残量の表示を赤くする
LOW_BATTERY_COLOR = "#E5484D"
BATTERY_ICON_W = 22     # 電池のアイコンの本体の幅（端子を除く）
BATTERY_ICON_H = 11
BATTERY_NUB_W = 2       # 電池の端子
BATTERY_NUB_H = 5
BATTERY_GAP = 5         # アイコンと数字のあいだ
GESTURE_LAYER = 8   # 内部番号 9 (MO(9))
SCROLL_LAYER = 9    # 内部番号 10 (MO(10))

# Raw HID の接続先を製品名で見分ける。前にあるものほど優先する。
#   nape: Nape Pro 本体（USB 接続）
#   link: Keychron の 2.4GHz レシーバー（製品名は「Keychron Link-KM」など。Nape Pro の名前は出ない）
RAW_PRODUCT_HINTS = ("nape", "link")

STYLES = ("tactical", "sumi", "cyber", "plain")
POSITIONS = ("bottom-right", "top-right")
TOAST_DISPLAYS = ("main", "pointer", "all")             # トーストを出す画面
HINT_DISPLAYS = ("main", "pointer", "follow", "all")    # ヒント窓を出す画面
DEFAULT_DISPLAY = "main"
DEFAULT_STYLE = "tactical"
DEFAULT_POSITION = "bottom-right"
DEFAULT_OPACITY = 0.6
MIN_OPACITY, MAX_OPACITY = 0.2, 1.0
DEFAULT_HOVER_OPACITY = 0.15    # ポインタが重なっている間の濃さ（通常時に対する割合）
HOVER_POLL = 0.1                # ポインタの位置を確かめる間隔（秒）
DEFAULT_DURATION = 1.0
MAX_DURATION = 60.0             # トーストの表示秒数の上限

# レイヤー番号の下1桁で決まる既定の色
PALETTE = (
    "#E9E4D8", "#F2B13E", "#9DB7E8", "#F08A6E", "#A8D672",
    "#F29BC1", "#6EC3F0", "#C3A6F2", "#E8D35A", "#62C6B5",
)
DAIJI = "零壱弐参肆伍陸漆捌玖"

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class ConfigError(Exception):
    """設定ファイルを読めない、または JSON として不正なとき"""


@dataclass(frozen=True)
class Config:
    names: dict = field(default_factory=dict)       # "1" -> "Nav"
    show_gesture_scroll: bool = True
    show_dpi: bool = True
    show_hints: bool = True
    show_battery: bool = True
    duration: float = DEFAULT_DURATION
    hints: dict = field(default_factory=dict)       # 1 -> (("M1", "コピー"), ...)
    hint_style: str = DEFAULT_STYLE
    hint_opacity: float = DEFAULT_OPACITY
    hint_blur: bool = True
    hint_hover_opacity: float = DEFAULT_HOVER_OPACITY
    hint_position: str = DEFAULT_POSITION
    hint_display: str = DEFAULT_DISPLAY
    toast_display: str = DEFAULT_DISPLAY
    colors: dict = field(default_factory=dict)      # 1 -> "#F2B13E"
    apps: dict = field(default_factory=dict)        # "photoshop" -> {0: (("M1", "ブラシ"),), 2: ()}
    warnings: tuple = ()


@dataclass(frozen=True)
class HintView:
    """ヒント窓1枚ぶんの表示データ"""
    layer: int
    number: str     # "01"
    daiji: str      # "壱"
    name: str       # "Nav"（名前がなければ "Layer 1"）
    color: str      # "#F2B13E"
    rows: tuple     # (("M1", "コピー"), ...)


@dataclass(frozen=True)
class FrontApp:
    """前面のアプリ

    ids: 照合に使う識別子の並び（macOS は (bundle id, 表示名)、Windows は (実行ファイル名,)）。取れなかったものは入れない。
    name: メニューに出す表示名。ident: メニューから写す識別子。
    """
    ids: tuple
    name: str
    ident: str


@dataclass(frozen=True)
class MenuToggle:
    """メニューのオン／オフの項目。key は Config の属性名と layers.json のキー"""
    key: str
    label: str


@dataclass(frozen=True)
class MenuChoice:
    """メニューの選択肢の項目（サブメニュー）。options は ((値, 表示名), ...)"""
    key: str
    label: str
    options: tuple


DISPLAY_LABELS = {"main": "メイン", "pointer": "ポインタのある画面", "follow": "ポインタに追従", "all": "全部の画面"}

# メニューバー／タスクトレイのメニュー。None は区切り線。Quit は OS 側で最後に足す
MENU_ITEMS = (
    MenuToggle("show_hints", "ヒントを表示"),
    MenuChoice("hint_style", "スタイル", tuple((style, style) for style in STYLES)),
    MenuChoice("hint_position", "表示位置", (("bottom-right", "右下"), ("top-right", "右上"))),
    MenuChoice("hint_display", "ヒントを出す画面", tuple((d, DISPLAY_LABELS[d]) for d in HINT_DISPLAYS)),
    MenuToggle("show_battery", "バッテリー残量"),
    None,
    MenuChoice("toast_display", "トーストを出す画面", tuple((d, DISPLAY_LABELS[d]) for d in TOAST_DISPLAYS)),
    MenuToggle("show_dpi", "DPI のトースト"),
    MenuToggle("show_gesture_scroll", "ジェスチャー・スクロールのトースト"),
)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _layer_key(key):
    """設定のキーをレイヤー番号にする。番号でなければ None"""
    try:
        layer = int(str(key))
    except ValueError:
        return None
    return layer if layer >= 0 else None


def _parse_hints(raw, warn, label="hints", allow_empty=False):
    """hints を検証する。allow_empty なら空の配列を空のタプルとして残す（アプリ用のヒントでレイヤーを消すため）"""
    if not isinstance(raw, dict):
        warn(f"{label} はレイヤー番号をキーにしたオブジェクトで書いてください")
        return {}
    hints = {}
    for key, rows in raw.items():
        layer = _layer_key(key)
        if layer is None:
            warn(f"{label} のキー {key!r} はレイヤー番号ではありません")
            continue
        if not isinstance(rows, list):
            warn(f"{label}[{key}] は配列で書いてください")
            continue
        valid = []
        for i, row in enumerate(rows):
            if (isinstance(row, (list, tuple)) and len(row) == 2
                    and isinstance(row[0], str) and isinstance(row[1], str)):
                valid.append((row[0], row[1]))
            else:
                warn(f'{label}[{key}] の {i + 1} 行目は ["ボタン", "機能"] の形で書いてください')
        if valid:
            hints[layer] = tuple(valid)
        elif allow_empty and not rows:
            hints[layer] = ()
    return hints


def _app_key(name):
    """アプリのキーを照合用の形にする（小文字にし、末尾の .exe を除く）"""
    key = str(name).lower()
    return key[:-4] if key.endswith(".exe") else key


def _parse_apps(raw, warn):
    if not isinstance(raw, dict):
        warn("apps はアプリの識別子をキーにしたオブジェクトで書いてください")
        return {}
    apps = {}
    first_names = {}
    for name, value in raw.items():
        if not isinstance(value, dict):
            warn(f'apps[{name}] は {{"hints": {{...}}}} の形で書いてください')
            continue
        app_key = _app_key(name)
        if not app_key:
            warn(f"apps[{name}] はアプリの識別子になっていません")
            continue
        if app_key in apps:
            warn(f"apps[{name}] は apps[{first_names[app_key]}] と同じアプリを指すため読み飛ばします")
            continue
        for key in value:
            if key != "hints":
                warn(f"apps[{name}] のキー {key!r} は使えません（hints だけ書けます）")
        first_names[app_key] = name
        apps[app_key] = _parse_hints(value.get("hints", {}), warn,
                                            label=f"apps[{name}].hints", allow_empty=True)
    return apps


def _parse_colors(raw, warn):
    if not isinstance(raw, dict):
        warn("colors はレイヤー番号をキーにしたオブジェクトで書いてください")
        return {}
    colors = {}
    for key, value in raw.items():
        layer = _layer_key(key)
        if layer is None:
            warn(f"colors のキー {key!r} はレイヤー番号ではありません")
        elif not (isinstance(value, str) and _COLOR_RE.match(value)):
            warn(f"colors[{key}] は #RRGGBB の形で書いてください")
        else:
            colors[layer] = value.upper()
    return colors


def parse_config(raw) -> Config:
    """辞書を検証して Config にする。直せる誤りは既定値に戻し、warnings に理由を残す"""
    if not isinstance(raw, dict):
        raise ConfigError("設定の最上位はオブジェクト（{ ... }）で書いてください")
    warnings = []
    warn = warnings.append

    names = {}
    raw_names = raw.get("names", {})
    if isinstance(raw_names, dict):
        names = {str(k): ("" if v is None else str(v)) for k, v in raw_names.items()}
    else:
        warn("names はレイヤー番号をキーにしたオブジェクトで書いてください")
    names.setdefault(str(GESTURE_LAYER), "Gesture")
    names.setdefault(str(SCROLL_LAYER), "Scroll")

    duration = raw.get("duration", DEFAULT_DURATION)
    if not (_is_number(duration) and math.isfinite(duration) and duration > 0):
        warn("duration は 0 より大きい数値で書いてください")
        duration = DEFAULT_DURATION
    elif duration > MAX_DURATION:
        warn(f"duration は {MAX_DURATION:g} 秒までに丸めました")
        duration = MAX_DURATION

    show_gesture_scroll = raw.get("show_gesture_scroll", True)
    if not isinstance(show_gesture_scroll, bool):
        warn("show_gesture_scroll は true か false で書いてください")
        show_gesture_scroll = True

    show_dpi = raw.get("show_dpi", True)
    if not isinstance(show_dpi, bool):
        warn("show_dpi は true か false で書いてください")
        show_dpi = True

    show_hints = raw.get("show_hints", True)
    if not isinstance(show_hints, bool):
        warn("show_hints は true か false で書いてください")
        show_hints = True

    show_battery = raw.get("show_battery", True)
    if not isinstance(show_battery, bool):
        warn("show_battery は true か false で書いてください")
        show_battery = True

    style = raw.get("hint_style", DEFAULT_STYLE)
    if style not in STYLES:
        warn(f"hint_style {style!r} は使えません（{' / '.join(STYLES)}）")
        style = DEFAULT_STYLE

    position = raw.get("hint_position", DEFAULT_POSITION)
    if position not in POSITIONS:
        warn(f"hint_position {position!r} は使えません（{' / '.join(POSITIONS)}）")
        position = DEFAULT_POSITION

    toast_display = raw.get("toast_display", DEFAULT_DISPLAY)
    if toast_display not in TOAST_DISPLAYS:
        warn(f"toast_display {toast_display!r} は使えません（{' / '.join(TOAST_DISPLAYS)}）")
        toast_display = DEFAULT_DISPLAY

    hint_display = raw.get("hint_display", DEFAULT_DISPLAY)
    if hint_display not in HINT_DISPLAYS:
        warn(f"hint_display {hint_display!r} は使えません（{' / '.join(HINT_DISPLAYS)}）")
        hint_display = DEFAULT_DISPLAY

    opacity = raw.get("hint_opacity", DEFAULT_OPACITY)
    if not _is_number(opacity):
        warn("hint_opacity は数値で書いてください")
        opacity = DEFAULT_OPACITY
    elif not MIN_OPACITY <= opacity <= MAX_OPACITY:
        warn(f"hint_opacity は {MIN_OPACITY}〜{MAX_OPACITY} の範囲に丸めました")
        opacity = min(MAX_OPACITY, max(MIN_OPACITY, opacity))

    blur = raw.get("hint_blur", True)
    if not isinstance(blur, bool):
        warn("hint_blur は true か false で書いてください")
        blur = True

    hover = raw.get("hint_hover_opacity", DEFAULT_HOVER_OPACITY)
    if not _is_number(hover):
        warn("hint_hover_opacity は数値で書いてください")
        hover = DEFAULT_HOVER_OPACITY
    elif not 0.0 <= hover <= 1.0:
        warn("hint_hover_opacity は 0〜1 の範囲に丸めました")
        hover = min(1.0, max(0.0, hover))

    return Config(
        names=names,
        show_gesture_scroll=show_gesture_scroll,
        show_dpi=show_dpi,
        show_hints=show_hints,
        show_battery=show_battery,
        duration=float(duration),
        hints=_parse_hints(raw["hints"], warn) if "hints" in raw else {},
        hint_style=style,
        hint_opacity=float(opacity),
        hint_blur=blur,
        hint_hover_opacity=float(hover),
        hint_position=position,
        hint_display=hint_display,
        toast_display=toast_display,
        colors=_parse_colors(raw["colors"], warn) if "colors" in raw else {},
        apps=_parse_apps(raw["apps"], warn) if "apps" in raw else {},
        warnings=tuple(warnings),
    )


def load_config(path) -> Config:
    """設定ファイルを読む。ファイルがなければ既定値、JSON が不正なら ConfigError"""
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return parse_config({})
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path} を読めません: {e}") from e
    return parse_config(raw)


# JSON の文字列・数値・true / false / null の値
_JSON_SCALAR = r'(?:"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null)'


def _loads_or_none(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def _insert_top_level(text, key, literal):
    """最後の } の前に "key": literal を足す。字下げと改行コードはファイルに合わせる"""
    newline = "\r\n" if "\r\n" in text else "\n"
    end = text.rstrip().rfind("}")
    head = text[:end].rstrip()
    tail = text[end:]
    entry = f"{json.dumps(key, ensure_ascii=False)}: {literal}"
    if head.endswith("{"):
        return f"{head}{newline}  {entry}{newline}{tail}"
    m = re.search(r'^([ \t]+)"', text, re.M)
    indent = m.group(1) if m else "  "
    return f"{head},{newline}{indent}{entry}{newline}{tail}"


def replace_top_level_value(text, key, value) -> str:
    """設定ファイルの中身 text の、最上位の key の値だけを value に変えた文字列を返す

    ほかの行（空白・改行・並び）はそのまま残す。key がなければ最後の } の前に足す。
    書き換えたあとに読み直し、key の変更だけが入っていることを確かめる。できなければ ConfigError。
    """
    try:
        old = json.loads(text)
    except ValueError as e:
        raise ConfigError(f"JSON として読めません: {e}") from e
    if not isinstance(old, dict):
        raise ConfigError("設定の最上位はオブジェクト（{ ... }）で書いてください")
    expected = dict(old)
    expected[key] = value
    literal = json.dumps(value, ensure_ascii=False)
    if key in old:
        pattern = re.compile(r'("' + re.escape(key) + r'"\s*:\s*)' + _JSON_SCALAR)
        for m in pattern.finditer(text):
            new = text[:m.start()] + m.group(1) + literal + text[m.end():]
            if _loads_or_none(new) == expected:
                return new
        raise ConfigError(f"{key} の値を書き換えられません")
    new = _insert_top_level(text, key, literal)
    if _loads_or_none(new) != expected:
        raise ConfigError(f"{key} を書き足せません")
    return new


def save_config_value(path, key, value):
    """設定ファイルの key の値を value にして保存する。値の部分だけを書き換え、ほかの行は変えない

    ファイルがなければ {"key": value} だけのファイルを作る。
    読めない・JSON が壊れている・書けないときは、ファイルに触れずに ConfigError を出す。
    """
    path = os.path.realpath(path)    # シンボリックリンクはリンク先を書き換え、リンクそのものは残す
    try:
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
    except FileNotFoundError:
        text = None
    except OSError as e:
        raise ConfigError(f"{path} を読めません: {e}") from e
    if text is None:
        new = json.dumps({key: value}, ensure_ascii=False, indent=2) + "\n"
    else:
        new = replace_top_level_value(text, key, value)
        if new == text:
            return    # 変わらないなら書かない（読み直しでヒントのアニメーションをやり直さないため）
    # 書きかけのファイルを読み直しに拾われないよう、一時ファイルに書いてから置き換える
    folder = os.path.dirname(path)
    try:
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".layers-", suffix=".tmp")
    except OSError as e:
        raise ConfigError(f"{path} に書けません: {e}") from e
    try:
        try:
            f = os.fdopen(fd, "w", encoding="utf-8", newline="")
        except BaseException:
            os.close(fd)
            raise
        with f:
            f.write(new)
        try:
            if text is not None:
                mode = os.stat(path).st_mode & 0o777    # 元のファイルの権限を引き継ぐ
            else:
                umask = os.umask(0)
                os.umask(umask)
                mode = 0o666 & ~umask    # 新しく作るファイルは、ふつうの作り方と同じ権限にする
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        if isinstance(e, OSError):
            raise ConfigError(f"{path} に書けません: {e}") from e
        raise


class ConfigWatcher:
    """設定ファイルの更新を検知して読み直す

    poll() は、更新があって読めたときだけ新しい Config を返す。
    読めなかったときは None を返し、理由を take_error() で1回だけ取り出せる。
    """

    def __init__(self, path):
        self.path = path
        self._stamp = self._read_stamp()
        self._error = None

    def _read_stamp(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def poll(self) -> Optional[Config]:
        stamp = self._read_stamp()
        if stamp == self._stamp:
            return None
        self._stamp = stamp
        try:
            return load_config(self.path)
        except ConfigError as e:
            self._error = str(e)
            return None

    def take_error(self) -> Optional[str]:
        error, self._error = self._error, None
        return error


def layer_color(cfg: Config, layer: int) -> str:
    """レイヤーの色 (#RRGGBB)。colors の指定を優先し、なければ既定パレット"""
    return cfg.colors.get(layer) or PALETTE[layer % len(PALETTE)]


def hints_for_app(cfg: Config, app: Optional[FrontApp]) -> dict:
    """前面のアプリに合わせた hints を返す

    app.ids を前から順に照合し、最初に一致したアプリの hints に書いたレイヤーだけ差し替える。
    空のタプルのレイヤーは取り除く。一致しない、または app が None なら cfg.hints をそのまま返す。
    """
    if app is None:
        return cfg.hints
    for ident in app.ids:
        layers = cfg.apps.get(_app_key(ident))
        if layers is not None:
            merged = dict(cfg.hints)
            for layer, rows in layers.items():
                if rows:
                    merged[layer] = rows
                else:
                    merged.pop(layer, None)
            return merged
    return cfg.hints


def front_app_label(app: Optional[FrontApp]) -> str:
    """メニューの先頭に出す前面のアプリの表示"""
    if app is None:
        return "前面のアプリ: 不明"
    if app.name != app.ident:
        return f"前面のアプリ: {app.name}（{app.ident}）"
    return f"前面のアプリ: {app.ident}"


def hint_view(cfg: Config, layer) -> Optional[HintView]:
    """そのレイヤーのヒント表示データ。ヒントの定義がなければ None"""
    if layer is None:
        return None
    rows = cfg.hints.get(layer)
    if not rows:
        return None
    return HintView(
        layer=layer,
        number=f"{layer:02d}",
        daiji="".join(DAIJI[int(d)] for d in str(layer)),
        name=cfg.names.get(str(layer)) or f"Layer {layer}",
        color=layer_color(cfg, layer),
        rows=rows,
    )


def same_hint_display(old: Config, new: Config, layer) -> bool:
    """設定が変わっても、そのレイヤーのヒント表示と他の設定が同じなら True（描き直し不要）"""
    return (hint_view(old, layer) == hint_view(new, layer)
            and replace(old, hints={}) == replace(new, hints={}))


def _contains(rect, point) -> bool:
    """点 (x, y) が矩形 (x, y, 幅, 高さ) に入っているか"""
    x, y, w, h = rect
    px, py = point
    return x <= px < x + w and y <= py < y + h


def hover_factor(cfg: Config, frame, pointer) -> float:
    """ヒント窓の濃さに掛ける倍率。ポインタが窓に重なっていれば hint_hover_opacity、それ以外は 1.0

    frame は窓の (x, y, 幅, 高さ)、pointer は同じ座標系の (x, y)。どちらかが分からなければ None を渡す。
    """
    if frame is None or pointer is None:
        return 1.0
    return cfg.hint_hover_opacity if _contains(frame, pointer) else 1.0


@dataclass(frozen=True)
class ScreenInfo:
    """画面1つぶんの範囲。矩形は (x, y, 幅, 高さ) で、座標系は各 OS のもの"""
    frame: tuple    # 画面全体
    work: tuple     # 作業領域（メニューバー・Dock・タスクバーを除く）


def _distance_sq(rect, point) -> float:
    """点から矩形 (x, y, 幅, 高さ) までの距離の2乗（矩形の中なら 0）"""
    x, y, w, h = rect
    dx = max(x - point[0], 0, point[0] - (x + w))
    dy = max(y - point[1], 0, point[1] - (y + h))
    return dx * dx + dy * dy


def target_screens(mode, screens, pointer) -> list:
    """表示モードに合わせて、窓を出す画面（ScreenInfo）の並びを返す

    screens は先頭をメインの画面とする。pointer はポインタ位置 (x, y)。分からなければ None。
      main            → メインの画面
      pointer, follow → ポインタのある画面。どの画面にも入っていなければ、ポインタに最も近い画面
                        （距離が同じならメインに近い側、ポインタが分からなければメインの画面）
      all             → 全部の画面
    """
    if not screens:
        return []
    if mode == "all":
        return list(screens)
    if mode in ("pointer", "follow") and pointer is not None:
        for screen in screens:
            if _contains(screen.frame, pointer):
                return [screen]
        # 画面の上端・右端ちょうど（半開区間の外）などでは、どの画面にも入らない。最も近い画面を選ぶ
        return [min(screens, key=lambda screen: _distance_sq(screen.frame, pointer))]
    return [screens[0]]


class HintGroup:
    """ヒント窓を、表示モード（hint_display）に合わせて画面ごとに持つ

    窓は make_hud(cfg, work) で作る。窓は apply_config(cfg) / set_layer(layer) / set_battery(percent) / move_to(work) / close() を持つ。
    get_screens() は ScreenInfo の並び（先頭がメインの画面）、get_pointer() はポインタ位置 (x, y) か None を返す。
    cfg.show_hints が false のあいだは、窓に None を渡して隠す（レイヤーは覚えておく）。
    窓に渡す設定は、hints を前面のアプリ（app）に合わせたもの。cfg は読み込んだ設定そのものを持つ。
    """

    def __init__(self, cfg, make_hud, get_screens, get_pointer):
        self.cfg = cfg
        self.app = None     # 前面のアプリ（FrontApp か None）
        self._view = cfg    # 窓に渡している設定（hints を app に合わせたもの）
        self.layer = None
        self.battery = None     # バッテリー残量（%）。分からなければ None
        self._make_hud = make_hud
        self._get_screens = get_screens
        self._get_pointer = get_pointer
        self._huds = []     # [(窓, いま置いている作業領域), ...]
        self._screens = None    # 最後に出す画面を決めたときの画面の並び
        self._retarget()

    def apply_config(self, cfg):
        was_shown = self.cfg.show_hints
        self.cfg = cfg
        self._view = self._view_for(cfg)
        self._retarget()
        for hud, _ in self._huds:
            hud.apply_config(self._view)
            if cfg.show_hints != was_shown:
                hud.set_layer(self._shown_layer())

    def set_app(self, app):
        """前面のアプリを覚える。合わせたヒントが今と違うときだけ、窓に新しい設定を渡す"""
        self.app = app
        view = self._view_for(self.cfg)
        if view.hints == self._view.hints:
            return
        self._view = view
        for hud, _ in self._huds:
            hud.apply_config(view)

    def _view_for(self, cfg):
        """cfg の hints を前面のアプリに合わせた設定"""
        hints = hints_for_app(cfg, self.app)
        return cfg if hints == cfg.hints else replace(cfg, hints=hints)

    def set_layer(self, layer):
        self.layer = layer
        if self.cfg.hint_display in ("pointer", "follow"):
            self._retarget()
        for hud, _ in self._huds:
            hud.set_layer(self._shown_layer())

    def set_battery(self, percent):
        """バッテリー残量を覚え、各窓に渡す。今と同じなら何もしない"""
        if percent == self.battery:
            return
        self.battery = percent
        for hud, _ in self._huds:
            hud.set_battery(percent)

    def _shown_layer(self):
        """窓に渡すレイヤー。show_hints が false のあいだは None（隠す）"""
        return self.layer if self.cfg.show_hints else None

    def poll_pointer(self):
        """OS 側が一定間隔で呼ぶ。follow のときだけ、ポインタのある画面へ窓を移す"""
        if self.cfg.hint_display == "follow":
            self._retarget()

    def screens_changed(self):
        """OS 側が一定間隔で呼ぶ。画面の並びが最後に出す画面を決めたときと同じなら何もしない

        同じならポインタも見直さない（pointer で、レイヤー切替や設定の再読み込みまで画面を変えないため）。
        """
        if list(self._get_screens()) != self._screens:
            self._retarget()

    def _retarget(self):
        """出す画面を決め直し、窓の数と位置を合わせる"""
        all_screens = self._get_screens()
        self._screens = list(all_screens)
        screens = target_screens(self.cfg.hint_display, all_screens, self._get_pointer())
        works = [screen.work for screen in screens]
        while len(self._huds) > len(works):
            hud, _ = self._huds.pop()
            hud.close()
        for i, work in enumerate(works):
            if i < len(self._huds):
                hud, current = self._huds[i]
                if current != work:
                    hud.move_to(work)
                    self._huds[i] = (hud, work)
            else:
                hud = self._make_hud(self._view, work)
                hud.set_battery(self.battery)
                hud.set_layer(self._shown_layer())
                self._huds.append((hud, work))


class ToastGroup:
    """トーストを、表示モード（toast_display）に合わせて画面ごとに出す

    窓は make_toast(duration) で作る。窓は duration 属性 / show(text, work) / close() を持つ。
    """

    def __init__(self, mode, duration, make_toast, get_screens, get_pointer):
        self.mode = mode
        self._duration = duration
        self._make_toast = make_toast
        self._get_screens = get_screens
        self._get_pointer = get_pointer
        self._toasts = []

    @property
    def duration(self):
        return self._duration

    @duration.setter
    def duration(self, value):
        self._duration = value
        for toast in self._toasts:
            toast.duration = value

    def show(self, text):
        screens = target_screens(self.mode, self._get_screens(), self._get_pointer())
        while len(self._toasts) > len(screens):
            self._toasts.pop().close()
        while len(self._toasts) < len(screens):
            self._toasts.append(self._make_toast(self._duration))
        for toast, screen in zip(self._toasts, screens):
            toast.show(text, screen.work)


def toast_text(cfg: Config, layer: int) -> str:
    """レイヤー切替トーストの文字列"""
    name = cfg.names.get(str(layer))
    return f"Layer {layer}" + (f"  {name}" if name else "")


def raw_device_rank(product) -> Optional[int]:
    """製品名から、Raw HID の接続先としての優先度を返す（小さいほど優先）。対象外なら None"""
    name = (product or "").lower()
    for rank, hint in enumerate(RAW_PRODUCT_HINTS):
        if hint in name:
            return rank
    return None


def pick_raw_device(found):
    """(製品名, パス) の並びから接続先を1つ選ぶ。候補がなければ None"""
    best = None
    for product, path in found:
        rank = raw_device_rank(product)
        if rank is not None and (best is None or rank < best[0]):
            best = (rank, product, path)
    return None if best is None else (best[1], best[2])


@dataclass(frozen=True)
class DeviceState:
    """a3 レポートから読み取れるデバイスの状態"""
    layer: int              # 0 始まりのレイヤー番号
    dpi: Optional[int]      # 0 始まりの DPI の段階。レポートが短くて分からなければ None


def parse_state_report(report) -> Optional[DeviceState]:
    """Raw HID レポートからデバイスの状態を取り出す。a3 レポートでなければ None

    a3 <layer+1> 02 <DPI の段階> ... の形。2バイト目が 1 始まりのレイヤー番号、
    4バイト目が 0 始まりの DPI の段階（2026-12-19 の実測）。DPI の段階はレイヤーごとに別の値を持つ。
    """
    if len(report) < 2 or report[0] != MSG_LAYER or report[1] == 0:
        return None
    dpi = report[3] if len(report) >= 4 else None
    return DeviceState(layer=report[1] - 1, dpi=dpi)


def last_state(reports) -> Optional[DeviceState]:
    """続けて届いたレポートの中で、最後の a3 レポートの状態。a3 レポートがなければ None"""
    state = None
    for report in reports:
        parsed = parse_state_report(report)
        if parsed is not None:
            state = parsed
    return state


def dpi_changed(prev: Optional[DeviceState], cur: DeviceState) -> bool:
    """同じレイヤーのまま DPI の段階だけが変わったか

    レイヤーごとに DPI の値が違うので、レイヤーが変わったときは偽。直前の状態や DPI が分からないときも偽。
    """
    if prev is None or prev.layer != cur.layer:
        return False
    return prev.dpi is not None and cur.dpi is not None and prev.dpi != cur.dpi


def dpi_text(dpi: int) -> str:
    """DPI 切替トーストの文字列。段階は 0 始まりなので 1 を足して見せる"""
    return f"DPI {dpi + 1}"


def parse_battery_report(report) -> Optional[int]:
    """a7 30 <残量%> のレポートなら残量（0〜100）を返す。それ以外は None"""
    if len(report) < 3 or report[0] != MSG_BATTERY or report[1] != BATTERY_REPORT:
        return None
    percent = report[2]
    return percent if 0 <= percent <= 100 else None


def last_battery(reports) -> Optional[int]:
    """続けて届いたレポートの中で、最後の残量。残量のレポートがなければ None"""
    percent = None
    for report in reports:
        parsed = parse_battery_report(report)
        if parsed is not None:
            percent = parsed
    return percent


class BatteryMeter:
    """残量の揺れをならす。直近 BATTERY_SAMPLES 回の中央値（偶数個なら真ん中の2つの小さいほう）"""

    def __init__(self):
        self._values = []

    def add(self, percent):
        self._values.append(percent)
        del self._values[:-BATTERY_SAMPLES]

    def reset(self):
        self._values = []

    @property
    def value(self) -> Optional[int]:
        if not self._values:
            return None
        ordered = sorted(self._values)
        return ordered[(len(ordered) - 1) // 2]


def battery_text(percent: int) -> str:
    return f"{percent}%"


def battery_low(percent: int) -> bool:
    return percent <= LOW_BATTERY


def battery_icon(x, y, percent: int):
    """電池のアイコンの (本体の外形, 端子, 中の塗り)。どれも (x, y, 幅, 高さ) で、x, y は本体の左上（y は下向き）

    塗りは本体の内側 2px から、残量の割合だけの幅。0% でなければ最低 1px 塗る。
    """
    body = (x, y, BATTERY_ICON_W, BATTERY_ICON_H)
    nub = (x + BATTERY_ICON_W, y + (BATTERY_ICON_H - BATTERY_NUB_H) / 2, BATTERY_NUB_W, BATTERY_NUB_H)
    inner_w = BATTERY_ICON_W - 4
    percent = min(100, max(0, percent))
    fill_w = 0 if percent == 0 else max(1, inner_w * percent / 100)
    fill = (x + 2, y + 2, fill_w, BATTERY_ICON_H - 4)
    return body, nub, fill


def battery_block_width(text_width) -> float:
    """電池のアイコンと数字に確保する幅。text_width は数字（100%）の幅"""
    return BATTERY_ICON_W + BATTERY_NUB_W + BATTERY_GAP + text_width


def duration_arg(text) -> float:
    """--duration の値を検証する（argparse の type に渡す）"""
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and 0 < value <= MAX_DURATION):
        raise argparse.ArgumentTypeError(f"0 より大きく {MAX_DURATION:g} 以下の秒数を指定してください: {text}")
    return value


def hex_to_rgb(color: str):
    """"#RRGGBB" を 0.0〜1.0 の (r, g, b) にする"""
    return tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
