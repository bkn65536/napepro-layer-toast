# napepro-layer-toast

**Shows which layer your Keychron Nape Pro is on, as a small on-screen toast.**
The Nape Pro pushes layer-change events over Raw HID (usage page 0xFF60); this tool listens to them and pops a HUD-style overlay that fades out after a second. Read-only — it never writes to the device. macOS and Windows, Python. Wired / 2.4 GHz only (no Raw HID over Bluetooth in current firmware).

---

Keychron Nape Pro のレイヤーが切り替わったとき、画面下中央に「Layer 2  Nav」のようなトーストを1秒ほど表示して自動で消す常駐ツールです。

![toast](docs/toast.png)

## 仕組み

Nape Pro は Raw HID（usage page `0xFF60`）でレイヤー変更を**自発的に**通知しています（Keychron Launcher の「アクティブレイヤー」表示が追従するのはこれを読んでいるため）。レポートの形は次の通りで、2バイト目がレイヤー番号（1始まり）です。

```
a3 <layer+1> <dpi?> <?> 00 ...     例: a3 03 02 02 → Layer 2
```

内部番号 9 / 10 はボールジェスチャー / ボールスクロールの長押し中に使われるレイヤーです。
このプロトコルは Launcher の通信を観察して推測したもので、公式仕様ではありません。本ツールはデバイスへの書き込みを一切行いません。

## 対応環境

| | macOS | Windows |
|---|---|---|
| スクリプト | `napepro_toast.py` | `napepro_toast_win.py` |
| 依存 | `brew install hidapi`, `pip install pyobjc-framework-Cocoa` | `pip install hidapi` |
| 接続 | USB / 2.4GHz ドングル | USB / 2.4GHz ドングル |

Bluetooth 接続では Raw HID インターフェースが公開されていないため動作しません（FW 側の対応待ち）。

動作確認: Nape Pro FW 1.3.x / Keychron Launcher 1.4.8 / macOS (Apple Silicon)、2026-09。FW 更新で仕様が変わる可能性があります。

## macOS

```bash
brew install hidapi
pip3 install pyobjc-framework-Cocoa      # Homebrew python は --break-system-packages
python3 napepro_toast.py
```

メニューバーに「NP」が出れば起動中。終了はそこから Quit。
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

## Windows

```powershell
pip install hidapi                    # 必須（DLL 同梱）
pip install pystray pillow            # 任意: タスクトレイに終了メニューを出す
python napepro_toast_win.py --debug   # 動作確認（受信レポートを表示）
pythonw napepro_toast_win.py          # 常駐（コンソールなし）
```

管理者権限は不要です。自動起動は `Win+R` → `shell:startup` に `pythonw.exe C:\path\to\napepro_toast_win.py` のショートカットを置いてください。

## 設定 (`layers.json`)

```json
{
  "names": { "0": "Base", "1": "Nav", "8": "Gesture", "9": "Scroll" },
  "show_gesture_scroll": true,
  "duration": 1.0
}
```

- `names`: レイヤー番号 → 表示名。空なら番号のみ表示
- `show_gesture_scroll`: ボールスクロール / ジェスチャーの長押し時にも表示するか
- `duration`: 表示秒数（`--duration` で上書き可）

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

## License

MIT
