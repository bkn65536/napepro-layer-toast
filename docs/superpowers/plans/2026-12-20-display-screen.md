# 表示するモニターの選択 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** トーストとヒント窓を、メインの画面・ポインタのある画面・全部の画面のどれに出すか、別々に設定できるようにする。

**Architecture:** 「どの画面に出すか」（`target_screens`）と窓の増減・移動（`HintGroup` / `ToastGroup`）を `napepro_common.py` に置き、偽物の窓でテストする。OS 側の窓は「渡された作業領域に出る1枚の窓」に整え、まとめ役に窓の作り方・画面一覧・ポインタ位置を渡す。

**Tech Stack:** Python 3.9+ 標準ライブラリ、PyObjC（macOS）、tkinter + ctypes（Windows）、unittest / pytest

**設計書:** `docs/superpowers/specs/2026-12-20-display-screen-design.md`

## Global Constraints

- 設定 `toast_display`: `main` / `pointer` / `all`（既定 `main`）。設定 `hint_display`: `main` / `pointer` / `follow` / `all`（既定 `main`）。決められた値以外は警告を出して `main` に戻す（`hint_style` と同じ扱い）。
- `main` はメインの画面（macOS はメニューバーのある画面 = `NSScreen.screens()` の先頭、Windows はプライマリモニター）。画面の一覧は先頭をメインの画面とする。
- `pointer` / `follow` でポインタがどの画面の範囲（`frame`）にも入らない、またはポインタ位置が分からないときは、メインの画面。
- 矩形は `(x, y, 幅, 高さ)`。座標系は各 OS のもの（macOS は左下原点、Windows は左上原点）。共通部分は点が矩形に入っているかだけを見る。
- `follow` で窓を移すとき、行が滑り込む演出はやり直さない。
- ホバーで薄くなる動きは窓ごとに働く。
- デバイスへの書き込みや問い合わせはしない。
- Bash は 1 回の呼び出しで 1 コマンド。`&&` や `;` や `|` でつながない。
- テストはリポジトリのルートで `python3 -m pytest -q tests` を実行する（`python3 -m unittest discover -s tests` でも通ること）。`python3` は `/usr/bin/python3`（3.9、PyObjC あり）。
- `.superpowers/` は git 管理外の作業用ディレクトリ。コミットしない。

---

### Task 1: 画面の選択と設定（`napepro_common.py`）

**Files:**
- Modify: `napepro_common.py`（定数、`Config`、`parse_config()`、`hover_factor()`、新しい `ScreenInfo` と `target_screens()`）
- Test: `tests/test_common.py`

**Interfaces:**
- Produces:
  - `TOAST_DISPLAYS = ("main", "pointer", "all")`、`HINT_DISPLAYS = ("main", "pointer", "follow", "all")`、`DEFAULT_DISPLAY = "main"`
  - `Config.toast_display: str`、`Config.hint_display: str`
  - `ScreenInfo(frame: tuple, work: tuple)`（frozen dataclass）
  - `target_screens(mode: str, screens: list, pointer) -> list`（`ScreenInfo` のリストを返す）

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_common.py` の `class HoverFactor` の前に追加する。

```python
SCREEN_A = nc.ScreenInfo(frame=(0, 0, 100, 100), work=(0, 0, 100, 90))
SCREEN_B = nc.ScreenInfo(frame=(100, 0, 100, 100), work=(100, 0, 100, 90))


class DisplayConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = nc.parse_config({})
        self.assertEqual(cfg.toast_display, "main")
        self.assertEqual(cfg.hint_display, "main")

    def test_valid_values(self):
        for mode in ("main", "pointer", "all"):
            with self.subTest(toast_display=mode):
                cfg = nc.parse_config({"toast_display": mode})
                self.assertEqual(cfg.toast_display, mode)
                self.assertEqual(cfg.warnings, ())
        for mode in ("main", "pointer", "follow", "all"):
            with self.subTest(hint_display=mode):
                cfg = nc.parse_config({"hint_display": mode})
                self.assertEqual(cfg.hint_display, mode)
                self.assertEqual(cfg.warnings, ())

    def test_invalid_values_fall_back(self):
        # follow はヒント窓だけの値
        cfg = nc.parse_config({"toast_display": "follow", "hint_display": "left"})
        self.assertEqual(cfg.toast_display, "main")
        self.assertEqual(cfg.hint_display, "main")
        self.assertEqual(len(cfg.warnings), 2)


class TargetScreens(unittest.TestCase):
    def test_main_is_first_screen(self):
        self.assertEqual(nc.target_screens("main", [SCREEN_A, SCREEN_B], (150, 50)), [SCREEN_A])

    def test_pointer_and_follow_pick_screen_under_pointer(self):
        for mode in ("pointer", "follow"):
            with self.subTest(mode=mode):
                self.assertEqual(nc.target_screens(mode, [SCREEN_A, SCREEN_B], (150, 50)), [SCREEN_B])
                self.assertEqual(nc.target_screens(mode, [SCREEN_A, SCREEN_B], (0, 0)), [SCREEN_A])

    def test_pointer_outside_every_screen_gives_main(self):
        self.assertEqual(nc.target_screens("pointer", [SCREEN_A, SCREEN_B], (500, 500)), [SCREEN_A])
        self.assertEqual(nc.target_screens("follow", [SCREEN_A, SCREEN_B], None), [SCREEN_A])

    def test_all(self):
        self.assertEqual(nc.target_screens("all", [SCREEN_A, SCREEN_B], None), [SCREEN_A, SCREEN_B])

    def test_no_screens(self):
        for mode in ("main", "pointer", "follow", "all"):
            with self.subTest(mode=mode):
                self.assertEqual(nc.target_screens(mode, [], (0, 0)), [])
```

- [ ] **Step 2: 失敗を確かめる**

Run: `python3 -m pytest -q tests/test_common.py`
Expected: `ScreenInfo` がないため収集エラー（`AttributeError: module 'napepro_common' has no attribute 'ScreenInfo'`）

- [ ] **Step 3: 実装する**

`napepro_common.py` の `POSITIONS = ...` の次の行に追加する。

```python
TOAST_DISPLAYS = ("main", "pointer", "all")             # トーストを出す画面
HINT_DISPLAYS = ("main", "pointer", "follow", "all")    # ヒント窓を出す画面
DEFAULT_DISPLAY = "main"
```

`Config` の `hint_position: str = DEFAULT_POSITION` の次の行に追加する。

```python
    hint_display: str = DEFAULT_DISPLAY
    toast_display: str = DEFAULT_DISPLAY
```

`parse_config()` の `position` の検証の直後に追加する。

```python
    toast_display = raw.get("toast_display", DEFAULT_DISPLAY)
    if toast_display not in TOAST_DISPLAYS:
        warn(f"toast_display {toast_display!r} は使えません（{' / '.join(TOAST_DISPLAYS)}）")
        toast_display = DEFAULT_DISPLAY

    hint_display = raw.get("hint_display", DEFAULT_DISPLAY)
    if hint_display not in HINT_DISPLAYS:
        warn(f"hint_display {hint_display!r} は使えません（{' / '.join(HINT_DISPLAYS)}）")
        hint_display = DEFAULT_DISPLAY
```

`return Config(` の引数の `hint_position=position,` の次の行に追加する。

```python
        hint_display=hint_display,
        toast_display=toast_display,
```

`hover_factor()` を次に置き換え、その直前に `_contains()` を置く。

```python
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
```

`hover_factor()` の直後に追加する。

```python
@dataclass(frozen=True)
class ScreenInfo:
    """画面1つぶんの範囲。矩形は (x, y, 幅, 高さ) で、座標系は各 OS のもの"""
    frame: tuple    # 画面全体
    work: tuple     # 作業領域（メニューバー・Dock・タスクバーを除く）


def target_screens(mode, screens, pointer) -> list:
    """表示モードに合わせて、窓を出す画面（ScreenInfo）の並びを返す

    screens は先頭をメインの画面とする。pointer はポインタ位置 (x, y)。分からなければ None。
      main            → メインの画面
      pointer, follow → ポインタのある画面。どの画面にも入っていなければメインの画面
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
    return [screens[0]]
```

- [ ] **Step 4: 通ることを確かめる**

Run: `python3 -m pytest -q tests`
Expected: すべて PASS（既存 63 件 + 追加 8 件 = 71 件）

- [ ] **Step 5: コミット**

```bash
git add napepro_common.py tests/test_common.py
```

```bash
git commit -m "表示する画面を選ぶ設定と判定を追加する" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: 窓のまとめ役 `HintGroup` / `ToastGroup`（`napepro_common.py`）

**Files:**
- Modify: `napepro_common.py`（`target_screens()` の直後にクラス2つ）
- Test: `tests/test_common.py`

**Interfaces:**
- Consumes: Task 1 の `ScreenInfo`、`target_screens`、`Config.hint_display`
- Produces:
  - `HintGroup(cfg, make_hud, get_screens, get_pointer)`。メソッド `apply_config(cfg)`、`set_layer(layer)`、`poll_pointer()`、`screens_changed()`
    - `make_hud(cfg, work)` は窓を返す。窓は `apply_config(cfg)`、`set_layer(layer)`、`move_to(work)`、`close()` を持つ
  - `ToastGroup(mode, duration, make_toast, get_screens, get_pointer)`。属性 `mode`、プロパティ `duration`、メソッド `show(text)`
    - `make_toast(duration)` は窓を返す。窓は `duration` 属性、`show(text, work)`、`close()` を持つ
  - `get_screens()` は `ScreenInfo` のリスト（先頭がメインの画面）、`get_pointer()` は `(x, y)` か None を返す

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_common.py` の `class TargetScreens` の後に追加する。

```python
class FakeHud:
    """HintGroup のテスト用の窓"""

    def __init__(self, cfg, work):
        self.cfg = cfg
        self.work = work
        self.layer = None
        self.moves = []
        self.closed = False

    def apply_config(self, cfg):
        self.cfg = cfg

    def set_layer(self, layer):
        self.layer = layer

    def move_to(self, work):
        self.moves.append(work)
        self.work = work

    def close(self):
        self.closed = True


class HintGroupTest(unittest.TestCase):
    def make(self, mode, screens=(SCREEN_A, SCREEN_B), pointer=(50, 50)):
        self.screens = list(screens)
        self.pointer = pointer
        self.made = []

        def make_hud(cfg, work):
            hud = FakeHud(cfg, work)
            self.made.append(hud)
            return hud

        cfg = nc.parse_config({"hint_display": mode})
        return nc.HintGroup(cfg, make_hud, lambda: self.screens, lambda: self.pointer)

    def open_huds(self):
        return [hud for hud in self.made if not hud.closed]

    def test_window_count_per_mode(self):
        for mode, count in (("main", 1), ("pointer", 1), ("follow", 1), ("all", 2)):
            with self.subTest(mode=mode):
                self.make(mode)
                self.assertEqual(len(self.open_huds()), count)

    def test_main_uses_first_screen(self):
        self.make("main", pointer=(150, 50))
        self.assertEqual([hud.work for hud in self.open_huds()], [SCREEN_A.work])

    def test_pointer_moves_on_layer_change_only(self):
        group = self.make("pointer")
        hud = self.open_huds()[0]
        self.pointer = (150, 50)
        group.poll_pointer()
        self.assertEqual(hud.work, SCREEN_A.work)
        group.set_layer(1)
        self.assertEqual(hud.work, SCREEN_B.work)
        self.assertEqual(hud.layer, 1)

    def test_follow_moves_on_poll(self):
        group = self.make("follow")
        hud = self.open_huds()[0]
        group.poll_pointer()
        self.assertEqual(hud.moves, [])     # 同じ画面なら動かさない
        self.pointer = (150, 50)
        group.poll_pointer()
        self.assertEqual(hud.moves, [SCREEN_B.work])
        self.assertEqual(len(self.made), 1)

    def test_all_follows_screen_changes(self):
        group = self.make("all", screens=(SCREEN_A,))
        group.set_layer(2)
        self.screens = [SCREEN_A, SCREEN_B]
        group.screens_changed()
        huds = self.open_huds()
        self.assertEqual([hud.work for hud in huds], [SCREEN_A.work, SCREEN_B.work])
        self.assertEqual(huds[1].layer, 2)  # 新しい窓にも今のレイヤーが渡る
        self.screens = [SCREEN_A]
        group.screens_changed()
        self.assertEqual([hud.work for hud in self.open_huds()], [SCREEN_A.work])
        self.assertTrue(huds[1].closed)

    def test_mode_change_on_reload(self):
        group = self.make("main")
        group.set_layer(1)
        group.apply_config(nc.parse_config({"hint_display": "all"}))
        huds = self.open_huds()
        self.assertEqual(len(huds), 2)
        self.assertTrue(all(hud.layer == 1 for hud in huds))
        self.assertTrue(all(hud.cfg.hint_display == "all" for hud in huds))
        group.apply_config(nc.parse_config({"hint_display": "main"}))
        self.assertEqual(len(self.open_huds()), 1)


class FakeToast:
    """ToastGroup のテスト用の窓"""

    def __init__(self, duration):
        self.duration = duration
        self.shown = []
        self.closed = False

    def show(self, text, work):
        self.shown.append((text, work))

    def close(self):
        self.closed = True


class ToastGroupTest(unittest.TestCase):
    def make(self, mode, screens=(SCREEN_A, SCREEN_B), pointer=(150, 50)):
        self.screens = list(screens)
        self.pointer = pointer
        self.made = []

        def make_toast(duration):
            toast = FakeToast(duration)
            self.made.append(toast)
            return toast

        return nc.ToastGroup(mode, 1.0, make_toast, lambda: self.screens, lambda: self.pointer)

    def test_main(self):
        group = self.make("main")
        group.show("Layer 1")
        self.assertEqual([toast.shown for toast in self.made], [[("Layer 1", SCREEN_A.work)]])

    def test_pointer_reuses_one_window(self):
        group = self.make("pointer")
        group.show("Layer 1")
        self.pointer = (50, 50)
        group.show("Layer 2")
        self.assertEqual(len(self.made), 1)
        self.assertEqual(self.made[0].shown, [("Layer 1", SCREEN_B.work), ("Layer 2", SCREEN_A.work)])

    def test_all_and_screen_removed(self):
        group = self.make("all")
        group.show("Layer 1")
        self.assertEqual([toast.shown[-1] for toast in self.made],
                         [("Layer 1", SCREEN_A.work), ("Layer 1", SCREEN_B.work)])
        self.screens = [SCREEN_A]
        group.show("Layer 2")
        self.assertTrue(self.made[1].closed)
        self.assertEqual(self.made[0].shown[-1], ("Layer 2", SCREEN_A.work))

    def test_duration_and_mode_updates(self):
        group = self.make("all")
        group.show("x")
        group.duration = 2.5
        self.assertTrue(all(toast.duration == 2.5 for toast in self.made))
        group.mode = "main"
        group.show("y")
        self.assertEqual(len([toast for toast in self.made if not toast.closed]), 1)
```

- [ ] **Step 2: 失敗を確かめる**

Run: `python3 -m pytest -q tests/test_common.py`
Expected: `HintGroupTest` と `ToastGroupTest` が `AttributeError: module 'napepro_common' has no attribute 'HintGroup'`（または `ToastGroup`）で FAIL

- [ ] **Step 3: 実装する**

`napepro_common.py` の `target_screens()` の直後に追加する。

```python
class HintGroup:
    """ヒント窓を、表示モード（hint_display）に合わせて画面ごとに持つ

    窓は make_hud(cfg, work) で作る。窓は apply_config(cfg) / set_layer(layer) / move_to(work) / close() を持つ。
    get_screens() は ScreenInfo の並び（先頭がメインの画面）、get_pointer() はポインタ位置 (x, y) か None を返す。
    """

    def __init__(self, cfg, make_hud, get_screens, get_pointer):
        self.cfg = cfg
        self.layer = None
        self._make_hud = make_hud
        self._get_screens = get_screens
        self._get_pointer = get_pointer
        self._huds = []     # [(窓, いま置いている作業領域), ...]
        self._retarget()

    def apply_config(self, cfg):
        self.cfg = cfg
        self._retarget()
        for hud, _ in self._huds:
            hud.apply_config(cfg)

    def set_layer(self, layer):
        self.layer = layer
        if self.cfg.hint_display in ("pointer", "follow"):
            self._retarget()
        for hud, _ in self._huds:
            hud.set_layer(layer)

    def poll_pointer(self):
        """OS 側が一定間隔で呼ぶ。follow のときだけ、ポインタのある画面へ窓を移す"""
        if self.cfg.hint_display == "follow":
            self._retarget()

    def screens_changed(self):
        """画面構成が変わったときに OS 側が呼ぶ。何も変わっていなければ何もしない"""
        self._retarget()

    def _retarget(self):
        """出す画面を決め直し、窓の数と位置を合わせる"""
        screens = target_screens(self.cfg.hint_display, self._get_screens(), self._get_pointer())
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
                hud = self._make_hud(self.cfg, work)
                hud.set_layer(self.layer)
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
```

- [ ] **Step 4: 通ることを確かめる**

Run: `python3 -m pytest -q tests`
Expected: すべて PASS（71 件 + 追加 10 件 = 81 件）

- [ ] **Step 5: コミット**

```bash
git add napepro_common.py tests/test_common.py
```

```bash
git commit -m "画面ごとの窓をまとめる HintGroup と ToastGroup を追加する" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: macOS 版をまとめ役につなぐ

**Files:**
- Modify: `napepro_hud_mac.py`（docstring、import、`screen_infos()`、`HintHUD`）
- Modify: `napepro_toast.py`（import、`Toast`、新しい `AppActions`、`Controller`、`poll_pointer()`、`main()`）

**Interfaces:**
- Consumes: Task 1・2 の `ScreenInfo`、`HintGroup`、`ToastGroup`、`HOVER_POLL`（既存）
- Produces:
  - `napepro_hud_mac.screen_infos() -> list[ScreenInfo]`
  - `HintHUD(cfg, work)`、`HintHUD.move_to(work)`、`HintHUD.close()`
  - `Toast.show(text, work)`、`Toast.close()`（どちらも `@objc.python_method`）

- [ ] **Step 1: `napepro_hud_mac.py` を直す**

docstring の使い方の1行目 `    hud = HintHUD(cfg)      # メインスレッドで作る` を次に置き換える。

```python
    hud = HintHUD(cfg, work)    # メインスレッドで作る。work は窓を置く作業領域 (x, y, 幅, 高さ)
    hud.move_to(work)       # 別の作業領域へ移す（滑り込みはやり直さない）
    hud.close()             # 窓を閉じる
```

import の `from napepro_common import HOVER_POLL, hex_to_rgb, hint_view, hover_factor` を次に置き換える。

```python
from napepro_common import HOVER_POLL, ScreenInfo, hex_to_rgb, hint_view, hover_factor
```

`pointer_location()` の直後に追加する。

```python
def screen_infos():
    """つながっている画面の一覧（ScreenInfo の並び）。先頭はメニューバーのある画面"""
    def rect(r):
        return (r.origin.x, r.origin.y, r.size.width, r.size.height)
    return [ScreenInfo(frame=rect(s.frame()), work=rect(s.visibleFrame())) for s in NSScreen.screens()]
```

`class HintHUD:` の `def __init__(self, cfg):` を `def __init__(self, cfg, work):` にし、`self.cfg = cfg` の次の行に追加する。

```python
        self.work = work            # 窓を置く作業領域 (x, y, 幅, 高さ)。左下原点の画面座標
```

`# ---- 公開` の `set_layer()` の直後に追加する。

```python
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
```

`_refresh()` の次のブロック

```python
        screen = NSScreen.mainScreen()
        if screen is not None:
            area = screen.visibleFrame()
            out = self.style.outset
            x = area.origin.x + area.size.width - self.style.margin_x - w + out
            if self.cfg.hint_position == "top-right":
                y = area.origin.y + area.size.height - self.style.margin_y - h + out
            else:
                y = area.origin.y + self.style.margin_y - out
            self.panel.setFrame_display_(NSMakeRect(x, y, w, h), False)
```

を次に置き換える。

```python
        self._place(w, h)
```

`_hide()` の直前に追加する。

```python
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
```

確かめる: `grep -n "mainScreen" napepro_hud_mac.py` が何も出さないこと。

- [ ] **Step 2: `napepro_toast.py` の import を直す**

AppKit の import の `NSApplication, NSPanel, NSTextField, NSColor, NSFont, NSScreen, NSMenu, NSMenuItem,` を次に置き換える（`NSScreen` は使わなくなる）。

```python
    NSApplication, NSApplicationDidChangeScreenParametersNotification, NSPanel, NSTextField, NSColor,
    NSFont, NSMenu, NSMenuItem,
```

`from Foundation import NSObject, NSTimer, NSMakeRect` を次に置き換える。

```python
from Foundation import NSMakeRect, NSNotificationCenter, NSObject, NSTimer
```

`from napepro_common import (` の中身を次に置き換える。

```python
    GESTURE_LAYER, HOVER_POLL, KEYCHRON_VID, RAW_USAGE_PAGE, SCROLL_LAYER,
    ConfigError, ConfigWatcher, DeviceState, HintGroup, ToastGroup, dpi_changed, dpi_text, duration_arg,
    last_state, load_config, parse_config, pick_raw_device, toast_text,
```

`from napepro_hud_mac import HintHUD` を次に置き換える。

```python
from napepro_hud_mac import HintHUD, pointer_location, screen_infos
```

- [ ] **Step 3: `Toast` を作業領域に出す形にする**

`def showText_(self, text):` を次の2行に置き換える（PyObjC の `NSObject` のサブクラスで、セレクタにしない Python のメソッドには `@objc.python_method` を付ける）。

```python
    @objc.python_method
    def show(self, text, work):
```

同じメソッドの中の

```python
        screen = NSScreen.mainScreen().visibleFrame()
        x = screen.origin.x + (screen.size.width - w) / 2
        y = screen.origin.y + 90
```

を次に置き換える。

```python
        x0, y0, area_w, _ = work
        x = x0 + (area_w - w) / 2
        y = y0 + 90
```

`hide_()` の直後にある `quit_()` を削除し、かわりに次を置く。

```python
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


class AppActions(NSObject):
    """メニュー項目と、画面構成の変更通知の受け手"""

    def quit_(self, _sender):
        NSApplication.sharedApplication().terminate_(None)

    def screensChanged_(self, _notification):
        try:
            self.on_screens_changed()
        except Exception:
            traceback.print_exc()
```

- [ ] **Step 4: Controller をまとめ役につなぐ**

`Controller` の中の `self.toast.showText_(` を2か所とも `self.toast.show(` に置き換える（`on_layer` と `on_dpi`）。

`_reload_config()` の `self.toast.duration = ...` の行の直前に追加する。

```python
            self.toast.mode = cfg.toast_display
```

`hid_loop` の直前（`# ---------------------------------------------------------------- HID reader thread` の前）に追加する。

```python
def poll_pointer(huds):
    """follow のとき、ポインタのある画面へヒント窓を移す。例外が起きても止めない"""
    try:
        huds.poll_pointer()
    except Exception:
        traceback.print_exc()
    finally:
        AppHelper.callLater(HOVER_POLL, poll_pointer, huds)
```

- [ ] **Step 5: `main()` を直す**

次の部分

```python
    toast = Toast.alloc().initWithDuration_(duration)
    hud = HintHUD(cfg)
    ctl = Controller(cfg, watcher, toast, hud, args.duration)

    # メニューバーに小さな項目（終了用）
    status = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
    status.button().setTitle_("NP")
    menu = NSMenu.alloc().init()
    menu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Quit Nape Pro Toast", "quit:", "q"))
    menu.itemAtIndex_(0).setTarget_(toast)
    status.setMenu_(menu)
    toast.status = status  # GC 防止
```

を次に置き換える。

```python
    toasts = ToastGroup(cfg.toast_display, duration, lambda d: Toast.alloc().initWithDuration_(d),
                        screen_infos, pointer_location)
    huds = HintGroup(cfg, HintHUD, screen_infos, pointer_location)
    ctl = Controller(cfg, watcher, toasts, huds, args.duration)

    actions = AppActions.alloc().init()
    actions.on_screens_changed = huds.screens_changed
    NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
        actions, "screensChanged:", NSApplicationDidChangeScreenParametersNotification, None)

    # メニューバーに小さな項目（終了用）
    status = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
    status.button().setTitle_("NP")
    menu = NSMenu.alloc().init()
    menu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Quit Nape Pro Toast", "quit:", "q"))
    menu.itemAtIndex_(0).setTarget_(actions)
    status.setMenu_(menu)
    actions.status = status  # GC 防止
```

`AppHelper.callLater(1.0, ctl.poll_config)` の次の行に追加する。

```python
    AppHelper.callLater(HOVER_POLL, poll_pointer, huds)
```

- [ ] **Step 6: テストと起動確認**

Run: `python3 -m pytest -q tests`
Expected: すべて PASS（81 件。`tests/test_hid_loop.py` が `napepro_toast` を import するので、import の誤りもここで分かる）

起動確認（窓が実際に作られ、例外が出ないこと）: 次の内容のスクリプトを `/Users/yas/develop/napepro-layer-toast/.superpowers/sdd/mac-smoke.py` に Write で書き、`python3 /Users/yas/develop/napepro-layer-toast/.superpowers/sdd/mac-smoke.py` で実行する。

```python
"""macOS 版: 各モードで窓を作り、置かれた位置と数を出す（目視なしの確認）"""
import sys
sys.path.insert(0, "/Users/yas/develop/napepro-layer-toast")
from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
from PyObjCTools import AppHelper
import napepro_common as nc
import napepro_hud_mac as hm
import napepro_toast as nt

app = NSApplication.sharedApplication()
app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
print("screens:", [s.work for s in hm.screen_infos()])
for mode in ("main", "pointer", "follow", "all"):
    cfg = nc.parse_config({"hint_display": mode, "hints": {"1": [["M1", "x"]]}})
    made = []
    def make_hud(c, work, made=made):
        hud = hm.HintHUD(c, work)
        made.append(hud)
        return hud
    group = nc.HintGroup(cfg, make_hud, hm.screen_infos, hm.pointer_location)
    group.set_layer(1)
    print(mode, [tuple(round(v) for v in (h.panel.frame().origin.x, h.panel.frame().origin.y)) for h in made])
    for h in made:
        h.close()
toasts = nc.ToastGroup("all", 1.0, lambda d: nt.Toast.alloc().initWithDuration_(d), hm.screen_infos, hm.pointer_location)
toasts.show("Layer 1")
print("toasts:", len(toasts._toasts))
AppHelper.callLater(0.3, AppHelper.stopEventLoop)
AppHelper.runEventLoop()
```

Expected: 例外なし。`all` の行と `toasts:` に画面の数だけの窓が出る。`main` の窓は `screens` の先頭の作業領域の中にある。

- [ ] **Step 7: コミット**

```bash
git add napepro_hud_mac.py napepro_toast.py
```

```bash
git commit -m "macOS 版でトーストとヒント窓を出す画面を選べるようにする" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Windows 版をまとめ役につなぐ

**Files:**
- Modify: `napepro_hud_win.py`（docstring、import、定数、`screen_infos()`、`HintHUD`）
- Modify: `napepro_toast_win.py`（import、`Toast`、`Controller.poll_config`、`main()`）

**Interfaces:**
- Consumes: Task 1・2 の `ScreenInfo`、`HintGroup`、`ToastGroup`、`HOVER_POLL`
- Produces:
  - `napepro_hud_win.screen_infos(root) -> list[ScreenInfo]`
  - `HintHUD(root, cfg, work)`、`HintHUD.move_to(work)`、`HintHUD.close()`
  - `Toast(root, duration).show(text, work)`、`Toast.close()`

- [ ] **Step 1: `napepro_hud_win.py` を直す**

docstring の使い方の1行目 `    hud = HintHUD(root, cfg)` を次に置き換える。

```python
    hud = HintHUD(root, cfg, work)  # work は窓を置く作業領域 (x, y, 幅, 高さ)。左上原点の画面座標
    hud.move_to(work)       # 別の作業領域へ移す
    hud.close()             # 窓を閉じる
```

import の `from napepro_common import HOVER_POLL, hex_to_rgb, hint_view, hover_factor` を次に置き換える。

```python
from napepro_common import HOVER_POLL, ScreenInfo, hex_to_rgb, hint_view, hover_factor
```

`SPI_GETWORKAREA = 0x0030` の次の行に追加する。

```python
MONITORINFOF_PRIMARY = 0x00000001
```

`work_area()` の直後に追加する。

```python
def _rect(r):
    """RECT (left, top, right, bottom) を (x, y, 幅, 高さ) にする"""
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def screen_infos(root):
    """モニターの一覧（ScreenInfo の並び）。プライマリモニターを先頭にする

    取れなければ、従来どおり作業領域と画面サイズから1画面ぶんを作る。
    """
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE,
                                       ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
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
        pass
    left, top, right, bottom = work_area(root)
    return [ScreenInfo(frame=(0, 0, root.winfo_screenwidth(), root.winfo_screenheight()),
                       work=(left, top, right - left, bottom - top))]
```

`class HintHUD:` の `def __init__(self, root, cfg):` を `def __init__(self, root, cfg, work):` にし、`self.cfg = cfg` の次の行に追加する。

```python
        self.work = work            # 窓を置く作業領域 (x, y, 幅, 高さ)。左上原点の画面座標
        self._margins = (0, 0)      # 作業領域の端からの余白 (横, 縦)。描画のたびに決まる
```

`# ---- 公開` の `set_layer()` の直後に追加する。

```python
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
```

`_refresh()` の次の部分

```python
        left, top, right, bottom = work_area(self.root)
        x = right - margin_x - w
        y = top + margin_y if self.cfg.hint_position == "top-right" else bottom - margin_y - h
        self.canvas.config(width=w, height=h)
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self._frame = (x, y, w, h)
```

を次に置き換える。

```python
        self._margins = (margin_x, margin_y)
        self.canvas.config(width=w, height=h)
        self._place(w, h)
```

`_watch_pointer()` の直前に追加する。

```python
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
```

- [ ] **Step 2: `napepro_toast_win.py` を直す**

`from napepro_common import (` の中身を次に置き換える。

```python
    GESTURE_LAYER, HOVER_POLL, KEYCHRON_VID, RAW_USAGE_PAGE, SCROLL_LAYER,
    ConfigError, ConfigWatcher, DeviceState, HintGroup, ToastGroup, dpi_changed, dpi_text, duration_arg,
    last_state, load_config, parse_config, pick_raw_device, toast_text,
```

`from napepro_hud_win import HintHUD` を次に置き換える。

```python
from napepro_hud_win import HintHUD, screen_infos
```

`Toast.show` の `def show(self, text):` を `def show(self, text, work):` にし、その中の

```python
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = (sw - w) // 2, sh - h - 110
```

を次に置き換える。

```python
        x0, y0, area_w, area_h = work
        x = int(x0 + (area_w - w) // 2)
        y = int(y0 + area_h - h - 62)  # 従来（画面下端から 110px、タスクバー 48px を想定）とほぼ同じ高さ
```

`Toast._fade()` の直後に追加する。

```python
    def close(self):
        """窓を閉じる。フェードの予約も取り消す"""
        if self.after_id:
            self.root.after_cancel(self.after_id)
            self.after_id = None
        self.win.destroy()
```

`Controller.poll_config()` の `self.toast.duration = ...` の行の直前に追加する。

```python
            self.toast.mode = cfg.toast_display
```

`main()` の

```python
    toast = Toast(root, duration)
    hud = HintHUD(root, cfg)
    ctl = Controller(cfg, watcher, toast, hud, args.duration)
```

を次に置き換える。

```python
    def get_screens():
        return screen_infos(root)

    toasts = ToastGroup(cfg.toast_display, duration, lambda d: Toast(root, d), get_screens, root.winfo_pointerxy)
    huds = HintGroup(cfg, lambda c, work: HintHUD(root, c, work), get_screens, root.winfo_pointerxy)
    ctl = Controller(cfg, watcher, toasts, huds, args.duration)
```

`main()` の中の `poll_config()` を次に置き換える（モニターの抜き差しは1秒ごとに確かめる。`screens_changed()` は変化がなければ何もしない）。

```python
    def poll_config():
        try:
            ctl.poll_config()
            huds.screens_changed()
        finally:
            root.after(1000, poll_config)

    def poll_pointer():
        try:
            huds.poll_pointer()
        finally:
            root.after(int(HOVER_POLL * 1000), poll_pointer)
```

`root.after(1000, poll_config)` の次の行に追加する。

```python
    root.after(int(HOVER_POLL * 1000), poll_pointer)
```

- [ ] **Step 3: テスト**

Run: `python3 -m pytest -q tests`
Expected: すべて PASS（81 件）

- [ ] **Step 4: Mac の Tk で配線を確かめる**

`/usr/bin/python3` の Tk 8.5 は固まるので、uv の Python 3.13（Tk 9）を使う。次の内容を `/Users/yas/develop/napepro-layer-toast/.superpowers/sdd/win-smoke.py` に Write で書き、`/Users/yas/.local/share/uv/python/cpython-3.13-macos-aarch64-none/bin/python3.13 /Users/yas/develop/napepro-layer-toast/.superpowers/sdd/win-smoke.py` で実行する。

```python
"""Windows 版: 偽の2画面（左側は負の座標）で HintGroup / ToastGroup を動かし、窓の位置を出す"""
import signal
import sys
import tkinter as tk
sys.path.insert(0, "/Users/yas/develop/napepro-layer-toast")
import napepro_common as nc
import napepro_hud_win as hw
import napepro_toast_win as tw

signal.alarm(20)
LEFT = nc.ScreenInfo(frame=(-1920, 0, 1920, 1080), work=(-1920, 0, 1920, 1040))
MAIN = nc.ScreenInfo(frame=(0, 0, 1920, 1080), work=(0, 0, 1920, 1040))
screens = [MAIN, LEFT]
root = tk.Tk()
root.withdraw()
print("fallback screens:", hw.screen_infos(root))
cfg = nc.parse_config({"hint_display": "all", "hints": {"1": [["M1", "x"]]}})
made = []
def make_hud(c, work):
    hud = hw.HintHUD(root, c, work)
    made.append(hud)
    return hud
group = nc.HintGroup(cfg, make_hud, lambda: screens, lambda: (-100, 500))
group.set_layer(1)
root.update()
print("all:", [h._frame for h in made], [h.win.geometry() for h in made])
group.apply_config(nc.parse_config({"hint_display": "follow", "hints": {"1": [["M1", "x"]]}}))
root.update()
print("follow:", [h._frame for h in made if h._frame])
toasts = nc.ToastGroup("pointer", 1.0, lambda d: tw.Toast(root, d), lambda: screens, lambda: (-100, 500))
toasts.show("Layer 1")
root.update()
print("toast:", toasts._toasts[0].win.geometry())
root.destroy()
```

Expected: 例外なし。`fallback screens:` は1画面ぶん（Mac には `ctypes.windll` がないため）。`all:` は2枚で、2枚目の x が負。`follow:` は1枚で x が負（ポインタが左の画面にあるため）。`toast:` の geometry の x が負。

- [ ] **Step 5: コミット**

```bash
git add napepro_hud_win.py napepro_toast_win.py
```

```bash
git commit -m "Windows 版でトーストとヒント窓を出す画面を選べるようにする" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: README と同梱の `layers.json`

**Files:**
- Modify: `README.md`（「設定」の例と項目一覧）
- Modify: `layers.json`

- [ ] **Step 1: README の設定例に追加する**

設定例の `"show_dpi": true,` の次の行に追加する。

```json
  "toast_display": "main",
```

設定例の `"hint_position": "bottom-right",` の次の行に追加する。

```json
  "hint_display": "main",
```

- [ ] **Step 2: README の項目一覧に追加する**

「トースト:」の項目一覧の `show_dpi` の行の次に追加する。

```markdown
- `toast_display`: トーストを出す画面。`main`（既定。macOS はメニューバーのある画面、Windows はプライマリモニター） / `pointer`（出すときにポインタがある画面） / `all`（全部の画面）
```

「操作ヒント:」の項目一覧の `hint_position` の行の次に追加する。

```markdown
- `hint_display`: ヒントを出す画面。`main`（既定） / `pointer`（レイヤーを切り替えたときにポインタがある画面） / `follow`（ポインタのある画面。ポインタが別の画面へ移ると、ヒントも移る） / `all`（全部の画面に1枚ずつ）。Windows 版は高 DPI に対応していないため、拡大率がモニターごとに違う環境では位置がずれることがあります
```

- [ ] **Step 3: 同梱の `layers.json` に追加する**

`"show_dpi": true,` の次の行に `  "toast_display": "main",` を、`"hint_position": "bottom-right"` の行の末尾にカンマを付けてその次の行に `  "hint_display": "main"` を追加する（`hint_display` が最後のキーになる）。

確かめる: `python3 -c "import sys; sys.path.insert(0, '/Users/yas/develop/napepro-layer-toast'); import napepro_common as nc; print(nc.load_config('/Users/yas/develop/napepro-layer-toast/layers.json').warnings)"` が `()` を出すこと。

- [ ] **Step 4: コミット**

```bash
git add README.md layers.json
```

```bash
git commit -m "README と同梱の設定に表示する画面の設定を書き足す" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: 実機で確かめる（macOS、2画面）

- [ ] **Step 1:** `layers.json` の `toast_display` / `hint_display` を書き換えながら `python3 napepro_toast.py` をバックグラウンドで動かす（設定は保存すれば読み直される）。
- [ ] **Step 2:** ユーザーに次を確かめてもらう。
  1. 両方 `main`: メニューバーのある画面にだけ出る
  2. `toast_display: pointer`、`hint_display: pointer`: ポインタのある画面に出る。ヒントはレイヤーを切り替えたときに移る
  3. `hint_display: follow`: ヒントを表示したままポインタを別の画面へ動かすと、ヒントが移る（滑り込みはやり直さない）
  4. 両方 `all`: 両方の画面に出る。ポインタを重ねた画面のヒントだけが薄くなる
- [ ] **Step 3:** バックグラウンドのプロセスを止め、`layers.json` を同梱の内容（両方 `main`）に戻す。Windows 版は実機では確かめられないので、PR に明記する。
