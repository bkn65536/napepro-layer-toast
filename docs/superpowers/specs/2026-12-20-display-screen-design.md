# 表示するモニターの選択 設計

- 作成日: 2026-12-20
- 状態: 設計承認済み

## 目的

トーストとヒント窓を、メインのモニターだけでなく、ポインタのあるモニターや全部のモニターにも出せるようにする。トーストとヒント窓は別々に設定できる。

## 背景

- いまはトーストもヒント窓も、macOS は `NSScreen.mainScreen()`、Windows は `SPI_GETWORKAREA` / `winfo_screenwidth` の画面にしか出ない。
- トラックボールでモニターをまたいで操作すると、作業中の画面に出ず見落とす。
- macOS の `NSScreen.mainScreen()` はメニューバーのある画面ではなく「キーボード操作を受けている窓がある画面」を指すため、いまも条件によってはメインでない画面に出ている可能性がある。

## 設定（`layers.json`）

| キー | 値 | 既定値 | 内容 |
|---|---|---|---|
| `toast_display` | `main` / `pointer` / `all` | `main` | トーストを出す画面 |
| `hint_display` | `main` / `pointer` / `follow` / `all` | `main` | ヒント窓を出す画面 |

- `main`: メインの画面。macOS はメニューバーのある画面（`NSScreen.screens()` の先頭）、Windows はプライマリモニター。
- `pointer`: 表示するときにポインタがある画面。トーストは出すたび、ヒント窓はレイヤーを切り替えたとき（と設定を読み直したとき）に決める。
- `follow`（ヒント窓だけ）: ポインタのある画面。表示しているあいだにポインタが別の画面へ移ったら、窓もその画面へ移る。
- `all`: つながっている全部の画面に1枚ずつ出す。
- ポインタがどの画面の範囲にも入っていないとき（画面の上端・右端ちょうどなど）は、ポインタに最も近い画面に出す。距離が同じならメインに近い側（並びの早い側）にする。ポインタの位置が分からないときはメインの画面に出す。
- 決められた値以外を書いたときは、警告を出して `main` に戻す（`hint_style` などと同じ扱い）。

## 構成

方針: 「どの画面に出すか」の判断と、窓の増減・移動の管理を `napepro_common.py` に置き、GUI に触れずにテストできるようにする。OS 側の窓は「渡された作業領域に出る1枚の窓」に整える。

### 座標と画面の表し方

- 矩形は `(x, y, 幅, 高さ)` のタプルで、座標系は各 OS のもの（macOS は左下原点で上向き、Windows は左上原点で下向き）。共通部分は「点が矩形に入っているか」だけを見るので、座標系の違いを意識しない。
- `ScreenInfo(frame, work)`（frozen dataclass）: `frame` は画面全体、`work` は作業領域（macOS はメニューバーと Dock を除いた `visibleFrame`、Windows はタスクバーを除いた `rcWork`）。
- 画面の一覧は `ScreenInfo` のリストで、**先頭をメインの画面**とする。

### `napepro_common.py`

- 定数 `TOAST_DISPLAYS = ("main", "pointer", "all")`、`HINT_DISPLAYS = ("main", "pointer", "follow", "all")`、既定値 `DEFAULT_DISPLAY = "main"`
- `Config.toast_display: str`、`Config.hint_display: str` と、その検証
- `target_screens(mode, screens, pointer) -> list[ScreenInfo]`
  - `main` → 先頭の1つ
  - `pointer` / `follow` → `pointer` を `frame` に含む画面1つ。どれにも入らない、または `pointer` が None なら先頭
  - `all` → 全部
  - `screens` が空なら空のリスト
- 点が矩形に入っているかの判定は、既存の `hover_factor` と同じ式を小さな関数にまとめて共用する。
- `HintGroup`: ヒント窓を、表示モードに合わせて画面ごとに持つ。
  - コンストラクタ: `HintGroup(cfg, make_hud, get_screens, get_pointer)`
    - `make_hud(cfg, work)` が窓を1枚作って返す。窓は `apply_config(cfg)`、`set_layer(layer)`、`move_to(work)`、`close()` を持つ。
    - `get_screens()` は画面の一覧、`get_pointer()` はポインタ位置 `(x, y)`（分からなければ None）を返す。
  - `apply_config(cfg)`: 出す画面を決め直してから、各窓に `apply_config`。
  - `set_layer(layer)`: モードが `pointer` / `follow` なら出す画面を決め直してから、各窓に `set_layer`。
  - `poll_pointer()`: OS 側が一定間隔（`HOVER_POLL`）で呼ぶ。モードが `follow` のときだけ出す画面を決め直す。
  - `screens_changed()`: 画面構成が変わったときに OS 側が呼ぶ。出す画面を決め直す。
  - 決め直し: 出す作業領域の並びを `target_screens` で求め、窓の数を合わせる（足りなければ `make_hud` で作って今のレイヤーを `set_layer`、余れば `close()`）。作業領域が変わった窓だけ `move_to` する。
- `ToastGroup`: トーストを、表示モードに合わせて画面ごとに出す。
  - コンストラクタ: `ToastGroup(mode, duration, make_toast, get_screens, get_pointer)`
    - `make_toast(duration)` がトーストの窓を1枚作って返す。窓は `duration` 属性、`show(text, work)`、`close()` を持つ。
  - `mode`、`duration` 属性: 設定の読み直しで書き換える。`duration` は持っている全部の窓に反映する。
  - `show(text)`: 出す作業領域を `target_screens` で求め、窓の数を合わせて（余った窓は `close()`）、各窓に `show(text, work)`。

### macOS（`napepro_hud_mac.py`、`napepro_toast.py`）

- `HintHUD(cfg, work)`: 位置を `NSScreen.mainScreen()` ではなく渡された `work` から決める。`move_to(work)` は窓の位置だけを変え、行が滑り込む演出はやり直さない。`close()` は窓を閉じ、タイマーを無効にする。
- トーストの窓 `Toast` も `show(text, work)` と `close()` を持つ形にする。メニュー（Quit）の受け手は `Toast` から切り離す。
- 画面の一覧は `NSScreen.screens()` から `ScreenInfo` を作る（先頭がメニューバーのある画面）。ポインタ位置は既存の `pointer_location()`。
- 画面構成の変更は `NSApplicationDidChangeScreenParametersNotification` で受け、`HintGroup.screens_changed()` を呼ぶ。
- `HintGroup.poll_pointer()` を `HOVER_POLL` ごとに呼ぶ。
- Controller はトーストに `ToastGroup.show(text)` を使い、設定の読み直しで `ToastGroup.mode` と `duration` を更新する。

### Windows（`napepro_hud_win.py`、`napepro_toast_win.py`）

- モニターの一覧は `EnumDisplayMonitors` と `GetMonitorInfoW` で取る。`rcMonitor` を `frame`、`rcWork` を `work` にし、`MONITORINFOF_PRIMARY` の付いたモニターを先頭に並べる。取れなければ従来の `SPI_GETWORKAREA` と画面サイズから1画面ぶんを作る。
- `HintHUD(root, cfg, work)` と `move_to(work)`、`close()`。トーストの窓も `show(text, work)`、`close()` を持つ。
- 左や上にあるモニターでは座標が負になる。Tk の `geometry` にはそのまま `+-1920+0` の形で渡す。
- 画面構成の変化は、設定の読み直しと同じ1秒ごとの確認でモニターの一覧を比べ、変わっていたら `HintGroup.screens_changed()` を呼ぶ。
- ポインタ位置は `winfo_pointerxy()`。`HintGroup.poll_pointer()` を `HOVER_POLL` ごとに呼ぶ。
- 高 DPI 非対応のため、拡大率がモニターごとに違う環境では位置がずれるおそれがある。今回は直さず README に書く。

### README

- 設定項目に `toast_display` と `hint_display` を追加し、各値の意味を書く。
- Windows の高 DPI 環境での注意を書く。
- 同梱の `layers.json` に `"toast_display": "main"` と `"hint_display": "main"` を追加する。

## 変わらないこと

- 既定値（`main`）のままなら、見た目は従来と同じ（macOS で `mainScreen()` がメニューバーのない画面を指していた場合を除く）。
- ホバーで薄くなる動きは窓ごとに働く。`all` でも、ポインタが重なった画面の窓だけが薄くなる。
- デバイスへの書き込みや問い合わせはしない。

## テスト

`tests/test_common.py` に追加する。

- 設定: `toast_display` / `hint_display` の既定値、各値の受け付け、決められた値以外での警告と既定値への戻り（`follow` はトーストでは不可）
- `target_screens`: 各モード、ポインタがどの画面にも入らないとき（最も近い画面を選ぶ）、ポインタが None のとき、画面が空のとき
- `HintGroup`（偽物の窓・画面・ポインタを渡す）
  - モードごとの窓の数（`main` / `pointer` / `follow` は1枚、`all` は画面の数）
  - `pointer`: レイヤー切替で、ポインタのある画面へ移る。`poll_pointer` では移らない
  - `follow`: `poll_pointer` で、ポインタのある画面へ移る。同じ画面なら `move_to` を呼ばない
  - `all` で画面が増減したときに、窓が作られる・閉じられる。新しい窓には今のレイヤーが渡る
  - 設定の読み直しでモードが変わったときに、窓の数が合う
- `ToastGroup`: モードごとに出す窓の数と作業領域、`duration` の反映、画面が減ったときに余った窓を閉じる

GUI 側は、macOS の実機で2画面にして各モードを確かめる。Windows 版は実機では確認できない。
