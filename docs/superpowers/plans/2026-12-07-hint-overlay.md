# 操作ヒント表示 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 今いるレイヤーのボタン割り当てを、設定で選べる4スタイル（tactical / sumi / cyber / plain）で画面右端に常時表示する。

**Architecture:** 設定の読込・検証・表示データ生成を GUI 非依存の `napepro_common.py` に切り出し、macOS と Windows の起動スクリプトから共有する。ヒント窓は OS ごとに別モジュール（`napepro_hud_mac.py` / `napepro_hud_win.py`）とし、どちらも `apply_config(cfg)` と `set_layer(layer)` の2つだけを公開する。既存トーストの動作は変えない。

**Tech Stack:** Python 3.9+、標準ライブラリ、PyObjC（AppKit / Foundation のみ）、hidapi、tkinter（Windows）。

設計書: `docs/superpowers/specs/2026-12-07-hint-overlay-design.md`
見た目の基準: `docs/mockups/hint-overlay.html`

## Global Constraints

- Python 3.9 で動くこと（`X | None` の実行時評価を使わない。`from __future__ import annotations` を付ける）。
- 依存を増やさない。macOS は `pyobjc-framework-Cocoa` と `hidapi` のみ（`Quartz` は使わない）。Windows は `hidapi`（任意で `pystray` / `pillow`）のみ。
- デバイスへは書き込まない。
- 起動スクリプトの名前（`napepro_toast.py` / `napepro_toast_win.py`）と既存の起動方法、既存の設定キーの意味は変えない。
- `hint_style` は `tactical` / `sumi` / `cyber` / `plain`、既定 `tactical`。`hint_position` は `bottom-right` / `top-right`、既定 `bottom-right`。`hint_opacity` は 0.2〜1.0、既定 0.6。`hint_blur` の既定は `true`。
- ドキュメントとコメントは通常の日本語で書く。
- コミットはユーザーの指示があったときだけ行う（このプランの各タスクにコミット手順は含めない）。
- このプランは実装者と作成者が同じセッションである前提で、描画コードは全文を載せず、寸法と色の仕様で示す。描画の最終調整はモックとの見比べで行う。

---

### Task 1: 共通モジュール `napepro_common.py`

**Files:**
- Create: `napepro_common.py`
- Test: `tests/test_common.py`

**Interfaces:**
- Produces:
  - 定数 `KEYCHRON_VID`, `RAW_USAGE_PAGE`, `MSG_LAYER`, `GESTURE_LAYER`, `SCROLL_LAYER`, `STYLES`, `POSITIONS`, `PALETTE`
  - `class ConfigError(Exception)`
  - `Config`（frozen dataclass）: `names: dict[str, str]`, `show_gesture_scroll: bool`, `duration: float`, `hints: dict[int, tuple[tuple[str, str], ...]]`, `hint_style: str`, `hint_opacity: float`, `hint_blur: bool`, `hint_position: str`, `colors: dict[int, str]`, `warnings: tuple[str, ...]`
  - `HintView`（frozen dataclass）: `layer: int`, `number: str`（2桁、例 `"01"`）, `daiji: str`（例 `"壱"`）, `name: str`, `color: str`（`#RRGGBB`）, `rows: tuple[tuple[str, str], ...]`
  - `parse_config(raw: dict) -> Config`
  - `load_config(path: str) -> Config`（ファイルなし → 既定値、JSON 不正 → `ConfigError`）
  - `ConfigWatcher(path)`: `poll() -> Config | None`, `take_error() -> str | None`
  - `layer_color(cfg, layer: int) -> str`
  - `hint_view(cfg, layer: int) -> HintView | None`
  - `toast_text(cfg, layer: int) -> str`
  - `parse_layer_report(report: bytes) -> int | None`
  - `hex_to_rgb(color: str) -> tuple[float, float, float]`（各 0.0〜1.0）

- [ ] **Step 1: テストを書く**（`tests/test_common.py`、`unittest`）。確認する内容:
  - 空の辞書 → 既定値（`hint_style == "tactical"`, `hint_opacity == 0.6`, `hint_blur is True`, `hint_position == "bottom-right"`, `hints == {}`, `names["8"] == "Gesture"`, `names["9"] == "Scroll"`, 警告なし）
  - `hints` の正常系（キーは int、値は文字列2つのタプルの列、順序保持）
  - `hints` の不正行は読み飛ばして警告、空配列や全行不正のレイヤーは `hints` に入らない、レイヤー番号が数字でないキーは警告
  - 不明な `hint_style` / `hint_position` → 既定値 + 警告
  - `hint_opacity` の範囲外は丸めて警告、数値以外（`true` を含む）は既定値 + 警告
  - `colors` の正常系（大文字に正規化）と不正表記（警告して無視）
  - `layer_color`: 上書き優先、なければ `PALETTE[layer % 10]`
  - `hint_view`: 番号2桁、大字（`1 → "壱"`, `10 → "壱零"`）、名前なしは `"Layer N"`、`hints` なしは `None`
  - `toast_text`: `"Layer 1  Nav"` / 名前が空なら `"Layer 2"`
  - `parse_layer_report`: `a3 03 ...` → `2`、先頭が `a3` 以外・2バイト目 0・長さ不足 → `None`
  - `hex_to_rgb("#FF8000")` → `(1.0, 128/255, 0.0)`
  - `load_config`: ファイルなし → 既定値、壊れた JSON → `ConfigError`、最上位が配列 → `ConfigError`
  - `ConfigWatcher`: 変更なし → `None`、書き換え後 → 新しい `Config`、壊れた JSON → `None` かつ `take_error()` が文字列を1回だけ返す
- [ ] **Step 2: 失敗を確認** — `python3 -m unittest discover -s tests -v` → `ModuleNotFoundError: napepro_common`
- [ ] **Step 3: 実装**
- [ ] **Step 4: 成功を確認** — `python3 -m unittest discover -s tests -v` → 全件 OK

### Task 2: macOS ヒント窓 `napepro_hud_mac.py`

**Files:**
- Create: `napepro_hud_mac.py`

**Interfaces:**
- Consumes: `Config`, `HintView`, `hint_view`, `hex_to_rgb`（Task 1）
- Produces: `class HintHUD`（通常の Python クラス。メインスレッドから呼ぶ）
  - `HintHUD(cfg: Config)`
  - `apply_config(cfg: Config) -> None`
  - `set_layer(layer: int | None) -> None`
  - `render_png(path: str, backdrop: str | None = None) -> None`（確認用。現在の内容を PNG に書き出す）

- [ ] **Step 1: 窓と描画の土台** — 透過 `NSPanel`（枠なし・非アクティブ化・クリック透過・全スペース・フルスクリーン補助・影なし・`NSStatusWindowLevel`）、`isFlipped` が真の `NSView` サブクラス、書体と色のヘルパー、文字のベースライン配置ヘルパー。
- [ ] **Step 2: `plain` スタイル** — 角丸14の箱 `rgb(30,34,38)`、内側 1px 白 8%、余白 上12 右18 下14 左14。レイヤー名 12.5px `#DDE1E4`、下余白 10。キー: 高さ23・最小幅32・左右余白7・角丸6・レイヤー色・下端 2px 黒 20%・文字 `#1E2226`。行間 7、列間 10。機能名 14px `#F4F2EC`。
- [ ] **Step 3: `tactical` スタイル** — 余白 上14 右34 下16 左96。帯: 左 透明 → 44% 位置で `rgb(9,13,17)` の横グラデーション。右端 5px のレイヤー色の縦線。中身を -9° 傾ける（右上基準）。番号 50px レイヤー色、名前 18px 大文字・字間 0.18em、名前の下に 1px 白 50% の線、下余白 11。キー: 高さ22・最小幅40・左右余白8・左上 6px 角落とし・レイヤー色・文字 `#0A0E12` 16px。行間 6、列間 12。機能名 14px 太め、黒 60% の影。
- [ ] **Step 4: `sumi` スタイル** — 余白 上16 右0 下18 左104。帯: 左 透明 → 46% 位置で `rgb(15,12,9)`。上下 1px の線: 透明 → 55% 位置で `#C8A45A`。短冊: 幅27・右余白26・上端から・上余白12 下余白20・下端 9px の燕尾・レイヤー色・文字 `#17120C` 15px 明朝・字間 0.22em・大字と名前の間 9。全角文字は正立、半角は時計回りに90°回す。キー: 高さ28・最小幅28・左右余白7・1.5px レイヤー色の輪・内側 `rgb(15,12,9)` 35%・文字 `#F3EBDA` 12.5px 明朝・列内で中央寄せ。行間 8、列間 12、行と短冊の間 18。機能名 15px 明朝・字間 0.1em・`#F3EBDA`・影。
- [ ] **Step 5: `cyber` スタイル** — 余白 上34 右22 下16 左18。左上と右下を 14px 落とした面 `rgb(7,11,20)`、1.5px レイヤー色の枠線、枠線に発光（ぼかし 7、レイヤー色 80%）。タグ: 左14 上0・余白 上5 右20 下3 左10・右辺が 10px 斜め・レイヤー色・文字 `#070B14` 15px 大文字・字間 0.18em・番号と名前の間 9。キー: 高さ22・最小幅38・左右余白7・1px レイヤー色の枠・内側レイヤー色 16%・文字レイヤー色 15px・発光。行間 6、列間 12。機能名 14px `#EAF4FF`・発光。発光が切れないよう周囲に 16px の余白を取る。
- [ ] **Step 6: ぼかし** — `NSVisualEffectView` を背面に置き、スタイルごとの形の `maskImage` を当てる。`hint_blur` が偽なら外す。
- [ ] **Step 7: 動き** — 表示時は窓をフェードイン、行を 30ms ずつずらして右から 14px 滑り込ませる（1行 0.26 秒、ease-out）。非表示時は 0.2 秒でフェードアウト。`NSWorkspace` の `accessibilityDisplayShouldReduceMotion` が真なら滑り込みなし。
- [ ] **Step 8: 配置** — `NSScreen.mainScreen().visibleFrame()` を基準に、`tactical` / `sumi` は右端に接し下（または上）から 30、`cyber` / `plain` は右と下（または上）から 24。
- [ ] **Step 9: 書き出しで確認** — 確認用スクリプトで4スタイル × 明暗の背景を PNG に書き出し、モックと見比べて調整する。

### Task 3: macOS 起動スクリプトへの組込み

**Files:**
- Modify: `napepro_toast.py`

**Interfaces:**
- Consumes: Task 1 の全関数、`HintHUD`（Task 2）

- [ ] **Step 1:** 定数と設定読込を `napepro_common` に置き換える。トーストの文字列は `toast_text` を使う。
- [ ] **Step 2:** HID スレッドからの通知を `PyObjCTools.AppHelper.callAfter` でメインスレッドに渡す。イベントは接続（レイヤー 0 と仮定）、レイヤー変更、切断の3種。
- [ ] **Step 3:** `ConfigWatcher` を1秒ごとに確認し、新しい設定をトーストの表示秒数とヒント窓に反映する。警告とエラーは標準出力に出す。`--duration` 指定時はそちらを優先し続ける。
- [ ] **Step 4:** `--demo` を追加する。デバイスを開かず、`hints` のあるレイヤーを 2.5 秒ごとに順に切り替える（途中に非表示を1回挟む）。
- [ ] **Step 5: 確認** — `python3 napepro_toast.py --demo --config <確認用の設定>` を起動し、画面で4スタイルを確認する。設定ファイルを書き換えて即時反映を確認する。

### Task 4: Windows ヒント窓と組込み

**Files:**
- Create: `napepro_hud_win.py`
- Modify: `napepro_toast_win.py`

**Interfaces:**
- Consumes: Task 1 の全関数
- Produces: `class HintHUD`: `HintHUD(root, cfg)`, `apply_config(cfg)`, `set_layer(layer)`

- [ ] **Step 1:** `Toplevel` + `Canvas`。枠なし・最前面・`-alpha` は `hint_opacity`・`-transparentcolor` で形の外側を抜く。拡張ウィンドウスタイル（`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`）でクリックを透過する（失敗しても続行）。
- [ ] **Step 2:** 4スタイルの簡易描画。寸法と色は Task 2 と同じ値を使い、溶ける帯は単色の帯、発光・ぼかし・傾き・滑り込みは省く。書体は `Bahnschrift Condensed` / `Bahnschrift` / `Yu Gothic UI` / `Yu Mincho`。
- [ ] **Step 3:** `napepro_toast_win.py` を Task 3 と同じ流れに組み替える（共通モジュール、接続・変更・切断のイベント、設定の再読込、`--demo`）。
- [ ] **Step 4: 確認** — `python3 -m py_compile napepro_hud_win.py napepro_toast_win.py`。起動確認はこの環境ではできない。

### Task 5: ドキュメントと設定例

**Files:**
- Modify: `README.md`, `layers.json`
- Create: `docs/hints-*.png`（実機のスクリーンショットが撮れた場合）

- [ ] **Step 1:** `layers.json` に `hints` の例と新しいキーを追加する。
- [ ] **Step 2:** README に操作ヒント表示の節（設定キー、4スタイル、即時反映、`--demo`、Windows は簡易版・実機未検証）を追加する。ファイル構成の変更（3ファイルを同じフォルダに置く）を書く。存在しない `docs/toast.png` への参照を直す。

### Task 6: 最終確認

- [ ] `python3 -m unittest discover -s tests -v` が全件 OK
- [ ] `python3 -m py_compile napepro_common.py napepro_hud_mac.py napepro_hud_win.py napepro_toast.py napepro_toast_win.py napepro_sniff.py`
- [ ] `--demo` を起動して4スタイルと即時反映を確認
- [ ] 設計書の各項目に対応する実装があることを確認
