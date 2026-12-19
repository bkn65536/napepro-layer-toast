# メニューからの設定変更 設計

- 作成日: 2026-12-20
- 状態: 設計承認済み

## 目的

メニューバー（macOS）とタスクトレイ（Windows）のメニューから、よく切り替える設定を変えられるようにする。メニューでの変更は `layers.json` に保存し、次に起動したときもその設定のままにする。

## 背景

- いまのメニューは Quit だけで、設定を変えるには `layers.json` を手で書き換えるしかない。
- 画面共有中やゲーム中にヒントを一時的に消したい、スタイルや表示先を試しに切り替えたい、といった場面がある。
- 設定ファイルを1秒ごとに確かめて読み直す仕組み（`ConfigWatcher`）はすでにある。メニューからファイルを書き換えれば、その仕組みで反映できる。

## メニューの構成（両 OS 共通）

```
NP
├ ヒントを表示                         ✓   show_hints
├ スタイル            ▸ tactical / sumi / cyber / plain        hint_style
├ 表示位置            ▸ 右下 / 右上                              hint_position
├ ヒントを出す画面    ▸ メイン / ポインタのある画面 / ポインタに追従 / 全部の画面   hint_display
├ ─────
├ トーストを出す画面  ▸ メイン / ポインタのある画面 / 全部の画面                 toast_display
├ DPI のトースト                       ✓   show_dpi
├ ジェスチャー・スクロールのトースト   ✓   show_gesture_scroll
├ ─────
└ Quit
```

- オン／オフの項目はチェック付き、選択肢の項目はサブメニューで、今の値にチェックを付ける。
- 表示位置の値は `右下` = `bottom-right`、`右上` = `top-right`。画面の値は `メイン` = `main`、`ポインタのある画面` = `pointer`、`ポインタに追従` = `follow`、`全部の画面` = `all`。
- Quit の表示名は今のまま（macOS は `Quit Nape Pro Toast`、Windows は `Quit`）。
- 表示秒数（`duration`）や色、名前、ヒントの中身はメニューに載せない。

## 新しい設定 `show_hints`

| キー | 値 | 既定値 | 内容 |
|---|---|---|---|
| `show_hints` | `true` / `false` | `true` | ヒント窓を表示するか |

- `false` のあいだは、ヒント窓を全部隠す。トーストはそのまま出る。`true` に戻すと、今のレイヤーのヒントがまた出る。
- 真偽値以外を書いたときは、警告を出して `true` に戻す（`show_dpi` などと同じ扱い）。

## 保存のしかた

方針: ファイル全体を書き出し直さず、**変えたキーの値の部分だけ**を書き換える。`hints` の行の並びや改行、手で入れた空白をそのまま残すため。

### `replace_top_level_value(text, key, value) -> str`（`napepro_common.py`）

ファイルの中身の文字列を受け取り、最上位の `key` の値を `value` に変えた文字列を返す純粋関数。

- `value` は `json.dumps(value, ensure_ascii=False)` で書く（`"sumi"`、`true` など）。
- 元の文字列は JSON として読めなければ `ConfigError`。最上位がオブジェクトでなくても `ConfigError`。
- キーがあるとき: `"key"` に `:` と値（文字列・数値・`true` / `false` / `null`）が続く箇所を探し、値の部分だけを差し替える。候補が複数あれば、差し替えたあとの検証に通るものを使う。
- キーがないとき: 最後の `}` の前に足す。字下げは、ほかのキーの行の字下げに合わせる（見つからなければ空白2つ）。中身が空の `{}` なら、`{` の直後に1行で足す。
- 検証: 差し替えた文字列を JSON として読み直し、「元の内容に、`key` を `value` にした変更だけが入ったもの」と等しいことを確かめる。等しくなければ `ConfigError`（`hints` の中の文字列を誤って書き換えた、などを防ぐ）。

### `save_config_value(path, key, value)`（`napepro_common.py`）

- 先に `os.path.realpath` でパスを解決する（`layers.json` がシンボリックリンクでも、リンクを残してリンク先を書き換える）。
- ファイルを読み、`replace_top_level_value` で書き換え、同じフォルダーの一時ファイルに書いてから `os.replace` で置き換える。書きかけのファイルを読み直しに拾われないようにするため。書き込みの途中でどんな例外が起きても、一時ファイルは消す。
- 書き換えても中身が変わらないとき（今選ばれている値をもう一度選んだとき）は、ファイルに書かずに戻る。読み直しでヒントのアニメーションがやり直されるのを防ぐため。
- 既存のファイルは元の権限を引き継ぐ。新しく作るファイルは、一時ファイルの既定（0600）ではなく、umask に従った権限（`0o666 & ~umask`）にする。
- ファイルがないときは、`{"key": value}` だけのファイルを作る（字下げは空白2つ、末尾に改行）。
- 今のファイルが JSON として壊れている、または読めない・書けないときは、ファイルに触れずに `ConfigError` を出す。

### 保存したあと

- Controller に `set_value(key, value)` を足す。`save_config_value` で保存し、成功したら1秒待たずにその場で読み直して反映する。macOS は `_reload_config()` を呼ぶ（`poll_config()` は自分で次回の予約をするため、直接呼ぶと予約が重なる）。Windows は `poll_config()` を呼ぶ。
- 保存できなかったときは、コンソールに `! メニューの変更を保存できません: <理由>` と出し、設定は変えない。
- メニューのチェック表示は、いま反映されている設定（`ctl.cfg`）から作る。手で `layers.json` を書き換えたときも、読み直した設定に合わせて表示が変わる。

## 構成

### `napepro_common.py`

- メニューの定義を1か所に置き、両 OS がこれを元にメニューを作る。
  - `MenuToggle(key, label)`、`MenuChoice(key, label, options)`（`options` は `(値, 表示名)` の並び）。どちらも frozen dataclass。
  - `MENU_ITEMS`: 上の構成の順に並べたタプル。区切り線は `None`。Quit は含めない（OS 側で足す）。
  - `key` は `Config` の属性名と `layers.json` のキーに一致させる。今の値は `getattr(cfg, key)` で取る。
- `Config.show_hints: bool` と、その検証。
- `replace_top_level_value`、`save_config_value`。
- `HintGroup` は、`cfg.show_hints` が `false` のあいだ、各窓に `set_layer(None)` を渡す（覚えておくレイヤーは変えない）。`apply_config` で `true` に戻ったら、覚えているレイヤーを渡し直す。

### macOS（`napepro_toast.py`）

- `MENU_ITEMS` から `NSMenu` を作る。選択肢はサブメニューにする。各項目の `tag` に `actions.menu_entries` の添字を入れ、そこからキーと値を引く（`representedObject` は使わない）。行き先は `AppActions.menuSelect:` にする。
  - オン／オフの項目は、選ぶと今の値を反転した値を保存する。
- `AppActions` に Controller を持たせる。`menuSelect:` はメインスレッドで呼ばれるので、そのまま `ctl.set_value(key, value)` を呼ぶ。
- チェック表示は、メニューを開く直前に付け直す。上のメニューの delegate を `AppActions` にし、`menuNeedsUpdate:` で、サブメニューを含む全項目の `state` を `ctl.cfg` から設定する。

### Windows（`napepro_toast_win.py`）

- `setup_tray` で、`MENU_ITEMS` から pystray のメニューを作る。
  - オン／オフの項目は `checked=` に今の値を返す関数を渡す。選択肢は `pystray.Menu` のサブメニューにし、各項目は `checked=`（今の値と同じか）と `radio=True` にする。
  - pystray の win32 版は、メニューを作り直す `update_menu()` のときだけ `checked` を評価し、メニューを開くたびには読み直さない。そのため Controller が設定を読み直すたびに（メニューでの変更でも、手での `layers.json` の編集でも）`tray.update_menu()` を呼ぶ。`Controller.on_reload` にこれをつなぎ、`poll_config()` が読み直しに成功したあとに呼ぶ。保存に失敗したときは呼ばない。
- pystray のメニューの処理はトレイのスレッドで動く。そこではファイルに触れず、既存のキューに `("set", (key, value))` を入れる。Tk のスレッドの `poll()` が取り出し、`Controller.handle` から `set_value` を呼ぶ。
- pystray と pillow が入っていなければ、今と同じくトレイ自体を出さない（メニューからは変えられない）。

### README と `layers.json`

- README に、メニューから変えられる設定と、変更が `layers.json` に保存されること（変えたキーの値だけを書き換え、ほかの行はそのまま残すこと）を書く。
- 設定の説明に `show_hints` を足す。
- 同梱の `layers.json` に `"show_hints": true` を足す（`"hint_style"` の前）。

## 変わらないこと

- メニューを使わなければ、動きは従来と同じ。
- `--duration` をコマンドラインで指定したときの扱いは変わらない（表示秒数はメニューに載せない）。
- デバイスへの書き込みや問い合わせはしない。

## テスト

`tests/test_common.py` に追加する。

- `show_hints`: 既定値、`false` の受け付け、真偽値以外での警告と既定値への戻り
- `replace_top_level_value`
  - 文字列の値・真偽値の値を差し替える。ほかの行（`hints` の1行1要素の並びなど）は一字も変わらない
  - キーがないときに、ほかのキーと同じ字下げで足す。空の `{}` に足す
  - `names` や `hints` の中に同じ文字列（例: `"hint_style"`）があっても、最上位のキーだけを変える
  - 元が壊れた JSON、最上位がオブジェクトでないときに `ConfigError`
- `save_config_value`（一時フォルダーで）
  - 保存したファイルを `load_config` で読むと、変えた値になっている
  - ファイルがないときに作る
  - 壊れた JSON のファイルには書かず、中身がそのまま残る
- `HintGroup`: `show_hints` が `false` の設定を `apply_config` すると窓に `None` が渡り、`true` に戻すと覚えていたレイヤーが渡る。`false` のあいだの `set_layer` でも `None` が渡る
- `MENU_ITEMS`: 各項目の `key` が `Config` の属性にあり、選択肢の値が検証で受け付けられる値（`STYLES`、`POSITIONS`、`HINT_DISPLAYS`、`TOAST_DISPLAYS`）と一致する

GUI 側は、macOS の実機でメニューの各項目を選び、表示が変わることと `layers.json` の該当行だけが書き換わることを確かめる。Windows 版は実機では確認できない。
