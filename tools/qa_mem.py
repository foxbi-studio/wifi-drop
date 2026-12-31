# -*- coding: utf-8 -*-
"""大文件内存验收用的临时脚本。

用法：
    python qa_mem.py server <port> <recv_dir>     启动服务端并挂起
    python qa_mem.py client <port> <total_mb>     向服务端推流上传
"""

import os
import socket
import sys
import time
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402


def run_server(port, recv):
    main.RECV_ROOT = recv
    os.makedirs(recv, exist_ok=True)
    srv = ThreadingHTTPServer(("0.0.0.0", port), main.Handler)
    srv.daemon_threads = True
    print("READY %d" % port, flush=True)
    srv.serve_forever()


def run_client(port, total_mb):
    total = int(total_mb) * 1024 * 1024
    block = b"\x5a" * (1024 * 1024)
    s = socket.create_connection(("127.0.0.1", port), timeout=300)
    head = (
        "POST /upload?name=big.mp4&mtime=%d HTTP/1.1\r\n"
        "Host: 127.0.0.1\r\nContent-Type: video/mp4\r\n"
        "Content-Length: %d\r\nConnection: close\r\n\r\n" % (int(time.time() * 1000), total)
    ).encode()
    s.sendall(head)
    sent = 0
    t0 = time.time()
    while sent < total:
        s.sendall(block)
        sent += len(block)
        time.sleep(0.002)  # 稍微压一下速度，便于采样
    resp = b""
    while True:
        part = s.recv(65536)
        if not part:
            break
        resp += part
    s.close()
    print("COST %.2f s" % (time.time() - t0))
    print("RESP " + resp.split(b"\r\n\r\n", 1)[-1].decode("utf-8", "replace"))


if __name__ == "__main__":
    if sys.argv[1] == "server":
        run_server(int(sys.argv[2]), sys.argv[3])
    else:
        run_client(int(sys.argv[2]), sys.argv[3])
