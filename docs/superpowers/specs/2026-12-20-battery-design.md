# バッテリー残量の表示 設計

- 作成日: 2026-12-20
- 状態: 設計承認済み

## 目的

Nape Pro のバッテリー残量を、ヒント窓の見出しの右端に、アイコンと数字で表示する。

## 背景（2026-12-20 の実測）

- デバイスは、何もしなくても ff60 に `a7 30 <残量>` を約 30 秒おきに送ってくる（12-19 の実測では 1〜4 分おき）。
  - 3バイト目が残量（%）。
  - Launcher を開いたときに届いた `a7 31 5c`（=92）と、Launcher の表示（92%）が一致した。
- `a7 30` の値は ±2 ほど揺れる（89 → 90 → 92 → 90 のように行き来する）。
- USB 接続のときに `a7 30` が届くかは確かめていない。

## 動き

### 残量の取り出し

- `a7 30 <残量>` のレポートだけを使う。
  - 1バイト目が `0xA7`、2バイト目が `0x30`、3バイト目が 0〜100 のもの。
  - 101 以上、または3バイト目がないものは読み飛ばす。
- デバイスへの書き込みや問い合わせはしない。届いたレポートを読むだけにする。

### 揺れのならし方

- 直近 5 回ぶんの値の中央値を表示する。
- 個数が偶数のときは、真ん中の2つの小さいほうを使う（表示は整数）。
- 接続した直後は、届いたぶんだけで決める。
- 切断したら、覚えている値を捨てる。
- まだ1回も届いていないあいだは表示しない（残量は分からない扱い）。

### 表示

- ヒント窓の見出しの右端に、電池のアイコンと数字（例: `92%`）を出す。
  - アイコンは電池の外形で、中を残量の割合だけ塗る。
- スタイルごとの置き場所:
  - plain: レイヤー名の行の右端
  - tactical: 見出しの行の右端。見出しと同じく傾け、見出しの下線の上に置く
  - cyber: 枠の上辺の右端（左のタグと反対側）
  - sumi: 横書きの見出しがないので、右側の縦の短冊（見出し）のすぐ下
- 色はスタイルの文字の色に合わせる。残量が 20% 以下なら、アイコンと数字を赤（`#E5484D`）にする。
- 数字を置く幅は `100%` の幅で確保しておく。残量が変わっても、窓の大きさを変えないため。
  - `show_battery` が `true` なら、残量が分からないあいだも幅は確保し、何も描かない。
- 残量が変わったときは描き直すだけで、行の滑り込みのアニメーションはやり直さない。
- ヒント窓の中に出すので、ヒントのないレイヤーでは表示されない。

### 設定（`layers.json`）

| キー | 値 | 既定値 | 内容 |
|---|---|---|---|
| `show_battery` | `true` / `false` | `true` | ヒント窓にバッテリー残量を出すか |

- `true` か `false` 以外なら、警告を出して既定値に戻す。
- メニューに、オン／オフの項目「バッテリー残量」を足す（`MENU_ITEMS`）。
  - macOS は NP のメニュー、Windows はトレイのメニューに出る。
  - 置き場所は、ヒントの設定の並びの最後（「ヒントを出す画面」の下）。

## 構成

### `napepro_common.py`

- `MSG_BATTERY = 0xA7`、`BATTERY_REPORT = 0x30`、`LOW_BATTERY = 20`、`BATTERY_SAMPLES = 5`
- `parse_battery_report(report) -> Optional[int]`
  - `a7 30 <残量>` なら残量を返す。それ以外は `None`。
- `last_battery(reports) -> Optional[int]`
  - 続けて届いたレポートの中で、最後の残量。なければ `None`。
- `BatteryMeter`: 揺れをならす。
  - `add(percent)`
  - `reset()`
  - `value -> Optional[int]`: 直近 `BATTERY_SAMPLES` 回の中央値。
- `Config.show_battery: bool`
- `MENU_ITEMS` に `MenuToggle("show_battery", "バッテリー残量")` を足す。
- `HintGroup`
  - `set_battery(percent)`: 残量を覚え、各窓に `set_battery` で渡す。今と同じ値なら何もしない。
  - 新しく作る窓にも、覚えている残量を渡す。
- `battery_text(percent) -> str`: `"92%"` の形。
- `battery_low(percent) -> bool`: `percent <= LOW_BATTERY`。

### 窓（`napepro_hud_mac.py`、`napepro_hud_win.py`）

- `HintHUD.set_battery(percent)`: 残量を覚え、表示中なら描き直す。
  - アニメーションはやり直さない。
  - 窓の大きさは変えない。
- 各スタイルに、電池のアイコンと数字を描く処理を足す。
  - `show_battery` が `false` なら、幅も確保せず何も描かない。

### OS 側（`napepro_toast.py`、`napepro_toast_win.py`）

- HID のレポートを読むところで、レイヤーの状態と一緒に残量も取り出す。
  - 残量が届いたら、Controller に `battery` として渡す。
- Controller の動き:
  - `BatteryMeter` に足し、`HintGroup.set_battery(meter.value)` を呼ぶ。
  - 切断したら、`meter.reset()` してから `set_battery(None)` を呼ぶ。

### README

- 表示のしかた、`show_battery`、メニューの項目を書く。
- 値はデバイスが送ってくるおおよその残量で、30 秒〜数分おきに更新されることを書く。

## 変わらないこと

- トーストは変えない。
- `show_battery` を `false` にすれば、ヒント窓の見た目は従来と同じ。
- デバイスへの書き込みや問い合わせはしない。

## テスト

`tests/test_common.py` と `tests/test_menu.py` に追加する。

- `parse_battery_report`
  - `a7 30 5c` → 92
  - 種類の違うレポート（`a7 31 ...`、`a3 ...`）、101 以上、短いもの → `None`
- `last_battery`: 最後の値を返す。なければ `None`。
- `BatteryMeter`
  - 中央値を返す。
  - 5 回を超えたら古い値を捨てる。
  - 偶数個では、真ん中の2つの小さいほうを返す。
  - `reset` で `None` に戻る。
- `show_battery` の検証。
- メニューに `show_battery` の項目がある。
- `HintGroup.set_battery`
  - 窓に届く。
  - 同じ値なら届かない。
  - 新しく作った窓にも渡る。
- Controller
  - `battery` で窓に中央値が届く。
  - 切断で `None` が届く（macOS・Windows の両方）。
- `battery_text`、`battery_low`（20 は低い、21 は低くない）

GUI 側は、macOS で4つのスタイルを PNG に描き出し、目で確かめる（残量 92%、15%、不明）。実機の常駐アプリでも確かめる。Windows 版は実機では確認できない。
