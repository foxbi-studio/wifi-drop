# -*- coding: utf-8 -*-
"""生成 README 用的软件截图（电脑端窗口 + 手机网页），并清理临时造的数据。

用法（8899 端口需空闲，先关掉正在运行的码传）：
    & .venv\\Scripts\\python.exe tools\\make_shots.py

说明：
- 收到的文件造在 dist\\接收 下（就是用户真实看到的目录），截完自动删掉自己造的那几条；
- 发送列表预置 已下载 / 传输中 / 待下载 三种状态，手机页因此能同时展示「没下完」和「待下载」；
- 电脑端用 PrintWindow 抓自己的窗口（不抓桌面），手机页用 Edge headless 渲染。
"""
import os
import subprocess
import sys
import tempfile
import threading
import time

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import main  # noqa: E402
import qa_shot  # noqa: E402

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 8899
OUT_DIR = os.path.join(ROOT, "screenshots")

main.single_instance = lambda: True
main.RECV_ROOT = os.path.join(ROOT, "dist", "接收")
os.makedirs(main.RECV_ROOT, exist_ok=True)

seeded_dirs = set()
seeded_files = []


def seed_received():
    """造几个「刚收到」的文件：按日期分目录、按拍摄时间命名，跟真实落盘完全一致。"""
    items = [
        ("2026-12-31", "2026-12-31_142233.jpg", 2_400_000, (14, 22, 33)),
        ("2026-12-31", "2026-12-31_142255.jpg", 1_800_000, (14, 22, 55)),
        ("2026-12-31", "2026-12-31_143010.mp4", 9_700_000, (14, 30, 10)),
        ("2026-12-30", "2026-12-30_091233.jpg", 3_100_000, (9, 12, 33)),
    ]
    for day, name, size, (hh, mm, ss) in items:
        d = os.path.join(main.RECV_ROOT, day)
        if not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
            seeded_dirs.add(d)
        p = os.path.join(d, name)
        with open(p, "wb") as f:
            f.write(b"\x00" * size)
        stamp = time.mktime((2026, 12, int(day[-2:]), hh, mm, ss, 0, 0, -1))
        os.utime(p, (stamp, stamp))
        seeded_files.append(p)


def seed_push():
    # 待发送的源文件放在接收目录之外，否则会被「已收到」列表算进去
    src = tempfile.mkdtemp(prefix="machuan_src_")
    seeded_dirs.add(src)
    files = [("报价单.pdf", 480 * 1024),
             ("产品演示.mp4", 128 * 1024 * 1024),
             ("会议记录.docx", 96 * 1024)]
    paths = []
    for name, size in files:
        p = os.path.join(src, name)
        with open(p, "wb") as f:
            f.write(b"\x00" * size)
        paths.append(p)
        seeded_files.append(p)
    main.add_push(paths)
    with main._push_lock:
        main._pushed[0]["status"] = "done"
        main._pushed[0]["done_at"] = "22:31"
        main._pushed[0]["got"] = main._pushed[0]["size"]
        main._pushed[0]["hits"] = 1
        main._pushed[1]["status"] = "doing"
        main._pushed[1]["last_at"] = "22:34"
        main._pushed[1]["got"] = int(main._pushed[1]["size"] * 0.42)


def trim_black(img, limit=30):
    """PrintWindow 会把窗口阴影画成黑边，裁掉四周那条几乎全黑的边，别把黑边带进 README。"""
    gray = img.convert("L")

    def dark_ratio(box):
        hist = gray.crop(box).histogram()
        dark = sum(hist[:24])
        total = max(1, sum(hist))
        return dark / total

    l = 0
    while l < limit and dark_ratio((l, 0, l + 1, img.height)) > 0.95:
        l += 1
    r = img.width - 1
    n = 0
    while n < limit and dark_ratio((r, 0, r + 1, img.height)) > 0.95:
        r -= 1
        n += 1
    t = 0
    while t < limit and dark_ratio((0, t, img.width, t + 1)) > 0.95:
        t += 1
    b = img.height - 1
    n = 0
    while n < limit and dark_ratio((0, b, img.width, b + 1)) > 0.95:
        b -= 1
        n += 1
    return img.crop((l, t, r + 1, b + 1))


def shot_desktop(ips, port):
    root = main.build_ui(ips, port)
    for _ in range(3):
        root.update_idletasks()
        root.update()
        time.sleep(0.4)
    hwnd = int(root.frame(), 16)
    raw = os.path.join(OUT_DIR, "_desktop_raw.png")
    ok, w, h = qa_shot.capture(hwnd, raw)
    root.destroy()
    img = trim_black(Image.open(raw).convert("RGB"))
    if img.width > 1200:  # 2 倍图源更清晰，但 README 里别太大
        img = img.resize((img.width // 2, img.height // 2), Image.LANCZOS)
    out = os.path.join(OUT_DIR, "desktop.png")
    img.save(out)
    os.remove(raw)
    print("desktop ok=%s %dx%d -> %s" % (ok, img.width, img.height, out))


def shot_phone(port):
    out = os.path.join(OUT_DIR, "phone.png")
    cmd = [
        EDGE, "--headless=new", "--disable-gpu", "--no-first-run",
        "--window-size=500,900",
        "--virtual-time-budget=4000",
        "--screenshot=" + out,
        "http://127.0.0.1:%d/" % port,
    ]
    subprocess.run(cmd, capture_output=True)
    print("phone ->", out, os.path.getsize(out) if os.path.exists(out) else "MISSING")


def cleanup():
    for p in seeded_files:
        try:
            os.remove(p)
        except OSError:
            pass
    for d in seeded_dirs:
        try:
            os.rmdir(d)  # 只删空目录，里面有用户文件就留着
        except OSError:
            pass
    for day in ("2026-12-31", "2026-12-30"):
        d = os.path.join(main.RECV_ROOT, day)
        try:
            os.rmdir(d)
        except OSError:
            pass


def main_():
    os.makedirs(OUT_DIR, exist_ok=True)
    seed_received()
    seed_push()

    try:
        httpd = main.make_server(PORT)
    except OSError as exc:
        print("端口 %d 起不来（%s），先关掉正在运行的码传再跑。" % (PORT, exc))
        cleanup()
        return 1
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    ips = main.lan_ips() or ["127.0.0.1"]
    try:
        shot_desktop(ips, PORT)
        shot_phone(PORT)
    finally:
        httpd.shutdown()
        httpd.server_close()
        cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main_())
