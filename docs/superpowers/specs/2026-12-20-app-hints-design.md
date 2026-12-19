# アプリごとのヒント 設計

- 作成日: 2026-12-20
- 状態: 設計承認済み

## 目的

前面のアプリに合わせて、ヒント窓に出すヒントを切り替える。同じボタンでもアプリごとに使い方を変えている場合に、そのアプリでの割り当てを表示できるようにする。

## 背景

- いまのヒントは `hints` の1組だけで、どのアプリを使っていても同じ内容が出る。
- Launcher にアプリごとのプロファイル機能はない（未確認）。少なくともヒントの側で補える。
- 調べた結果:
  - macOS は、特別な許可なしで前面のアプリの bundle id（`com.adobe.Photoshop` など）と表示名が取れる。アプリが切り替わった通知も受け取れる。
  - Windows で取れるのは実行ファイル名（`Photoshop.exe` など）。

## 設定（`layers.json`）

```json
"apps": {
  "com.adobe.Photoshop": { "hints": { "0": [["M1", "ブラシ"]], "2": [] } },
  "Photoshop.exe":       { "hints": { "0": [["M1", "ブラシ"]] } }
}
```

| キー | 値 | 既定値 | 内容 |
|---|---|---|---|
| `apps` | アプリのキー → `{ "hints": { レイヤー番号: [[ボタン, 機能], ...] } }` | `{}` | アプリ用のヒント |

- **アプリのキーの照合**
  - 大文字と小文字は区別しない。末尾の `.exe` はあってもなくてもよい（`photoshop` でも `Photoshop.EXE` でも一致する）。
  - macOS: 前面のアプリの bundle id か表示名に一致するキーを使う。両方に一致するキーがあれば bundle id のほうを使う。
  - Windows: 前面のアプリの実行ファイル名に一致するキーを使う。
  - 両方の OS で使う場合は、同じ `apps` に両方のキーを書く。
- **ヒントの合わせ方**
  - 一致するアプリがあれば、そのアプリの `hints` に書いたレイヤーだけ、通常の `hints` を差し替える。書いていないレイヤーは通常の `hints` のまま。
  - アプリ用に空の配列 `[]` を書いたレイヤーは、そのアプリではヒントを出さない。
  - 一致するアプリがなければ、通常の `hints` をそのまま使う。
- アプリごとに変えられるのは `hints` だけ。名前・色・スタイルなどは変えない。
- **書き方の誤りは、警告を出して読み飛ばす。**
  - `apps` がオブジェクトでない。
  - アプリの値がオブジェクトでない。
  - `hints` 以外のキーがある。
  - `hints` の中身の誤り。通常の `hints` と同じ検証をかけるが、空の配列だけは受け付ける。

## 前面のアプリ

前面のアプリは `FrontApp(ids, name, ident)`（frozen dataclass、`napepro_common.py`）で表す。

- `ids`: 照合に使う識別子の並び。macOS は `(bundle id, 表示名)`、Windows は `(実行ファイル名,)`。取れなかった識別子は入れない。
- `name`: メニューに出す表示名。macOS は表示名、Windows は実行ファイル名。
- `ident`: メニューから写す識別子。macOS は bundle id（なければ表示名）、Windows は実行ファイル名。
- 前面のアプリが分からないときは `None`。そのときは通常の `hints` を使う。

### macOS

- 起動時に `NSWorkspace.sharedWorkspace().frontmostApplication()` で取る。
- その後は、`NSWorkspace` の通知センターで `NSWorkspaceDidActivateApplicationNotification` を受け取る。`userInfo` の `NSWorkspaceApplicationKey` から `bundleIdentifier()` と `localizedName()` を読む。定期的に確かめる必要はない。
- 自分のプロセス（`processIdentifier()` が `os.getpid()`）が前面になった通知は無視し、直前のアプリを保つ。
- メニューバーの NP を開いても前面のアプリは変わらない（メニューバーの項目は前面を奪わない）。

### Windows

- ポインタを確かめるのと同じ間隔（`HOVER_POLL`、0.1 秒）で調べる。
  - `GetForegroundWindow` → `GetClassNameW` → `GetWindowThreadProcessId` → `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` → `QueryFullProcessImageNameW` の順に呼び、実行ファイル名を取り出す。
- **次の場合は無視して、直前のアプリを保つ。** トレイのメニューを開くと前面が移るため。判定は `ignore_foreground(class_name, pid, own_pid)` に切り出し、テストする。
  - 前面の窓がない（`GetForegroundWindow` が 0）
  - 自分のプロセスの窓
  - タスクバー・トレイの窓（クラス名が `Shell_TrayWnd`、`Shell_SecondaryTrayWnd`、`NotifyIconOverflowWindow`、`TopLevelWindowForOverflowXamlIsland`）
- 実行ファイル名を取れなかったとき（管理者権限で動くアプリなど）は `None`（分からない）にする。
- ctypes の関数の型は、`screen_infos` と同じく初回だけ設定する。失敗したら一度だけ警告を出し、以後は `None` を返す。

## 構成

### `napepro_common.py`

- `Config.apps: dict`。正規化したアプリのキー（小文字にし、末尾の `.exe` を除く）から、`{レイヤー番号: 行のタプル}` への辞書。空の配列は空のタプルとして持つ。
- `FrontApp(ids, name, ident)`
- `hints_for_app(cfg, app) -> dict`
  - `app` が `None`、または一致するキーがなければ `cfg.hints` を返す。
  - 一致したら、`cfg.hints` の写しに、アプリ用のレイヤーを上書きして返す。空のタプルのレイヤーは取り除く。
  - `app.ids` を前から順に照合し、最初に一致したキーを使う（macOS では bundle id が先）。
- `front_app_label(app) -> str`: メニューの表示。
  - `None` なら `前面のアプリ: 不明`。
  - `name` と `ident` が違えば `前面のアプリ: {name}（{ident}）`、同じなら `前面のアプリ: {ident}`。
- `HintGroup`
  - `set_app(app)`: 前面のアプリを覚える。合わせたヒントが今と違うときだけ、各窓に `apply_config` で新しい設定を渡す。結果が同じなら何もしないので、アニメーションはやり直さない。
  - 窓に渡す設定は、`cfg` の `hints` を `hints_for_app(cfg, app)` に差し替えたもの（`dataclasses.replace`）。新しく作る窓、`apply_config` のどちらでもこれを使う。
  - 窓は、いま出しているレイヤーの表示とその他の設定が変わらないときは、渡された設定を覚えるだけで描き直さない（`same_hint_display`）。
  - `apply_config(cfg)` では、覚えているアプリで合わせ直す。

### macOS（`napepro_toast.py`）

- `AppActions` に `appActivated:` を足し、`NSWorkspace` の通知センターに登録する。前面のアプリから `FrontApp` を作り、`huds.set_app` を呼ぶ。
- メニューの先頭に「前面のアプリ」の項目を置き、その下に区切り線を引く。この項目は `MENU_ITEMS` に入れず、OS 側で足す。表示が前面のアプリに合わせて変わるため。
  - 表示は、メニューを開く直前（`menuNeedsUpdate:`）に `front_app_label` で付け直す。
  - 前面のアプリが分かれば選べる。選ぶと `ident` を `NSPasteboard` に写す。分からなければ選べない。

### Windows（`napepro_toast_win.py`、`napepro_hud_win.py`）

- 前面のアプリを取る `foreground_app()` と `ignore_foreground()` を `napepro_hud_win.py` に置く（`screen_infos` と同じく ctypes で OS に問い合わせる部分）。
- `poll_pointer` で、ポインタの確認と一緒に前面のアプリを確かめる。前のアプリと違えば、`huds.set_app(app)` を呼び、トレイの `update_menu()` を呼ぶ。
- トレイのメニューの先頭に「前面のアプリ」の項目を置き、その下に区切り線を引く。
  - 表示は、今のアプリを読む関数を pystray の `text` に渡す。
  - 選べるかどうかは `enabled` に関数を渡して決める。
  - 選んだときの処理はトレイのスレッドで動くので、キューに `("copy_app", None)` を入れる。Tk のスレッドで `root.clipboard_clear()` と `root.clipboard_append(ident)` を呼ぶ。

### README

- `apps` の書き方と、キーの照合のしかた（OS ごとの識別子、大文字小文字と `.exe`）、レイヤー単位で差し替えること、空の配列でヒントを消せることを書く。
- 識別子は、そのアプリを前面にした状態で NP のメニューの先頭を見れば分かること（選ぶとコピーできること）を書く。

## 変わらないこと

- `apps` を書かなければ、動きは従来と同じ。
- トースト（レイヤー名・DPI）はアプリによって変わらない。
- メニューからの設定変更（`MENU_ITEMS`）は `apps` を書き換えない。
- デバイスへの書き込みや問い合わせはしない。

## テスト

`tests/test_common.py` と `tests/test_menu.py` に追加する。

- `apps` の検証
  - 正しい形を読める。キーは正規化される。
  - 空の配列を受け付ける。
  - 書き方の誤りで警告を出して読み飛ばす（`apps` が配列、アプリの値が文字列、`hints` 以外のキー、行の形の誤り）。
  - 正規化したあとに同じキーになるもの（`Code` と `Code.exe` など）は、後に書いたほうを警告して読み飛ばす。正規化して空になるキー（`.exe` や空文字）も警告して読み飛ばす。
- `hints_for_app`
  - アプリ用のヒントがあるレイヤーだけを差し替える。
  - 空の配列のレイヤーを消す。
  - 一致しなければ通常の `hints` を使う。`None` でも通常の `hints` を使う。
  - 大文字小文字と `.exe` の有無に関係なく一致する。
  - bundle id と表示名の両方に一致するキーがあれば、bundle id を使う。
- `front_app_label`: `None`、名前と識別子が違う、同じ。
- `HintGroup.set_app`
  - 結果が変わるときだけ窓に `apply_config` が届き、そのヒントが合わせたものになっている。
  - `apps` にないアプリ同士の切り替えでは何も届かない。
  - 設定の読み直しでも、覚えているアプリで合わせ直す。
  - 新しく作られた窓にも、合わせた設定が渡る。
- Windows の `ignore_foreground`: 前面の窓がない、自分のプロセス、タスクバーのクラス、ふつうの窓。
- メニュー
  - macOS: 先頭の項目の表示が前面のアプリに合わせて変わる。分からないときは選べない。選ぶと写す処理が呼ばれる（写し先は差し替えてテストする）。
  - Windows: 偽の pystray で、先頭の項目の表示と `enabled`、選ぶとキューに `("copy_app", None)` が入ること。

GUI 側は、macOS の実機で、アプリを切り替えたときにヒントが変わることと、メニューの先頭の表示・コピーを確かめる。Windows 版は実機では確認できない。
