# -*- coding: utf-8 -*-
"""独立端口实例 + Edge headless 渲染手机网页，用于界面核对。"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402

TMP = tempfile.mkdtemp(prefix="machuan_shot_")
main.RECV_ROOT = os.path.join(TMP, "接收")
os.makedirs(main.RECV_ROOT, exist_ok=True)

src = os.path.join(TMP, "src")
os.makedirs(src, exist_ok=True)

files = [("家庭照片 2026.jpg", 2 * 1024 * 1024 + 100 * 1024),
         ("报价单.pdf", 480 * 1024),
         ("演示视频.mp4", 128 * 1024 * 1024)]
paths = []
for name, size in files:
    p = os.path.join(src, name)
    with open(p, "wb") as f:
        f.write(b"\x00" * size)
    paths.append(p)

main.add_push(paths)
ids = [x["id"] for x in main.list_pushed()]

# 预置状态：p1 下完（页面上应消失）、p2 中断 37%、p3 待下载
with main._push_lock:
    main._pushed[0]["status"] = "done"
    main._pushed[0]["done_at"] = "22:31"
    main._pushed[0]["got"] = main._pushed[0]["size"]
    main._pushed[0]["hits"] = 1
    main._pushed[1]["status"] = "failed"
    main._pushed[1]["fail_at"] = "22:33"
    main._pushed[1]["got"] = int(main._pushed[1]["size"] * 0.37)

port = main.pick_port(18903)
srv = ThreadingHTTPServer(("127.0.0.1", port), main.Handler)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
time.sleep(0.5)

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "screenshots", "手机网页-可重下.png")
os.makedirs(os.path.dirname(out), exist_ok=True)

cmd = [
    EDGE, "--headless=new", "--disable-gpu", "--no-first-run",
    "--hide-scrollbars=false",
    "--window-size=500,900",
    "--virtual-time-budget=4000",
    "--screenshot=" + out,
    "http://127.0.0.1:%d/" % port,
]
print(subprocess.run(cmd, capture_output=True).returncode)
print("queue:", json.dumps(main.list_pushed(), ensure_ascii=False))
print(out, os.path.getsize(out) if os.path.exists(out) else "MISSING")
srv.shutdown()
