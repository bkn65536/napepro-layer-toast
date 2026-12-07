# 操作ヒント表示（ヒントオーバーレイ）設計

- 作成日: 2026-12-07
- 状態: 設計承認済み
- 見た目の基準: `docs/mockups/hint-overlay.html`（4スタイルを切り替えて確認できるモック）

## 目的

アクションゲームの操作ガイドのように、今いるレイヤーのボタン割り当てを画面の手前に薄く表示し続ける。
既存のトースト（レイヤー切替時に1秒表示）はそのまま残し、ヒント表示を追加する。

## 前提と制約

- デバイスから届くのはレイヤー番号だけで、ボタンの割り当て内容は分からない。割り当ては `layers.json` に手書きする。
- 本ツールはデバイスへ書き込まない。現在レイヤーの問い合わせもしない。
- ボタンの押下は検知できない。押下に反応する演出は行わない。
- macOS 版は AppKit 標準の描画だけで実装し、依存を増やさない（`pyobjc-framework-Quartz` は使わない）。
- Windows 版は tkinter のまま、色面と直線だけの簡易再現とする。開発環境（macOS）では起動確認ができない。

## 設定（`layers.json`）

既存キー（`names` / `show_gesture_scroll` / `duration`）は互換を保つ。`hints` がなければ従来と同じ動作になる。

```json
{
  "names": { "0": "Base", "1": "Nav", "9": "Scroll" },
  "hints": {
    "0": [["M1", "左クリック"], ["M2", "右クリック"]],
    "1": [["M1", "コピー"], ["M2", "ペースト"]]
  },
  "hint_style": "tactical",
  "hint_opacity": 0.6,
  "hint_blur": true,
  "hint_position": "bottom-right",
  "colors": { "1": "#F2B13E" }
}
```

| キー | 型 | 既定値 | 内容 |
|---|---|---|---|
| `hints` | レイヤー番号 → `[ボタン表記, 機能]` の配列 | なし | 書いた順に上から表示する。定義のないレイヤーでは何も表示しない |
| `hint_style` | 文字列 | `tactical` | `tactical` / `sumi` / `cyber` / `plain` |
| `hint_opacity` | 数値 | `0.6` | 背景の不透明度。0.2〜1.0 に丸める |
| `hint_blur` | 真偽値 | `true` | 背景をぼかす（macOS のみ有効） |
| `hint_position` | 文字列 | `bottom-right` | `bottom-right` / `top-right` |
| `colors` | レイヤー番号 → `#RRGGBB` | 自動割当 | レイヤーの色。省略時は既定パレットから番号で決まる |

既定パレット（レイヤー番号の下1桁で決まる）:

| 番号 | 色 | 番号 | 色 |
|---|---|---|---|
| 0 | `#E9E4D8` | 5 | `#F29BC1` |
| 1 | `#F2B13E` | 6 | `#6EC3F0` |
| 2 | `#9DB7E8` | 7 | `#C3A6F2` |
| 3 | `#F08A6E` | 8 | `#E8D35A` |
| 4 | `#A8D672` | 9 | `#62C6B5` |

### 検証と再読込

- 不正な値は既定値に戻し、警告を標準出力に出す（不明なスタイル名、範囲外の不透明度、不正な色表記など）。
- `hints` の各行が「文字列2つの配列」でなければ、その行だけ読み飛ばして警告する。
- 設定ファイルの更新時刻を1秒ごとに確認し、変わっていれば再読込して表示に即反映する。
- 再読込時に JSON が壊れていた場合は、直前の設定を使い続けて警告する。

## 動作

1. レイヤー通知を受けると、既存トーストを表示し（従来どおり）、ヒント窓をそのレイヤーの内容に更新する。
2. そのレイヤーに `hints` がなければヒント窓を消す。
3. デバイス接続直後はレイヤー 0 と仮定してヒント窓を出す。デバイスは変更時しか通知しないため。
4. デバイスが切断されたらヒント窓を消す。
5. 表示内容が変わるときは短いフェードで入れ替え、行を右から順に滑り込ませる。OS の「視差効果を減らす」が有効なら滑り込みを省く。
6. ヒント窓はクリックを透過し、フォーカスを奪わず、すべてのスペースとフルスクリーンの上に出る（既存トーストと同じ性質）。

`show_gesture_scroll` は従来どおりトーストだけに効く。ヒント窓は `hints` の定義だけで表示を決める。

## スタイル

共通の規則: キーの色はレイヤーの色。行は「ボタン表記 + 機能名」。

| スタイル | 構成 |
|---|---|
| `tactical` | 箱なし。画面右端から左へ溶ける暗い帯。全体を斜めに傾ける。大きいレイヤー番号（2桁）と大文字のレイヤー名、下線。キーは左上の角を落とした色面。右端にレイヤー色の縦線 |
| `sumi` | 右端から左へ溶ける暗い帯。上下に金（`#C8A45A`）の細線。右にレイヤー色の短冊（縦書き、番号は大字: 零壱弐参肆伍陸漆捌玖）。キーはレイヤー色の輪。明朝体 |
| `cyber` | 左上と右下の角を落とした枠。枠線はレイヤー色で発光。左上にレイヤー色のタグ（番号 + 大文字のレイヤー名）。キーは枠線のみ |
| `plain` | 角丸の暗い箱。上にレイヤー名。キーは角丸の色面 |

書体（macOS / Windows）:

- 英数の刻印・番号: `DIN Condensed` / `Bahnschrift Condensed`（`plain` は `DIN Alternate` / `Bahnschrift`）
- 機能名: `Hiragino Sans` / `Yu Gothic UI`
- `sumi`: `Hiragino Mincho ProN` / `Yu Mincho`
- 書体が見つからない場合はシステム標準の書体で代替する。

## 構成

| ファイル | 役割 | 依存 |
|---|---|---|
| `napepro_common.py` | 設定の読込・検証・再読込、色の割当、表示データの生成、レポート解析、定数 | 標準ライブラリのみ |
| `napepro_hud_mac.py` | macOS のヒント窓と4スタイルの描画 | AppKit, `napepro_common` |
| `napepro_hud_win.py` | Windows のヒント窓と4スタイルの簡易描画 | tkinter, `napepro_common` |
| `napepro_toast.py` | macOS の起動スクリプト。HID 受信、既存トースト、ヒント窓の組込み、`--demo` | 上記 |
| `napepro_toast_win.py` | Windows の起動スクリプト。同上 | 上記 |
| `tests/test_common.py` | `napepro_common` の単体テスト（`unittest`） | 標準ライブラリのみ |

起動スクリプトの名前と起動方法は変えない。

### `napepro_common` の公開インターフェース

- `parse_config(raw: dict) -> Config`: 辞書を検証して設定にする。警告は `Config.warnings` に入る。
- `load_config(path) -> Config`: ファイルを読む。存在しなければ既定値。JSON が不正なら `ConfigError`。
- `ConfigWatcher(path)`: `poll()` が、更新があれば新しい `Config`、なければ `None` を返す。壊れた JSON は警告して `None`。
- `hint_view(cfg, layer) -> HintView | None`: 表示データ（番号、大字、レイヤー名、色、行）。`hints` がなければ `None`。
- `toast_text(cfg, layer) -> str`: トーストの文字列（従来と同じ書式）。
- `parse_layer_report(report: bytes) -> int | None`: レポートからレイヤー番号を取り出す。

### ヒント窓の公開インターフェース（両 OS 共通の形）

- `apply_config(cfg)`: 設定を差し替えて再描画する。
- `set_layer(layer)`: 表示レイヤーを切り替える。`None` で非表示。

## 描画方針

### macOS

- 透過の `NSPanel` に独自の `NSView` を載せ、`drawRect_` で描く（`NSBezierPath` / `NSGradient` / `NSAffineTransform` / `NSShadow` / `NSAttributedString`）。
- ぼかしは `NSVisualEffectView` を背面に置き、形に合わせた `maskImage` を当てる。
- 滑り込みはタイマーで進行度を進めて再描画する。
- 表示先は `NSScreen.mainScreen()` の `visibleFrame`。更新のたびに位置を取り直す。

### Windows（簡易）

- `Toplevel` + `Canvas` で描く。帯は単色、発光なし、ぼかしなし、文字の傾きなし。
- 角を落とした形や短冊は `Canvas` の多角形で描く。
- 窓全体の透明度を `hint_opacity` に合わせる（文字も同じだけ薄くなる）。

## 検証

- `napepro_common`: 単体テスト。既定値、不正値の扱い、色の割当、表示データ、レポート解析、再読込。
- macOS: `--demo` でデバイスなしにレイヤーを順に切り替え、実際に起動して見た目をモックと見比べる。
- Windows: 構文チェックのみ。README に「スタイルは簡易版で、実機では未検証」と明記する。

## 対象外

- メニューバーからのスタイル切替（ファイルの編集と即時反映で足りる）
- 画面左側への配置
- ボタン押下に反応する演出
- Windows での完全再現（描画ライブラリの変更が必要）

## ドキュメント

- README に新しい設定キー、4スタイル、`--demo` を追記する。
- README が参照している `docs/toast.png` はリポジトリに存在しない。作業環境では画面収録の権限がなく実機のスクリーンショットを撮れなかったため、macOS 版の描画コードで書き出した4スタイルの画像（`docs/hints.png`）に差し替えた。
