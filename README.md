# napepro-layer-toast

**Shows which layer your Keychron Nape Pro is on, as a small on-screen toast.**
The Nape Pro pushes layer-change events over Raw HID (usage page 0xFF60); this tool listens to them and pops a HUD-style overlay that fades out after a second. It can also keep a thin, game-style control hint (which button does what on the current layer) in a corner of the screen, in four switchable styles. Read-only — it never writes to the device. macOS and Windows, Python. Wired / 2.4 GHz only (no Raw HID over Bluetooth in current firmware).

---

Keychron Nape Pro のレイヤーが切り替わったとき、画面下中央に「Layer 2  Nav」のようなトーストを1秒ほど表示して自動で消す常駐ツールです。

あわせて、アクションゲームの操作ガイドのように「今のレイヤーでどのボタンが何をするか」を画面の隅に薄く出し続けることもできます（[操作ヒント表示](#操作ヒント表示)）。

![操作ヒントの4スタイル](docs/hints.png)

左から `tactical` / `sumi` / `cyber` / `plain`。macOS 版の描画結果です。

## 仕組み

Nape Pro は Raw HID（usage page `0xFF60`）でレイヤー変更を**自発的に**通知しています（Keychron Launcher の「アクティブレイヤー」表示が追従するのはこれを読んでいるため）。レポートの形は次の通りで、2バイト目がレイヤー番号（1始まり）、4バイト目が DPI の段階（0始まり）です。

```
a3 <layer+1> 02 <dpi> ...     例: a3 03 02 02 → Layer 2、DPI 3 と表示
```

DPI ボタンを押すと、レイヤーが変わらなくてもこのレポートが届きます。DPI の段階はレイヤーごとに別の値を持ちます。段階と実際の DPI 値の対応は分かっていません。

内部番号 9 / 10 はボールジェスチャー / ボールスクロールの長押し中に使われるレイヤーです。
このプロトコルは Launcher の通信を観察して推測したもので、公式仕様ではありません。本ツールはデバイスへの書き込みを一切行いません。

## 対応環境

| | macOS | Windows |
|---|---|---|
| スクリプト | `napepro_toast.py` | `napepro_toast_win.py` |
| 同じフォルダに置くファイル | `napepro_common.py`, `napepro_hud_mac.py`, `layers.json` | `napepro_common.py`, `napepro_hud_win.py`, `layers.json` |
| 依存 | `brew install hidapi`, `pip install pyobjc-framework-Cocoa` | `pip install hidapi` |
| 接続 | USB / 2.4GHz ドングル | USB / 2.4GHz ドングル |

Bluetooth 接続では Raw HID インターフェースが公開されていないため動作しません（FW 側の対応待ち）。

接続先は製品名で見分けています。USB 接続では Nape Pro 本体、2.4GHz ではレシーバー（製品名は「Keychron Link-KM」で、Nape Pro の名前は出ません）の Raw HID インターフェースを開きます。両方つながっているときは本体を優先します。

動作確認: Nape Pro FW 1.3.x / Keychron Launcher 1.4.8 / macOS (Apple Silicon)、2026-09。FW 更新で仕様が変わる可能性があります。

## macOS

```bash
brew install hidapi
pip3 install pyobjc-framework-Cocoa      # Homebrew python は --break-system-packages
python3 napepro_toast.py
```

メニューバーに「NP」が出れば起動中。NP のメニューから設定を切り替えられ（下の「メニューからの切り替え」）、終了もそこから Quit。
デバイスをつながずに見た目だけ確認したいときは `python3 napepro_toast.py --demo`（ヒントを書いたレイヤーを 2.5 秒ごとに順に切り替えます。hidapi も不要です）。
デバイスが開けない場合は システム設定 > プライバシーとセキュリティ > 入力監視 でターミナルを許可してください。

### ログイン時に自動起動

`~/Library/LaunchAgents/napepro-toast.plist`（`python3` と `.py` のパスは絶対パスに置き換え）:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>napepro-toast</string>
  <key>ProgramArguments</key><array>
    <string>/opt/homebrew/bin/python3</string>
    <string>/path/to/napepro-layer-toast/napepro_toast.py</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/tmp/napepro-toast.log</string>
  <key>StandardErrorPath</key><string>/tmp/napepro-toast.log</string>
</dict></plist>
```

```bash
launchctl load ~/Library/LaunchAgents/napepro-toast.plist
```

スクリプトを更新したときは、常駐しているプロセスを再起動してください（動いているプロセスは古いコードのままです）。`layers.json` の変更だけなら再起動は要りません。

```bash
launchctl kickstart -k gui/$(id -u)/napepro-toast
```

## Windows

```powershell
pip install hidapi                    # 必須（DLL 同梱）
pip install pystray pillow            # 任意: タスクトレイに設定の切り替えと終了のメニューを出す
python napepro_toast_win.py --debug   # 動作確認（受信レポートを表示）
pythonw napepro_toast_win.py          # 常駐（コンソールなし）
python napepro_toast_win.py --demo    # デバイスなしで見た目だけ確認
```

管理者権限は不要です。自動起動は `Win+R` → `shell:startup` に `pythonw.exe C:\path\to\napepro_toast_win.py` のショートカットを置いてください。

## 設定 (`layers.json`)

```json
{
  "names": { "0": "Base", "1": "Nav", "8": "Gesture", "9": "Scroll" },
  "show_gesture_scroll": true,
  "duration": 1.0,
  "show_dpi": true,
  "toast_display": "main",
  "hints": {
    "0": [["M1", "左クリック"], ["M2", "右クリック"]],
    "1": [["M1", "コピー"], ["M2", "ペースト"]]
  },
  "show_hints": true,
  "show_battery": true,
  "hint_style": "tactical",
  "hint_opacity": 0.6,
  "hint_blur": true,
  "hint_hover_opacity": 0.15,
  "hint_position": "bottom-right",
  "hint_display": "main",
  "colors": { "1": "#F2B13E" }
}
```

トースト:

- `names`: レイヤー番号 → 表示名。空なら番号のみ表示
- `show_gesture_scroll`: ボールスクロール / ジェスチャーの長押し時にもトーストを表示するか
- `duration`: 表示秒数（`--duration` で上書き可）。上限は 60 秒で、それより大きい値は 60 秒に丸めます
- `show_dpi`: DPI ボタンで DPI を切り替えたときに「DPI 3」のようなトーストを表示するか。数字は DPI の段階で、実際の DPI 値ではありません
- `toast_display`: トーストを出す画面。`main`（既定。macOS はメニューバーのある画面、Windows はプライマリモニター） / `pointer`（出すときにポインタがある画面） / `all`（全部の画面）

操作ヒント:

- `hints`: レイヤー番号 → `[ボタン表記, 機能]` の配列。書いた順に上から並びます。書いていないレイヤーでは何も表示しません
- `show_hints`: ヒントを表示するか（既定 `true`）。`false` のあいだはヒントを隠し、トーストだけを出します
- `show_battery`: ヒント窓の見出しの右端に、バッテリー残量を表示するか（既定 `true`。下の「バッテリー残量」）
- `hint_style`: 見た目。`tactical`（既定） / `sumi` / `cyber` / `plain`
- `hint_opacity`: 背景の濃さ。`0.2`〜`1.0`（既定 `0.6`）
- `hint_blur`: 背景をぼかすか（既定 `true`、macOS のみ有効）
- `hint_hover_opacity`: ポインタを重ねているあいだの濃さ。通常時に対する割合で、`0`〜`1`（既定 `0.15`）。`0` で完全に消え、`1` で薄くしません
- `hint_position`: 表示位置。`bottom-right`（既定） / `top-right`
- `hint_display`: ヒントを出す画面。`main`（既定） / `pointer`（レイヤーを切り替えたとき、または設定を再読み込みしたときにポインタがある画面） / `follow`（ポインタのある画面。ポインタが別の画面へ移ると、ヒントも移る） / `all`（全部の画面に1枚ずつ）
- `colors`: レイヤー番号 → `#RRGGBB`。レイヤーごとの色。省略すると番号ごとに決まった色が付きます
- `apps`: アプリの識別子 → `{ "hints": { ... } }`。そのアプリが前面にあるあいだだけ使うヒント（下の「アプリごとのヒント」）

`layers.json` は起動中も1秒ごとに確認していて、保存すると再起動なしで反映されます。JSON が壊れているあいだは直前の設定のまま動き続けます。書き方の誤った値は既定値に置き換え（`hint_opacity`・`hint_hover_opacity`・`duration` は範囲内に丸め）、コンソールに警告を出します。

Windows 版は高 DPI に対応していないため、`toast_display` / `hint_display` で複数のモニターを使うとき、拡大率がモニターごとに違う環境では位置がずれることがあります。

### メニューからの切り替え

メニューバー（macOS）／タスクトレイ（Windows）の NP から、次の設定を切り替えられます。

- ヒントを表示（`show_hints`）
- スタイル（`hint_style`）、表示位置（`hint_position`）、ヒントを出す画面（`hint_display`）、バッテリー残量（`show_battery`）
- トーストを出す画面（`toast_display`）、DPI のトースト（`show_dpi`）、ジェスチャー・スクロールのトースト（`show_gesture_scroll`）

選んだ値は `layers.json` に保存されます。書き換えるのはそのキーの値の部分だけで、ほかの行（`hints` の並びや空白）はそのまま残ります。キーが書かれていなければ末尾に足します。（そのとき直前の行の末尾にカンマが付きます）既に選ばれている値をもう一度選んだときは、ファイルを書き換えません。`layers.json` の JSON が壊れているあいだは保存せず、コンソールに警告を出します。

### アプリごとのヒント

`apps` に書いたアプリが前面にあるあいだ、そのアプリ用のヒントを出します。

```json
"apps": {
  "com.adobe.Photoshop": { "hints": { "0": [["M1", "ブラシ"]], "2": [] } },
  "Photoshop.exe":       { "hints": { "0": [["M1", "ブラシ"]] } }
}
```

- キーはアプリの識別子です。macOS は bundle id（`com.adobe.Photoshop` など）か表示名、Windows は実行ファイル名（`Photoshop.exe` など）。両方の OS で使うときは、同じ `apps` に両方のキーを書きます
- 大文字と小文字は区別しません。末尾の `.exe` はあってもなくてもかまいません
- macOS で bundle id と表示名の両方に一致するキーがあれば、bundle id のほうを使います
- アプリ用に書いたレイヤーだけ、通常の `hints` を差し替えます。書いていないレイヤーは通常の `hints` のままです
- 空の配列 `[]` を書いたレイヤーは、そのアプリではヒントを出しません
- アプリごとに変えられるのはヒントだけです。名前・色・スタイルやトーストは変わりません

識別子は、そのアプリを前面にした状態で NP のメニューを開くと、先頭に「前面のアプリ: …」として出ます。選ぶとその識別子がクリップボードにコピーされるので、`apps` のキーに貼り付けてください。Windows では、実行ファイル名を取れないアプリは「不明」になり、通常の `hints` を使います。また、ストアアプリ（電卓や設定など）はどれも実行ファイル名が `ApplicationFrameHost.exe` になるため、区別できません。

### バッテリー残量

ヒント窓の見出しの右端に、電池のアイコンと残量（`92%` など）を表示します。sumi では、右側の短冊の下に出ます。

- 値は、デバイスが自分から送ってくるおおよその残量です。30 秒〜数分おきに届きます。充電の目安になるよう、直近 5 回の最小値を表示します（揺れで高めに出ないように）
- 接続した直後は、最初の値が届くまで表示されません。USB 接続では表示されないことがあります
- 残量が 20% 以下になると赤で表示します
- ヒント窓の中に出すので、ヒントのないレイヤーでは表示されません
- `show_battery` を `false` にすると表示しません（メニューの「バッテリー残量」でも切り替えられます）

## 操作ヒント表示

`hints` を書いたレイヤーにいるあいだ、画面の隅に操作ヒントを出し続けます。ヒントのないレイヤーに移ると消えます。

- ヒントの内容は `layers.json` に手で書きます。デバイスのキーマップを読み取っているわけではないので、Launcher で割り当てを変えたら `hints` も書き換えてください。同梱の `layers.json` に入っている `hints` は作者のキーマップに合わせた実例なので、自分の割り当てに書き換えて使ってください
- ボタンの色はレイヤーごとに変わります。色を見れば今どのレイヤーにいるか分かります
- 窓はクリックを素通しするので、下にあるアプリの操作を邪魔しません
- ポインタを重ねているあいだは窓が薄くなります。下に隠れた内容を見ながら、そのままクリックやスクロールができます（濃さは `hint_hover_opacity`）
- デバイスはレイヤーが変わったときしか通知しないため、接続した直後はレイヤー 0 にいるものとして表示します
- macOS で「視差効果を減らす」を有効にしていると、切り替え時のアニメーションを省きます

スタイルは4種類あります。

| `hint_style` | 見た目 |
|---|---|
| `tactical` | 斜めに傾けた大きなレイヤー番号と、角を落としたボタン。画面の右端に張り付く |
| `sumi` | 和風。大字（壱・弐…）の入った縦の旗と、丸囲みのボタン、明朝体 |
| `cyber` | 光る枠線と、枠だけのボタン |
| `plain` | 角丸のパネルに並べただけの、いちばん控えめな見た目 |

Windows 版も4スタイルに対応していますが、tkinter で描いた簡易版です（ぼかし・グラデーション・発光はなく、単色で近い形にしています。ポインタを重ねたときも、フェードせずにすぐ薄くなります）。Windows 版のヒント表示は実機では未確認です。

## 表示されないとき

- スクリプトを更新したあと、常駐プロセスを再起動したか（上記の `launchctl kickstart`）
- ログ（上の plist の例では `/tmp/napepro-toast.log`）に `+ 接続しました: …` が出ているか。`! Nape Pro が見つかりません` のままなら、USB か 2.4GHz レシーバーで接続されているかを確認してください。Bluetooth 接続では動きません
- 操作ヒントは `hints` を書いたレイヤーでしか出ません。`python3 napepro_toast.py --demo` で表示されるなら、設定ではなく接続側の問題です
- `python3 napepro_sniff.py --list` で `usage_page=ff60` のインターフェースが見えているか

## 解析用ツール

`napepro_sniff.py`（macOS）は Raw HID レポートをそのままダンプします。FW 更新で表示が動かなくなったときの調査に使ってください。

```bash
python3 napepro_sniff.py --list   # HID インターフェース一覧
python3 napepro_sniff.py          # レポートを監視（変化したバイトを [xx] で強調）
```

## 既知の制限

- Bluetooth 非対応（上記）
- Keychron Launcher を開いている間は両方が同じチャンネルを読むため、取りこぼす場合があります
- Windows 版は Toast の角が丸くありません（tkinter の制約）
- Windows 版の操作ヒントは簡易表示で、実機では未確認です。排他フルスクリーンのゲームの上には表示されません（ボーダーレスウィンドウなら表示される見込みです）
- 操作ヒントは `layers.json` に書いた内容を出すだけで、実際のキーマップやボタンの押下とは連動しません

## License

MIT
