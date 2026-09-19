#!/usr/bin/env python3
"""
Nape Pro HID sniffer (macOS)

目的: Nape Pro がレイヤー切替時に PC へ自発的に HID レポートを送ってくるかを確認し、
      送ってくるならどのバイトがレイヤー番号かを特定する。

準備:
    brew install hidapi

使い方:
    python3 napepro_sniff.py            # Keychron らしきデバイスを一覧し、ベンダー定義IFを監視
    python3 napepro_sniff.py --list     # 一覧だけ表示して終了
    python3 napepro_sniff.py --all      # Keychron 以外も含め全HIDデバイスを一覧（見つからない時用）
    python3 napepro_sniff.py --vid 0x3434 --pid 0x1234   # 手動指定

注意:
  - 読むだけで、デバイスへの書き込みは一切しません。
  - 非排他で開くので、監視中もトラックボールは普通に使えるはずです。
  - Keychron Launcher のタブは閉じた状態で試してください（単体で通知が来るかを見たいので）。
  - ボールに触るとマウスレポートが大量に流れることがあります。レイヤーキーだけ押してください。
"""
import argparse
import ctypes
import ctypes.util
import sys
import threading
import time

KEYCHRON_VID = 0x3434
NAME_HINTS = ("keychron", "nape")
LIB_CANDIDATES = [
    "/opt/homebrew/lib/libhidapi.dylib",   # Apple Silicon
    "/usr/local/lib/libhidapi.dylib",      # Intel
]


class DeviceInfo(ctypes.Structure):
    pass


DeviceInfo._fields_ = [
    ("path", ctypes.c_char_p),
    ("vendor_id", ctypes.c_ushort),
    ("product_id", ctypes.c_ushort),
    ("serial_number", ctypes.c_wchar_p),
    ("release_number", ctypes.c_ushort),
    ("manufacturer_string", ctypes.c_wchar_p),
    ("product_string", ctypes.c_wchar_p),
    ("usage_page", ctypes.c_ushort),
    ("usage", ctypes.c_ushort),
    ("interface_number", ctypes.c_int),
    ("next", ctypes.POINTER(DeviceInfo)),
]


def load_lib():
    names = list(LIB_CANDIDATES)
    found = ctypes.util.find_library("hidapi")
    if found:
        names.append(found)
    for name in names:
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    else:
        sys.exit("libhidapi が見つかりません。`brew install hidapi` を実行してください。")

    lib.hid_init.restype = ctypes.c_int
    lib.hid_enumerate.argtypes = [ctypes.c_ushort, ctypes.c_ushort]
    lib.hid_enumerate.restype = ctypes.POINTER(DeviceInfo)
    lib.hid_free_enumeration.argtypes = [ctypes.POINTER(DeviceInfo)]
    lib.hid_open_path.argtypes = [ctypes.c_char_p]
    lib.hid_open_path.restype = ctypes.c_void_p
    lib.hid_read_timeout.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
    lib.hid_read_timeout.restype = ctypes.c_int
    lib.hid_close.argtypes = [ctypes.c_void_p]
    lib.hid_init()
    try:
        lib.hid_darwin_set_open_exclusive.argtypes = [ctypes.c_int]
        lib.hid_darwin_set_open_exclusive(0)  # 非排他オープン
    except AttributeError:
        print("! この hidapi は非排他オープン未対応です。監視中にボールが効かなくなったら Ctrl+C で止めてください。")
    return lib


def enumerate_devices(lib, vid=0, pid=0):
    head = lib.hid_enumerate(vid, pid)
    out, cur = [], head
    while cur:
        d = cur.contents
        out.append({
            "path": d.path, "vid": d.vendor_id, "pid": d.product_id,
            "manufacturer": d.manufacturer_string or "", "product": d.product_string or "",
            "usage_page": d.usage_page, "usage": d.usage, "interface": d.interface_number,
        })
        cur = d.next
    lib.hid_free_enumeration(head)
    return out


def looks_like_keychron(d):
    text = (d["manufacturer"] + " " + d["product"]).lower()
    return d["vid"] == KEYCHRON_VID or any(h in text for h in NAME_HINTS)


def describe(d):
    return (f"VID={d['vid']:04x} PID={d['pid']:04x} usage_page={d['usage_page']:04x} "
            f"usage={d['usage']:04x} if={d['interface']} | {d['manufacturer']} {d['product']}")


def format_report(data, prev):
    """前回レポートから変化したバイトを [xx] で強調"""
    parts = []
    for i, b in enumerate(data):
        changed = prev is not None and (i >= len(prev) or prev[i] != b)
        parts.append(f"[{b:02x}]" if changed else f" {b:02x} ")
    return "".join(parts)


def reader(lib, label, path, stop, lock):
    dev = lib.hid_open_path(path)
    if not dev:
        with lock:
            print(f"! 開けませんでした: {label}")
            print("  システム設定 > プライバシーとセキュリティ > 入力監視 でターミナルを許可すると開けることがあります")
        return
    with lock:
        print(f"+ 監視開始: {label}")
    buf = ctypes.create_string_buffer(256)
    prev, t0 = None, time.time()
    while not stop.is_set():
        n = lib.hid_read_timeout(dev, buf, len(buf), 300)
        if n < 0:
            with lock:
                print(f"! 読み取りエラー（切断？）: {label}")
            break
        if n == 0:
            continue
        data = buf.raw[:n]
        with lock:
            print(f"{time.time() - t0:8.3f}s {label} len={n:3d} | {format_report(data, prev)}")
        prev = data
    lib.hid_close(dev)


def main():
    ap = argparse.ArgumentParser(description="Nape Pro HID sniffer")
    ap.add_argument("--list", action="store_true", help="一覧だけ表示")
    ap.add_argument("--all", action="store_true", help="全HIDデバイスを対象にする")
    ap.add_argument("--vid", type=lambda s: int(s, 0), default=0)
    ap.add_argument("--pid", type=lambda s: int(s, 0), default=0)
    ap.add_argument("--include-standard", action="store_true",
                    help="ベンダー定義以外（マウス/キーボード）のIFも監視する")
    args = ap.parse_args()

    lib = load_lib()
    devices = enumerate_devices(lib, args.vid, args.pid)
    if not (args.all or args.vid):
        devices = [d for d in devices if looks_like_keychron(d)]
    if not devices:
        sys.exit("対象デバイスが見つかりません。--all で一覧して VID/PID を確認してください。")

    print("=== 検出したHIDインターフェース ===")
    for d in devices:
        tag = "  <- ベンダー定義" if d["usage_page"] >= 0xFF00 else ""
        print("  " + describe(d) + tag)
    if args.list:
        return

    targets = {}
    for d in devices:
        if d["usage_page"] >= 0xFF00 or args.include_standard:
            targets.setdefault(d["path"], d)  # 同一pathは重複排除
    if not targets:
        sys.exit("ベンダー定義のインターフェースがありません。--include-standard を試してください。")

    print("\n=== 監視中: レイヤー切替キーを押してください（Ctrl+C で終了） ===")
    stop, lock, threads = threading.Event(), threading.Lock(), []
    for i, (path, d) in enumerate(targets.items()):
        label = f"#{i} {d['pid']:04x}/{d['usage_page']:04x}"
        t = threading.Thread(target=reader, args=(lib, label, path, stop, lock), daemon=True)
        t.start()
        threads.append(t)
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    stop.set()
    for t in threads:
        t.join(timeout=1)
    print("\n終了")


if __name__ == "__main__":
    main()
