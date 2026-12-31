# -*- coding: utf-8 -*-
"""回归：同一下载地址重复请求、下载中断后的条目状态（新版语义）。"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402

TMP = tempfile.mkdtemp(prefix="machuan_repro_")
main.RECV_ROOT = os.path.join(TMP, "接收")
os.makedirs(main.RECV_ROOT, exist_ok=True)

src = os.path.join(TMP, "src")
os.makedirs(src, exist_ok=True)
p1 = os.path.join(src, "小照片1.jpg")
p2 = os.path.join(src, "小照片2.jpg")
p3 = os.path.join(src, "大视频.mp4")
for p, size in ((p1, 300 * 1024), (p2, 300 * 1024), (p3, 64 * 1024 * 1024)):
    with open(p, "wb") as f:
        f.write(b"\x00" * size)

main.add_push([p1, p2, p3])

port = main.pick_port(18902)
srv = ThreadingHTTPServer(("127.0.0.1", port), main.Handler)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d" % port


def get(path, rng=None):
    req = urllib.request.Request(base + path, headers={"Range": rng} if rng else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, len(r.read())
    except urllib.error.HTTPError as e:
        return e.code, 0


def phone():
    with urllib.request.urlopen(base + "/api/pushed", timeout=10) as r:
        return [(x["id"], x["status"]) for x in json.loads(r.read().decode("utf-8"))["files"]]


def pc():
    return [(x["id"], x["status"]) for x in main.list_pushed()]


ids = [x["id"] for x in main.list_pushed()]
print("初始队列:", ids)

print("\n[A] 同一个下载地址连续请求两次（模拟浏览器导航取消后由下载器重发）")
print("  第 1 次 /push/%s ->" % ids[0], get("/push/" + ids[0]))
print("  第 2 次 /push/%s ->" % ids[0], get("/push/" + ids[0]))
print("  第 3 次 /push/%s ->" % ids[0], get("/push/" + ids[0]))
print("  手机页还看得到的:", phone(), "（已下完的第 1 条应已消失）")
print("  电脑端记录:", pc())

print("\n[B] 下载途中强行断开（模拟用户取消 / 网络抖动）")
target = ids[2]
s = socket.create_connection(("127.0.0.1", port), timeout=10)
s.sendall(("GET /push/%s HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n" % target).encode())
part = s.recv(4096)
s.close()
time.sleep(1.5)
print("  已读取 %d 字节后断开" % len(part))
print("  手机页:", phone())
print("  电脑端记录:", pc())
st, n = get("/push/" + target)
print("  重下 /push/%s -> %s" % (target, (st, n)))
print("  重下成功后的手机页:", phone())

srv.shutdown()
