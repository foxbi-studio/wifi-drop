# -*- coding: utf-8 -*-
"""界面截图 / 核对：预置「已收到的文件」与几种发送状态后启动窗口（独立进程，用完即关）。

用法：
    & .venv\\Scripts\\python.exe tools\\qa_ui.py        # 窗口起来后自己看，或配 tools\\qa_shot.py 按 PID 截图
"""
import os
import sys
import tempfile
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402

# 验收实例不参与单实例互斥，否则会被正在运行的码传挡下来
main.single_instance = lambda: True

TMP = tempfile.mkdtemp(prefix="machuan_ui_")
main.RECV_ROOT = os.path.join(TMP, "接收")
os.makedirs(main.RECV_ROOT, exist_ok=True)


def seed_received():
    """造几个「刚收到」的文件：按日期分目录、按拍摄时间命名，跟真实落盘一致。"""
    items = [
        ("2026-12-31", "2026-12-31_142233.jpg", 2_400_000, (14, 22, 33)),
        ("2026-12-31", "2026-12-31_142255.jpg", 1_800_000, (14, 22, 55)),
        ("2026-12-31", "2026-12-31_143010.mp4", 9_700_000, (14, 30, 10)),
        ("2026-12-30", "2026-12-30_091233.jpg", 3_100_000, (9, 12, 33)),
    ]
    for day, name, size, (hh, mm, ss) in items:
        d = os.path.join(main.RECV_ROOT, day)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name)
        with open(p, "wb") as f:
            f.write(b"\x00" * size)
        stamp = time.mktime((2026, 12, int(day[-2:]), hh, mm, ss, 0, 0, -1))
        os.utime(p, (stamp, stamp))


seed_received()

src = os.path.join(TMP, "src")
os.makedirs(src, exist_ok=True)
files = [("报价单.pdf", 480 * 1024),
         ("产品演示.mp4", 128 * 1024 * 1024),
         ("会议记录.docx", 96 * 1024)]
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
    main._pushed[1]["status"] = "doing"
    main._pushed[1]["last_at"] = "22:34"
    main._pushed[1]["got"] = int(main._pushed[1]["size"] * 0.42)

print("PID", os.getpid(), flush=True)
print("QUEUE", [(x["name"], x["status"]) for x in main.list_pushed()], flush=True)
main.main()
