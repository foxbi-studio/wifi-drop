# -*- coding: utf-8 -*-
"""界面核对：预置几种发送状态后启动窗口（独立进程，用完即关）。"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402

TMP = tempfile.mkdtemp(prefix="machuan_ui_")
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
with main._push_lock:
    main._pushed[0]["status"] = "done"
    main._pushed[0]["done_at"] = "22:31"
    main._pushed[0]["got"] = main._pushed[0]["size"]
    main._pushed[0]["hits"] = 1
    main._pushed[1]["status"] = "failed"
    main._pushed[1]["fail_at"] = "22:33"
    main._pushed[1]["got"] = int(main._pushed[1]["size"] * 0.37)

print("PID", os.getpid(), flush=True)
main.main()
