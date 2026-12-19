# DPI 切替トースト 設計

- 作成日: 2026-12-19
- 状態: 設計承認済み

## 目的

DPI ボタンで DPI を切り替えたときに、レイヤー切替と同じトーストで「DPI 4」のように今の段階を表示する。

## 前提（2026-12-19 の実測）

2.4GHz レシーバー（3434:d026）の Raw HID（usage page 0xFF60）を `napepro_sniff.py` で監視した結果。

```
a3 03 02 02 5a   ← レイヤー 2 へ切替
a3 03 02 03 5a   ← DPI ボタン 1回目
a3 03 02 04 5a   ← DPI ボタン 2回目
a3 03 02 00 5a   ← DPI ボタン 3回目
a3 01 02 02 5a   ← Base へ切替
a3 03 02 00 5a   ← レイヤー 2 へ切替
```

- DPI ボタンを押すと、レイヤーが変わらなくても a3 レポートがすぐに届く。
- DPI の段階は 4 バイト目（index 3）に入っている。README がこれまで `<dpi?>` としていた 3 バイト目（index 2）は 02 のまま変わらない。
- DPI の段階はレイヤーごとに別の値になる。Base は 02 のまま、レイヤー 2 で変えた値はレイヤー 2 に戻ると残っていた。
- 段階の値と実際の DPI 値の対応、段数は分からない（00〜04 を観測）。そのため表示は段階の番号だけにする。
- デバイスへの書き込みや問い合わせはしない方針を守る。すでに受け取っているレポートだけを使う。

## 仕様

- トーストの文字は `DPI {段階 + 1}`（4 バイト目が 03 なら「DPI 4」）。総数は分からないので出さない。
- 表示するのは、直前と同じレイヤーのまま DPI の段階だけが変わったとき。
  - レイヤーが変わったときは、従来どおりレイヤーのトーストだけを出す（レイヤーごとに DPI の値が違うため、ここで DPI のトーストも出すと切替のたびに出てしまう）。
  - 接続直後は、従来どおりレイヤー 0 にいるものとして扱い、直前の状態を「レイヤー 0、DPI 不明」から始める。そのため接続後に最初に届いた DPI の変化ではトーストを出さず、Base のまま DPI ボタンを押してもレイヤーのトーストは出ない。
  - 4 バイト目がない短いレポートでは DPI を扱わない。
- ヒント窓には影響しない。
- `layers.json` に `show_dpi`（真偽値、既定 `true`）を追加する。`false` なら DPI のトーストを出さない。真偽値以外は警告を出して既定値に戻す（`hint_blur` と同じ扱い）。

## 構成

### `napepro_common.py`

- `DeviceState`（frozen dataclass）: `layer: int`、`dpi: Optional[int]`（0 始まりの段階。レポートが短ければ None）
- `parse_state_report(report) -> Optional[DeviceState]`: a3 レポートを解析する。a3 でなければ None。
- `last_state(reports) -> Optional[DeviceState]`: 続けて届いたレポートの中で最後の a3 レポートの状態。既存の `last_layer()` を置き換える。
- `dpi_changed(prev, cur) -> bool`: 同じレイヤーで DPI の段階だけが変わったか。prev が None、またはどちらかの dpi が None なら False。
- `dpi_text(dpi) -> str`: `"DPI 4"` の形の文字列。
- `Config.show_dpi` と、その検証。
- 既存の `parse_layer_report()` と `last_layer()` は使われなくなるので削除し、テストも新しい関数に置き換える。

### `napepro_toast.py`（macOS）/ `napepro_toast_win.py`（Windows）

- `hid_loop` は直前の `DeviceState` を持ち、新しい状態と比べる。
  - レイヤーが変わった → 従来どおりレイヤーの通知（macOS は `ctl.on_layer`、Windows は `("layer", n)`）
  - `dpi_changed` が真 → DPI の通知（macOS は `ctl.on_dpi`、Windows は `("dpi", n)`）
- Controller に DPI の処理を足す。`cfg.show_dpi` が真ならトーストに `dpi_text()` を出す。

### README

- レポートの説明を実測に合わせる（DPI は 4 バイト目で、レイヤーごとに別の値）。
- 設定項目に `show_dpi` を追加する。
- 同梱の `layers.json` に `"show_dpi": true` を追加する。

## テスト

`tests/test_common.py` に追加する。

- `parse_state_report`: レイヤーと DPI を取り出す、短いレポートでは dpi が None、a3 以外は None
- `last_state`: a3 以外のレポートを無視し、最後の a3 を使う
- `dpi_changed`: 同じレイヤーで DPI が変わったときだけ真。レイヤーが変わったとき、prev が None、dpi が None のときは偽
- `dpi_text`
- `show_dpi` の既定値と、真偽値以外を書いたときの警告

GUI 側は、macOS で実機の DPI ボタンを押してトーストが出ることを確認する。Windows 版は実機では確認できない。
