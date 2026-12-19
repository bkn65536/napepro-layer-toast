# メニューからの設定変更 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** メニューバー（macOS）とタスクトレイ（Windows）のメニューから、よく使う設定を切り替えられるようにし、変更を `layers.json` に保存する。

**Architecture:** 次の3つを `napepro_common.py` に置き、GUI に触れずにテストする。

- メニューの定義（`MENU_ITEMS`）
- `layers.json` の値だけを書き換える処理（`replace_top_level_value` / `save_config_value`）
- 新しい設定 `show_hints`

OS 側は、`MENU_ITEMS` からメニューを作り、選ばれたら Controller の `set_value` を呼ぶだけにする。保存したらその場で設定を読み直し、今ある再読み込みの経路でトーストとヒント窓に反映する。

**Tech Stack:** Python 3.9+、PyObjC（macOS）、tkinter + pystray（Windows）、unittest / pytest

設計書: `docs/superpowers/specs/2026-12-20-menu-settings-design.md`

## Global Constraints

- `layers.json` は、変えたキーの**値の部分だけ**を書き換える。ほかの行（`hints` の1行1要素の並び、空白、改行コード）は一字も変えない。キーがなければ、最後の `}` の前に、ほかのキーと同じ字下げで足す。
- 書き換えたあとに JSON として読み直し、「元の内容に、そのキーの変更だけが入ったもの」と等しいことを確かめる。等しくなければ保存しない。
- 今のファイルが JSON として壊れている、または読めない・書けないときは、ファイルに触れない。
- 書き込みは、同じフォルダーの一時ファイルに書いてから `os.replace` で置き換える。失敗しても一時ファイルを残さない。
- 保存できないときは、コンソールに `! メニューの変更を保存できません: <理由>` と出し、設定は変えない。
- メニューの並び・表示名・値は `napepro_common.MENU_ITEMS` の1か所だけで決める。両 OS ともそこから作る。
- 表示名: `ヒントを表示`、`スタイル`、`表示位置`（`右下` = `bottom-right`、`右上` = `top-right`）、`ヒントを出す画面`、`トーストを出す画面`（画面の値は `メイン` = `main`、`ポインタのある画面` = `pointer`、`ポインタに追従` = `follow`、`全部の画面` = `all`）、`DPI のトースト`、`ジェスチャー・スクロールのトースト`。スタイルの値はそのまま（`tactical` など）。Quit の表示名は変えない（macOS `Quit Nape Pro Toast`、Windows `Quit`）。
- `show_hints`（既定 `true`）が `false` のあいだは、ヒント窓を全部隠す。トーストはそのまま出す。
- macOS の Controller の `set_value` は、保存したあと `_reload_config()` を呼ぶ。`poll_config()` を呼んではいけない。`poll_config()` は自分自身を1秒後に予約し直すので、呼ぶと読み直しの予約が二重になる。
- Windows では、pystray のメニュー処理（トレイのスレッド）でファイルに触れない。キューに `("set", (key, value))` を入れ、Tk のスレッドで保存する。
- デバイスへの書き込みや問い合わせはしない。

---

### Task 1: `show_hints` とメニューの定義

**Files:**
- Modify: `napepro_common.py`
- Test: `tests/test_common.py`

**Interfaces:**
- Produces:
  - `Config.show_hints: bool`（既定 `True`）
  - `MenuToggle(key: str, label: str)`、`MenuChoice(key: str, label: str, options: tuple)`（`options` は `((値, 表示名), ...)`）。どちらも frozen dataclass。
  - `MENU_ITEMS: tuple`。要素は `MenuToggle` / `MenuChoice` / `None`（区切り線）。
  - `HintGroup` は、`cfg.show_hints` が `False` のあいだ、窓に `set_layer(None)` を渡す。`HintGroup.layer` には本当のレイヤーを覚えておく。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_common.py` の `ParseConfigDefaults` クラスの `test_show_dpi_must_be_bool` の後ろに追加:

```python
    def test_show_hints(self):
        self.assertIs(nc.parse_config({}).show_hints, True)
        cfg = nc.parse_config({"show_hints": False})
        self.assertIs(cfg.show_hints, False)
        self.assertEqual(cfg.warnings, ())

    def test_show_hints_must_be_bool(self):
        cfg = nc.parse_config({"show_hints": "no"})
        self.assertIs(cfg.show_hints, True)
        self.assertEqual(len(cfg.warnings), 1)
```

`HintGroupTest` クラスの `test_mode_change_on_reload` の後ろに追加:

```python
    def test_show_hints_false_hides_every_window(self):
        group = self.make("all")
        group.set_layer(1)
        group.apply_config(nc.parse_config({"hint_display": "all", "show_hints": False}))
        huds = self.open_huds()
        self.assertEqual(len(huds), 2)
        self.assertTrue(all(hud.layer is None for hud in huds))
        group.set_layer(2)                  # 隠しているあいだもレイヤーは覚えておく
        self.assertTrue(all(hud.layer is None for hud in huds))
        self.assertEqual(group.layer, 2)
        group.apply_config(nc.parse_config({"hint_display": "all"}))
        self.assertTrue(all(hud.layer == 2 for hud in huds))

    def test_new_window_stays_hidden_while_show_hints_false(self):
        group = self.make("main")
        group.set_layer(1)
        group.apply_config(nc.parse_config({"show_hints": False}))
        group.apply_config(nc.parse_config({"hint_display": "all", "show_hints": False}))
        huds = self.open_huds()
        self.assertEqual(len(huds), 2)
        self.assertTrue(all(hud.layer is None for hud in huds))
```

`ToastGroupTest` クラスの後ろ（`class HoverFactor` の前）に新しいクラスを追加:

```python
class MenuItems(unittest.TestCase):
    ALLOWED = {
        "hint_style": nc.STYLES,
        "hint_position": nc.POSITIONS,
        "hint_display": nc.HINT_DISPLAYS,
        "toast_display": nc.TOAST_DISPLAYS,
    }

    def entries(self):
        return [item for item in nc.MENU_ITEMS if item is not None]

    def test_keys_are_config_attributes(self):
        cfg = nc.parse_config({})
        for item in self.entries():
            self.assertTrue(hasattr(cfg, item.key), item.key)

    def test_toggles_are_bool_settings(self):
        cfg = nc.parse_config({})
        toggles = [item for item in self.entries() if isinstance(item, nc.MenuToggle)]
        self.assertEqual([item.key for item in toggles], ["show_hints", "show_dpi", "show_gesture_scroll"])
        for item in toggles:
            self.assertIsInstance(getattr(cfg, item.key), bool)

    def test_choice_values_match_validation(self):
        choices = [item for item in self.entries() if isinstance(item, nc.MenuChoice)]
        self.assertEqual([item.key for item in choices],
                         ["hint_style", "hint_position", "hint_display", "toast_display"])
        for item in choices:
            self.assertEqual(tuple(value for value, _ in item.options), self.ALLOWED[item.key])

    def test_every_choice_parses_without_warning(self):
        for item in self.entries():
            if isinstance(item, nc.MenuChoice):
                for value, _ in item.options:
                    cfg = nc.parse_config({item.key: value})
                    self.assertEqual(getattr(cfg, item.key), value)
                    self.assertEqual(cfg.warnings, ())

    def test_labels(self):
        labels = [None if item is None else item.label for item in nc.MENU_ITEMS]
        self.assertEqual(labels, ["ヒントを表示", "スタイル", "表示位置", "ヒントを出す画面", None,
                                  "トーストを出す画面", "DPI のトースト", "ジェスチャー・スクロールのトースト"])
        position = next(item for item in nc.MENU_ITEMS if item is not None and item.key == "hint_position")
        self.assertEqual(position.options, (("bottom-right", "右下"), ("top-right", "右上")))
        display = next(item for item in nc.MENU_ITEMS if item is not None and item.key == "hint_display")
        self.assertEqual([label for _, label in display.options],
                         ["メイン", "ポインタのある画面", "ポインタに追従", "全部の画面"])
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `python3 -m pytest -q tests/test_common.py`
Expected: FAIL（`show_hints`、`MENU_ITEMS`、`MenuToggle` がない）

- [ ] **Step 3: 実装する**

`napepro_common.py` の `Config` に、`show_dpi` の次の行として追加:

```python
    show_hints: bool = True
```

`parse_config` の `show_dpi` の検証ブロックの後ろに追加:

```python
    show_hints = raw.get("show_hints", True)
    if not isinstance(show_hints, bool):
        warn("show_hints は true か false で書いてください")
        show_hints = True
```

`parse_config` の最後の `return Config(` の引数で、`show_dpi=show_dpi,` の次の行に追加:

```python
        show_hints=show_hints,
```

`HintView` クラスの後ろ（`def _is_number` の前）に追加:

```python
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
    None,
    MenuChoice("toast_display", "トーストを出す画面", tuple((d, DISPLAY_LABELS[d]) for d in TOAST_DISPLAYS)),
    MenuToggle("show_dpi", "DPI のトースト"),
    MenuToggle("show_gesture_scroll", "ジェスチャー・スクロールのトースト"),
)
```

`HintGroup` を次のように変える（`__init__`、`poll_pointer`、`screens_changed` はそのまま）。

`apply_config` を置き換える:

```python
    def apply_config(self, cfg):
        was_shown = self.cfg.show_hints
        self.cfg = cfg
        self._retarget()
        for hud, _ in self._huds:
            hud.apply_config(cfg)
            if cfg.show_hints != was_shown:
                hud.set_layer(self._shown_layer())
```

`set_layer` を置き換える:

```python
    def set_layer(self, layer):
        self.layer = layer
        if self.cfg.hint_display in ("pointer", "follow"):
            self._retarget()
        for hud, _ in self._huds:
            hud.set_layer(self._shown_layer())

    def _shown_layer(self):
        """窓に渡すレイヤー。show_hints が false のあいだは None（隠す）"""
        return self.layer if self.cfg.show_hints else None
```

`_retarget` の中の、新しい窓を作る箇所 `hud.set_layer(self.layer)` を `hud.set_layer(self._shown_layer())` に変える。

クラスの docstring の最後に1行足す:

```
    cfg.show_hints が false のあいだは、窓に None を渡して隠す（レイヤーは覚えておく）。
```

- [ ] **Step 4: テストが通ることを確かめる**

Run: `python3 -m pytest -q tests`
Expected: 全部 PASS（86 件 + 新しい 9 件 = 95 件）

- [ ] **Step 5: コミットする**

```bash
git add napepro_common.py tests/test_common.py
git commit -F <メッセージファイル>   # 件名「ヒントを隠す設定 show_hints とメニューの定義を追加する」
```

---

### Task 2: `layers.json` の値だけを書き換えて保存する

**Files:**
- Modify: `napepro_common.py`
- Test: `tests/test_common.py`

**Interfaces:**
- Consumes: `ConfigError`、`load_config`（既存）
- Produces:
  - `replace_top_level_value(text: str, key: str, value) -> str`。失敗したら `ConfigError`。
  - `save_config_value(path: str, key: str, value) -> None`。失敗したら `ConfigError` で、ファイルには触れない。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_common.py` の `class Loading` の前に追加:

```python
# 最上位のキーと同じ文字列が、入れ子のオブジェクト・names の値・hints の行にも出てくる設定
SAMPLE_TEXT = """{
  "names": {
    "0": "hint_style"
  },
  "extra": {"hint_style": "plain"},
  "show_dpi": true,
  "hints": {
    "0": [
      ["M1", "Ctrl"],
      ["hint_style", "sumi"]
    ]
  },
  "hint_style": "tactical"
}
"""


class ReplaceTopLevelValue(unittest.TestCase):
    def test_replaces_only_top_level_string_value(self):
        new = nc.replace_top_level_value(SAMPLE_TEXT, "hint_style", "cyber")
        self.assertEqual(new, SAMPLE_TEXT.replace('"hint_style": "tactical"', '"hint_style": "cyber"'))

    def test_replaces_bool_value(self):
        new = nc.replace_top_level_value(SAMPLE_TEXT, "show_dpi", False)
        self.assertEqual(new, SAMPLE_TEXT.replace('"show_dpi": true', '"show_dpi": false'))

    def test_adds_missing_key_with_same_indent(self):
        new = nc.replace_top_level_value(SAMPLE_TEXT, "show_hints", False)
        self.assertEqual(new, SAMPLE_TEXT.replace('"hint_style": "tactical"\n}',
                                                  '"hint_style": "tactical",\n  "show_hints": false\n}'))

    def test_adds_to_empty_object(self):
        self.assertEqual(nc.replace_top_level_value("{}\n", "show_dpi", False), '{\n  "show_dpi": false\n}\n')

    def test_keeps_crlf(self):
        text = '{\r\n  "a": 1\r\n}\r\n'
        self.assertEqual(nc.replace_top_level_value(text, "show_dpi", False),
                         '{\r\n  "a": 1,\r\n  "show_dpi": false\r\n}\r\n')

    def test_broken_json_raises(self):
        with self.assertRaises(nc.ConfigError):
            nc.replace_top_level_value("{ broken", "show_dpi", False)

    def test_top_level_must_be_object(self):
        with self.assertRaises(nc.ConfigError):
            nc.replace_top_level_value("[1, 2]", "show_dpi", False)

    def test_non_scalar_value_cannot_be_replaced(self):
        with self.assertRaises(nc.ConfigError):
            nc.replace_top_level_value(SAMPLE_TEXT, "hints", "x")


class SaveConfigValue(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "layers.json")

    def tearDown(self):
        self.dir.cleanup()

    def write(self, text):
        with open(self.path, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def read(self):
        with open(self.path, encoding="utf-8", newline="") as f:
            return f.read()

    def test_saves_value(self):
        self.write(SAMPLE_TEXT)
        nc.save_config_value(self.path, "hint_style", "cyber")
        self.assertEqual(self.read(), SAMPLE_TEXT.replace('"hint_style": "tactical"', '"hint_style": "cyber"'))
        self.assertEqual(nc.load_config(self.path).hint_style, "cyber")
        self.assertEqual(os.listdir(self.dir.name), ["layers.json"])    # 一時ファイルを残さない

    def test_creates_missing_file(self):
        nc.save_config_value(self.path, "show_hints", False)
        self.assertEqual(self.read(), '{\n  "show_hints": false\n}\n')
        self.assertIs(nc.load_config(self.path).show_hints, False)

    def test_broken_file_is_left_untouched(self):
        self.write("{ broken")
        with self.assertRaises(nc.ConfigError):
            nc.save_config_value(self.path, "show_dpi", False)
        self.assertEqual(self.read(), "{ broken")
        self.assertEqual(os.listdir(self.dir.name), ["layers.json"])
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `python3 -m pytest -q tests/test_common.py`
Expected: FAIL（`replace_top_level_value`、`save_config_value` がない）

- [ ] **Step 3: 実装する**

`napepro_common.py` の import に `tempfile` を足す（`import re` の次の行に `import tempfile`）。

`load_config` の後ろ（`class ConfigWatcher` の前）に追加:

```python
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
    # 書きかけのファイルを読み直しに拾われないよう、一時ファイルに書いてから置き換える
    folder = os.path.dirname(os.path.abspath(path))
    try:
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".layers-", suffix=".tmp")
    except OSError as e:
        raise ConfigError(f"{path} に書けません: {e}") from e
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(new)
        if text is not None:
            try:
                os.chmod(tmp, os.stat(path).st_mode & 0o777)    # 元のファイルの権限を引き継ぐ
            except OSError:
                pass
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise ConfigError(f"{path} に書けません: {e}") from e
```

モジュールの docstring の1行目の説明「設定ファイル (layers.json) の読込・検証・再読込、」を「設定ファイル (layers.json) の読込・検証・再読込・値の書き換え、」に変える。

- [ ] **Step 4: テストが通ることを確かめる**

Run: `python3 -m pytest -q tests`
Expected: 全部 PASS（95 件 + 新しい 11 件 = 106 件）

- [ ] **Step 5: コミットする**

```bash
git add napepro_common.py tests/test_common.py
git commit -F <メッセージファイル>   # 件名「layers.json の値だけを書き換えて保存する処理を追加する」
```

---

### Task 3: macOS のメニュー

**Files:**
- Modify: `napepro_toast.py`
- Create: `tests/test_menu.py`

**Interfaces:**
- Consumes: `MENU_ITEMS`、`MenuToggle`、`save_config_value`、`ConfigError`（Task 1, 2）
- Produces:
  - `build_menu(actions) -> NSMenu`。項目は `actions.menu_entries` に `[(NSMenuItem, key, value, toggle), ...]` として覚える。各項目の tag はこのリストの添字。オン／オフの項目は `value=True`、`toggle=True`。
  - `update_menu_states(entries, cfg)`。`getattr(cfg, key) == value` の項目にチェックを付ける。
  - `AppActions.menuSelect_(sender)`、`AppActions.menuNeedsUpdate_(menu)`。`AppActions.ctl` に Controller を持つ。
  - `Controller.set_value(key, value)`

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_menu.py` を作る:

```python
"""メニューからの設定変更の単体テスト。

    python3 -m unittest discover -s tests -v

macOS 版のテストは PyObjC がない環境では飛ばす。
"""
import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import napepro_common as nc  # noqa: E402

try:
    import napepro_toast as toast_mac  # noqa: E402
except ImportError:
    toast_mac = None

START_TEXT = '{\n  "hint_style": "tactical",\n  "show_dpi": false\n}\n'


class FakeCtl:
    """メニューから呼ばれる Controller の代わり"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.saved = []

    def set_value(self, key, value):
        self.saved.append((key, value))


class FakeHuds:
    def __init__(self):
        self.applied = []

    def apply_config(self, cfg):
        self.applied.append(cfg)


def entry_count():
    return sum(1 if isinstance(item, nc.MenuToggle) else len(item.options)
               for item in nc.MENU_ITEMS if item is not None)


class ConfigFileCase(unittest.TestCase):
    """一時フォルダーの layers.json を使うテストの土台"""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "layers.json")
        self.write(START_TEXT)
        self.huds = FakeHuds()
        self.toast = types.SimpleNamespace(mode=None, duration=None)

    def tearDown(self):
        self.dir.cleanup()

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()


@unittest.skipIf(toast_mac is None, "PyObjC がない")
class MacMenu(unittest.TestCase):
    def setUp(self):
        self.ctl = FakeCtl(nc.parse_config({"hint_style": "sumi", "show_dpi": False}))
        self.actions = toast_mac.AppActions.alloc().init()
        self.actions.ctl = self.ctl
        self.menu = toast_mac.build_menu(self.actions)

    def item(self, key, value):
        for item, k, v, _ in self.actions.menu_entries:
            if (k, v) == (key, value):
                return item
        raise AssertionError(f"{key}={value!r} の項目がない")

    def test_every_option_has_an_item(self):
        self.assertEqual(len(self.actions.menu_entries), entry_count())
        titles = [self.menu.itemAtIndex_(i).title() for i in range(self.menu.numberOfItems())]
        self.assertEqual(titles[0], "ヒントを表示")
        self.assertEqual(titles[-1], "Quit Nape Pro Toast")

    def test_choice_saves_value(self):
        self.actions.menuSelect_(self.item("hint_style", "cyber"))
        self.assertEqual(self.ctl.saved, [("hint_style", "cyber")])

    def test_toggle_saves_inverse(self):
        self.actions.menuSelect_(self.item("show_dpi", True))    # 今は false なので true を保存
        self.assertEqual(self.ctl.saved, [("show_dpi", True)])

    def test_states_follow_config(self):
        self.actions.menuNeedsUpdate_(self.menu)
        self.assertEqual(self.item("hint_style", "sumi").state(), 1)
        self.assertEqual(self.item("hint_style", "tactical").state(), 0)
        self.assertEqual(self.item("show_dpi", True).state(), 0)
        self.assertEqual(self.item("show_hints", True).state(), 1)


@unittest.skipIf(toast_mac is None, "PyObjC がない")
class MacSetValue(ConfigFileCase):
    def make(self):
        return toast_mac.Controller(nc.load_config(self.path), nc.ConfigWatcher(self.path),
                                    self.toast, self.huds, None)

    def test_saves_and_applies_at_once(self):
        ctl = self.make()
        with mock.patch.object(toast_mac.AppHelper, "callLater") as later:
            ctl.set_value("hint_style", "cyber")
        self.assertEqual(ctl.cfg.hint_style, "cyber")
        self.assertEqual(self.huds.applied[-1].hint_style, "cyber")
        self.assertEqual(self.read(), START_TEXT.replace('"tactical"', '"cyber"'))
        later.assert_not_called()       # 読み直しの予約を増やさない

    def test_broken_file_keeps_config(self):
        ctl = self.make()
        self.write("{ broken")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ctl.set_value("hint_style", "cyber")
        self.assertIn("! メニューの変更を保存できません:", out.getvalue())
        self.assertEqual(ctl.cfg.hint_style, "tactical")
        self.assertEqual(self.huds.applied, [])
        self.assertEqual(self.read(), "{ broken")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `python3 -m pytest -q tests/test_menu.py`
Expected: FAIL（`build_menu`、`menu_entries`、`set_value` がない）

- [ ] **Step 3: 実装する**

`napepro_toast.py` の `from napepro_common import (` に、`MENU_ITEMS`、`MenuToggle`、`save_config_value` を足す（既存の並びに合わせて、定数は大文字の行、クラスと関数はその次の行）。

`class AppActions(NSObject):` の直前に追加:

```python
MENU_ON, MENU_OFF = 1, 0    # NSControlStateValueOn / NSControlStateValueOff


def build_menu(actions):
    """MENU_ITEMS からメニューバーのメニューを作る

    選べる項目は actions.menu_entries に [(項目, キー, 値, オン／オフか), ...] として覚え、tag をその添字にする。
    オン／オフの項目の値は True（チェックの判定用）で、選ばれたら今の値を反転して保存する。
    """
    menu = NSMenu.alloc().init()
    entries = []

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
```

`AppActions` の docstring を「メニュー項目と、画面構成の変更通知の受け手。ctl に Controller を持つ」に変え、`screensChanged_` の後ろにメソッドを2つ追加:

```python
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
        """メニューを開く直前に、チェックをいまの設定に合わせる"""
        try:
            update_menu_states(self.menu_entries, self.ctl.cfg)
        except Exception:
            traceback.print_exc()
```

`Controller` の `on_dpi` の後ろに追加:

```python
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
```

`main()` で、`actions = AppActions.alloc().init()` の次の行に `actions.ctl = ctl` を足す。メニューを作る部分を次のように置き換える:

```python
    # メニューバーの「NP」。設定の切り替えと終了
    status = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
    status.button().setTitle_("NP")
    status.setMenu_(build_menu(actions))
    actions.status = status  # GC 防止
```

モジュールの docstring にメニューの説明があれば（「メニューバーに小さな項目（終了用）」など）、「メニューバーの NP から、ヒントの表示・スタイル・表示位置・表示する画面などを切り替えられる（layers.json に保存する）」の趣旨に更新する。

- [ ] **Step 4: テストが通ることを確かめる**

Run: `python3 -m pytest -q tests`
Expected: 全部 PASS（106 件 + 新しい 6 件 = 112 件）

続けて、メニューの組み立てを実際の AppKit で確かめる（ウィンドウは出ない）:

Run: `python3 -c "import napepro_toast as t; a = t.AppActions.alloc().init(); m = t.build_menu(a); print(m.numberOfItems(), len(a.menu_entries))"`
Expected: `10 16`

上のメニューの項目数は「トグル 3 + サブメニューの親 4 + `MENU_ITEMS` の区切り線 1 + Quit の前の区切り線 1 + Quit 1 = 10」。選べる項目の数は「トグル 3 + 選択肢 4 + 2 + 4 + 3 = 16」。

- [ ] **Step 5: コミットする**

```bash
git add napepro_toast.py tests/test_menu.py
git commit -F <メッセージファイル>   # 件名「macOS 版のメニューバーから設定を切り替えられるようにする」
```

---

### Task 4: Windows のタスクトレイのメニュー

**Files:**
- Modify: `napepro_toast_win.py`
- Modify: `tests/test_menu.py`

**Interfaces:**
- Consumes: `MENU_ITEMS`、`MenuToggle`、`save_config_value`、`ConfigError`（Task 1, 2）
- Produces:
  - `tray_items(pystray, q, get_cfg) -> list`。Quit を除くトレイのメニュー項目を返す。`pystray` はモジュール（テストでは偽物）。
  - `setup_tray(root, q, get_cfg)`
  - `Controller.handle("set", (key, value))`、`Controller.set_value(key, value)`

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_menu.py` の `try: import napepro_toast ...` の後ろに追加:

```python
import queue  # noqa: E402

import napepro_toast_win as toast_win  # noqa: E402


class FakeTrayItem:
    """pystray.MenuItem の代わり。受け取った引数を覚える"""

    def __init__(self, text, action, checked=None, radio=False):
        self.text = text
        self.action = action
        self.checked = checked
        self.radio = radio


class FakeTrayMenu:
    SEPARATOR = object()

    def __init__(self, *items):
        self.items = items


FAKE_PYSTRAY = types.SimpleNamespace(MenuItem=FakeTrayItem, Menu=FakeTrayMenu)
```

ファイルの最後の `if __name__ == "__main__":` の前に追加:

```python
class WinTray(unittest.TestCase):
    def setUp(self):
        self.q = queue.Queue()
        self.cfg = nc.parse_config({"hint_display": "all", "show_hints": False})
        self.items = toast_win.tray_items(FAKE_PYSTRAY, self.q, lambda: self.cfg)

    def top(self, label):
        return next(item for item in self.items if item is not FakeTrayMenu.SEPARATOR and item.text == label)

    def test_top_level_follows_menu_items(self):
        expected = [FakeTrayMenu.SEPARATOR if item is None else item.label for item in nc.MENU_ITEMS]
        actual = [item if item is FakeTrayMenu.SEPARATOR else item.text for item in self.items]
        self.assertEqual(actual, expected)

    def test_choice_is_radio_submenu(self):
        submenu = self.top("ヒントを出す画面").action
        self.assertIsInstance(submenu, FakeTrayMenu)
        labels = [item.text for item in submenu.items]
        self.assertEqual(labels, ["メイン", "ポインタのある画面", "ポインタに追従", "全部の画面"])
        everything = submenu.items[3]
        self.assertTrue(everything.radio)
        self.assertTrue(everything.checked(everything))
        self.assertFalse(submenu.items[0].checked(submenu.items[0]))
        everything.action()
        self.assertEqual(self.q.get_nowait(), ("set", ("hint_display", "all")))

    def test_toggle_puts_inverse(self):
        item = self.top("ヒントを表示")
        self.assertFalse(item.checked(item))
        item.action()
        self.assertEqual(self.q.get_nowait(), ("set", ("show_hints", True)))

    def test_checked_reads_current_config(self):
        item = self.top("ヒントを表示")
        self.cfg = nc.parse_config({})      # 設定を読み直した後の状態
        self.assertTrue(item.checked(item))


class WinSetValue(ConfigFileCase):
    def make(self):
        return toast_win.Controller(nc.load_config(self.path), nc.ConfigWatcher(self.path),
                                    self.toast, self.huds, None)

    def test_set_message_saves_and_applies(self):
        ctl = self.make()
        ctl.handle("set", ("hint_style", "cyber"))
        self.assertEqual(ctl.cfg.hint_style, "cyber")
        self.assertEqual(self.huds.applied[-1].hint_style, "cyber")
        self.assertEqual(self.read(), START_TEXT.replace('"tactical"', '"cyber"'))

    def test_broken_file_keeps_config(self):
        ctl = self.make()
        self.write("{ broken")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ctl.handle("set", ("hint_style", "cyber"))
        self.assertIn("! メニューの変更を保存できません:", out.getvalue())
        self.assertEqual(ctl.cfg.hint_style, "tactical")
        self.assertEqual(self.read(), "{ broken")
```

- [ ] **Step 2: テストが失敗することを確かめる**

Run: `python3 -m pytest -q tests/test_menu.py`
Expected: FAIL（`tray_items` がない、`handle("set", ...)` が何もしない）

- [ ] **Step 3: 実装する**

`napepro_toast_win.py` の `from napepro_common import (` に、`MENU_ITEMS`、`MenuToggle`、`save_config_value` を足す（並びは既存に合わせる）。

`setup_tray` を次のように置き換える（直前に小さな関数を4つ置く）:

```python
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


def setup_tray(root, q, get_cfg):
    """pystray があればトレイアイコンを出す（任意）。設定の切り替えと終了のメニューを付ける"""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    img = Image.new("RGB", (64, 64), "#141414")
    d = ImageDraw.Draw(img)
    d.rectangle((8, 8, 56, 56), outline="white", width=4)
    d.text((18, 22), "NP", fill="white")
    menu = pystray.Menu(*tray_items(pystray, q, get_cfg), pystray.Menu.SEPARATOR,
                        pystray.MenuItem("Quit", lambda: root.after(0, root.destroy)))
    icon = pystray.Icon("napepro-toast", img, "Nape Pro Toast", menu=menu)
    threading.Thread(target=icon.run, daemon=True).start()
    return icon
```

`Controller.handle` の最後の `elif kind == "dpi":` ブロックの後ろに追加:

```python
        elif kind == "set":
            self.set_value(*value)
```

`Controller.poll_config` の前に追加:

```python
    def set_value(self, key, value):
        """メニューで選んだ値を layers.json に保存し、すぐに反映する（Tk のスレッドで呼ぶ）"""
        try:
            save_config_value(self.watcher.path, key, value)
        except ConfigError as e:
            print("! メニューの変更を保存できません:", e, flush=True)
            return
        self.poll_config()
```

`main()` で、`tray = setup_tray(root)` の行と `q = queue.Queue()` の行を、次の順に並べ替える:

```python
    q = queue.Queue()
    tray = setup_tray(root, q, lambda: ctl.cfg)
```

モジュールの docstring の「タスクトレイの NP アイコンから Quit（pystray + pillow を入れた場合）」を「タスクトレイの NP アイコンから、ヒントの表示・スタイル・表示位置・表示する画面などの切り替えと Quit（pystray + pillow を入れた場合。切り替えは layers.json に保存する）」に変える。

- [ ] **Step 4: テストが通ることを確かめる**

Run: `python3 -m pytest -q tests`
Expected: 全部 PASS（112 件 + 新しい 6 件 = 118 件）

- [ ] **Step 5: コミットする**

```bash
git add napepro_toast_win.py tests/test_menu.py
git commit -F <メッセージファイル>   # 件名「Windows 版のタスクトレイから設定を切り替えられるようにする」
```

---

### Task 5: README と同梱の `layers.json`

**Files:**
- Modify: `README.md`
- Modify: `layers.json`

- [ ] **Step 1: README の macOS の節を更新する**

「メニューバーに「NP」が出れば起動中。終了はそこから Quit。」を次に置き換える:

```
メニューバーに「NP」が出れば起動中。NP のメニューから設定を切り替えられ（下の「メニューからの切り替え」）、終了もそこから Quit。
```

- [ ] **Step 2: README の Windows の節を更新する**

`pip install pystray pillow            # 任意: タスクトレイに終了メニューを出す` を次に置き換える:

```
pip install pystray pillow            # 任意: タスクトレイに設定の切り替えと終了のメニューを出す
```

- [ ] **Step 3: README の設定の例と説明に `show_hints` を足す**

設定の例（` ```json ` のブロック）で、`"hint_style": "tactical",` の前の行に `"show_hints": true,` を足す（字下げは空白2つ）。

「操作ヒント:」の箇条書きで、`hints` の行の次に追加:

```
- `show_hints`: ヒントを表示するか（既定 `true`）。`false` のあいだはヒントを隠し、トーストだけを出します
```

- [ ] **Step 4: README に「メニューからの切り替え」を足す**

「Windows 版は高 DPI に対応していないため、…」の段落の後ろ（`## 操作ヒント表示` の前）に追加:

```
### メニューからの切り替え

メニューバー（macOS）／タスクトレイ（Windows）の NP から、次の設定を切り替えられます。

- ヒントを表示（`show_hints`）
- スタイル（`hint_style`）、表示位置（`hint_position`）、ヒントを出す画面（`hint_display`）
- トーストを出す画面（`toast_display`）、DPI のトースト（`show_dpi`）、ジェスチャー・スクロールのトースト（`show_gesture_scroll`）

選んだ値は `layers.json` に保存されます。書き換えるのはそのキーの値の部分だけで、ほかの行（`hints` の並びや空白）はそのまま残ります。キーが書かれていなければ末尾に足します。`layers.json` の JSON が壊れているあいだは保存せず、コンソールに警告を出します。
```

- [ ] **Step 5: 同梱の `layers.json` に足す**

`"hint_style": "tactical",` の行の前に `"show_hints": true,` の行を足す（字下げは空白2つ）。

Run: `python3 -m json.tool layers.json`
Expected: エラーなく中身が表示される

- [ ] **Step 6: テストを流してコミットする**

Run: `python3 -m pytest -q tests`
Expected: 全部 PASS（118 件）

```bash
git add README.md layers.json
git commit -F <メッセージファイル>   # 件名「メニューからの切り替えと show_hints を README と layers.json に追加する」
```

---

### Task 6: 実機で確かめる（macOS）

- [ ] **Step 1:** すでに動いている `napepro_toast.py` がないか `pgrep -fl napepro_toast` で確かめる。動いていれば、止めてよいかユーザーに聞く。そのうえで `python3 napepro_toast.py` をバックグラウンドで動かす。
- [ ] **Step 2:** ユーザーに次を確かめてもらう。
  1. NP のメニューの並びと表示名が設計どおりで、今の値にチェックが付いている。
  2. 「ヒントを表示」を外すとヒントが消え、レイヤーを切り替えるとトーストだけが出る。もう一度付けると、今のレイヤーのヒントが出る。
  3. スタイル・表示位置・ヒントを出す画面・トーストを出す画面を切り替えると、すぐに見た目が変わる。
  4. DPI のトーストを外すと、DPI ボタンを押してもトーストが出ない。
  5. `git diff layers.json` で、切り替えたキーの行だけが変わっている。
  6. `layers.json` を手で書き換えて保存すると、メニューのチェックもそれに合わせて変わる。
- [ ] **Step 3:** バックグラウンドのプロセスを `kill` で止める（TaskStop だけでは Python が残る）。`git checkout -- layers.json` で同梱の内容に戻す。Windows 版は実機では確かめられないので、PR に明記する。
