# -*- coding: utf-8 -*-
"""码传自测：不启动界面，直接验证 HTTP 上传、命名、目录、越权与 Range。"""

import hashlib
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import main  # noqa: E402

TMP = tempfile.mkdtemp(prefix="machuan_selftest_")
SRC = tempfile.mkdtemp(prefix="machuan_src_")
main.RECV_ROOT = TMP

passed, failed = [], []


def check(name, cond, detail=""):
    (passed if cond else failed).append(name)
    print(("  OK   " if cond else "  FAIL ") + name + (("  -> " + str(detail)) if detail else ""))


def md5(b):
    return hashlib.md5(b).hexdigest()


def start():
    port = main.pick_port(18899)
    srv = main.make_server(port, host="127.0.0.1")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status, r.read(), dict(r.headers)


def post_file(port, name, data, mtime_ms, ctype="image/jpeg", extra=None):
    q = urllib.parse.urlencode({"name": name, "mtime": mtime_ms})
    headers = {"Content-Type": ctype, "Content-Length": str(len(data)), main.CSRF_HEADER: "1"}
    if extra:
        headers.update(extra)
    req = urllib.request.Request(
        "http://127.0.0.1:%d/upload?%s" % (port, q),
        data=data, method="POST", headers=headers,
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, r.read().decode("utf-8")


def main_test():
    srv, port = start()
    base = "http://127.0.0.1:%d" % port
    print("RECV_ROOT =", TMP)
    print("port =", port)

    # 1) 首页
    st, body, hdr = get(base + "/")
    check("GET / 返回 200", st == 200, st)
    check("首页是 UTF-8 HTML", "text/html" in hdr.get("Content-Type", ""), hdr.get("Content-Type"))
    check("首页含上传入口", "传照片" in body.decode("utf-8"))

    # 2) 上传单张照片（mtime 固定为一个已知时刻）
    from datetime import datetime

    mtime_local = datetime(2026, 12, 31, 20, 16, 33)
    mtime_ms = int(mtime_local.timestamp() * 1000)
    expect_stem = mtime_local.strftime("%Y-%m-%d_%H%M%S")
    photo = os.urandom(300 * 1024)
    st, resp = post_file(port, "IMG_20261231.jpg", photo, mtime_ms)
    check("上传照片返回 200", st == 200, resp)
    import json
    d = json.loads(resp)
    check("落盘日期目录为 2026-12-31", d.get("folder") == "2026-12-31", d)
    check("文件按拍摄时间命名", d.get("name", "").startswith(expect_stem), "%s (期望前缀 %s)" % (d.get("name"), expect_stem))
    fp = os.path.join(TMP, "2026-12-31", d["name"])
    check("文件确实写盘", os.path.isfile(fp), fp)
    with open(fp, "rb") as f:
        saved = f.read()
    check("内容 MD5 一致", md5(saved) == md5(photo), "%s vs %s" % (md5(saved), md5(photo)))

    # 3) 同一秒再传一张，应自动加序号
    st, resp2 = post_file(port, "IMG_20261231.jpg", photo, mtime_ms)
    d2 = json.loads(resp2)
    check("同秒重名自动加序号", d2["name"] != d["name"] and "_1" in d2["name"], d2["name"])

    # 4) 视频 + 中文名
    video = os.urandom(2 * 1024 * 1024)
    st, resp3 = post_file(port, "旅行 视频(1).mp4", video, mtime_ms, ctype="video/mp4")
    d3 = json.loads(resp3)
    check("中文名视频上传成功", st == 200, resp3)
    check("扩展名保留 .mp4", d3["name"].endswith(".mp4"), d3["name"])

    # 5) 文件名注入 / 路径穿越
    st, resp4 = post_file(port, "../../evil.txt", b"x" * 10, mtime_ms, ctype="text/plain")
    d4 = json.loads(resp4)
    check("文件名 ../ 被净化", "/" not in d4["name"] and "\\" not in d4["name"], d4["name"])
    check("没有逃出接收目录", not os.path.exists(os.path.join(TMP, "..", "evil.txt")))

    # 6) 列表接口
    st, body, _ = get(base + "/api/list")
    lst = json.loads(body.decode("utf-8"))["files"]
    check("列表返回 4 个文件", len(lst) == 4, len(lst))
    st, body2, _ = get(base + "/api/list")
    lst2 = json.loads(body2.decode("utf-8"))["files"]
    check("列表顺序稳定可复现", [f["name"] for f in lst] == [f["name"] for f in lst2])
    check("图片被标记为 image", any(f["image"] for f in lst))
    check("视频被标记为 video", any(f["video"] for f in lst))
    check("列表带大小与时间", all(f["size"] > 0 and f["when"] for f in lst))

    # 7) 下载已收文件 + Range
    ventry = next(f for f in lst if f["video"])
    u = base + ventry["url"]
    st, body, hdr = get(u)
    check("下载视频 200 且长度正确", st == 200 and len(body) == len(video), "%s %s" % (st, len(body)))
    st, body, hdr = get(u, {"Range": "bytes=0-1023"})
    check("Range 返回 206", st == 206, st)
    check("Range 长度 1024", len(body) == 1024, len(body))
    check("带 Content-Range 头", "Content-Range" in hdr, list(hdr.keys()))

    # 8) 越权读取
    try:
        get(base + "/files/../../main.py")
        check("路径穿越被拒绝", False, "竟然读到了")
    except urllib.error.HTTPError as e:
        check("路径穿越被拒绝", e.code in (403, 404), e.code)

    # 9) 空 body
    try:
        req = urllib.request.Request(base + "/upload?name=a.jpg", data=b"", method="POST",
                                     headers={"Content-Type": "image/jpeg", main.CSRF_HEADER: "1"})
        urllib.request.urlopen(req, timeout=10)
        check("空 body 被拒绝", False)
    except urllib.error.HTTPError as e:
        check("空 body 被拒绝", e.code == 400, e.code)

    # 10) 统计
    n, last = main.refresh_stats()
    check("统计计数正确", n == 4, n)
    check("最近文件非空", bool(last), last)

    # 10.5) 加固：文件名 / 扩展名 / 时间 / 来源 / 安全头
    st, resp = post_file(port, "恶意.exe", b"MZ" + b"\x00" * 100, mtime_ms,
                         ctype="application/octet-stream")
    check("可执行扩展名落盘改成 .bin", json.loads(resp)["name"].endswith(".bin"), resp)

    st, resp = post_file(port, "照片\u202egnp.exe", b"x" * 10, mtime_ms)
    nm = json.loads(resp)["name"]
    check("RTL 伪装字符被去掉", "\u202e" not in nm, nm)
    check("伪装名同样改成 .bin", nm.endswith(".bin"), nm)

    huge = 253402300800000  # 9999 年（毫秒），网页可以随便伪造
    st, resp = post_file(port, "未来.jpg", b"x" * 10, huge)
    d = json.loads(resp)
    limit_day = (datetime.now() + __import__("datetime").timedelta(days=1)).strftime("%Y-%m-%d")
    check("伪造的拍摄时间被夹到一年内", d["folder"] <= limit_day, d["folder"])

    try:
        req = urllib.request.Request(base + "/upload?name=x.jpg", data=b"abc", method="POST",
                                     headers={"Content-Type": "image/jpeg"})
        urllib.request.urlopen(req, timeout=10)
        check("缺自定义头的上传被拒绝", False, "竟然写进去了")
    except urllib.error.HTTPError as e:
        check("缺自定义头的上传被拒绝", e.code == 403, e.code)

    try:
        req = urllib.request.Request(base + "/upload?name=x.jpg", data=b"abc", method="POST",
                                     headers={"Content-Type": "image/jpeg",
                                              main.CSRF_HEADER: "1",
                                              "Origin": "http://evil.example"})
        urllib.request.urlopen(req, timeout=10)
        check("跨站网页的写入被拒绝", False, "竟然写进去了")
    except urllib.error.HTTPError as e:
        check("跨站网页的写入被拒绝", e.code == 403, e.code)

    st, resp = post_file(port, "xss.html", b"<script>alert(1)</script>", mtime_ms, ctype="text/html")
    d = json.loads(resp)
    st, body, hdr = get(base + "/files/%s/%s" % (d["folder"], d["name"]))
    check("html 只能当附件下载不被执行",
          hdr.get("Content-Type", "").startswith("application/octet-stream")
          and "attachment" in hdr.get("Content-Disposition", ""),
          (hdr.get("Content-Type"), hdr.get("Content-Disposition")))

    st, body, _ = get(u, {"Range": "bytes=" + "1" * 200})
    check("超长 Range 头被忽略", st == 200 and len(body) == len(video), (st, len(body)))

    st, body, hdr = get(base + "/")
    check("首页带 nosniff", hdr.get("X-Content-Type-Options") == "nosniff", hdr.get("X-Content-Type-Options"))
    check("首页带 CSP", "Content-Security-Policy" in hdr, list(hdr.keys()))
    check("首页来自 web/index.html", "扫一下就能互传" in body.decode("utf-8"))
    check("服务器带并发上限", isinstance(srv, main.BoundedServer), type(srv).__name__)
    check("上传不设单文件大小上限", not hasattr(main, "MAX_UPLOAD"))

    # 11) 电脑 → 手机：取件式待下载队列
    src = os.path.join(SRC, "发往手机")
    os.makedirs(os.path.join(src, "sub"), exist_ok=True)
    f1 = os.path.join(src, "电脑文件.txt")
    f2 = os.path.join(src, "sub", "目录里的图.jpg")
    with open(f1, "wb") as fh:
        fh.write(b"hello-from-pc" * 100)
    with open(f2, "wb") as fh:
        fh.write(b"\xff\xd8" + b"a" * 500)

    got = sorted(os.path.basename(p) for p in main.expand_folder(src))
    check("文件夹递归列出全部文件", set(got) == {"电脑文件.txt", "目录里的图.jpg"}, got)

    added = main.add_push(main.expand_folder(src), root_label=src)
    check("登记 2 个待发送文件", added == 2, added)
    check("重复登记自动去重", main.add_push([f1]) == 0)

    st, body, _ = get(base + "/api/pushed")
    pushed = json.loads(body.decode("utf-8"))["files"]
    check("待发送列表返回 2 条", len(pushed) == 2, len(pushed))
    check(
        "子目录文件带相对路径",
        any(x["rel"] == "sub/目录里的图.jpg" for x in pushed),
        [x["rel"] for x in pushed],
    )

    tid = next(x["id"] for x in pushed if x["name"] == "电脑文件.txt")
    req = urllib.request.Request(base + "/push/" + tid)
    with urllib.request.urlopen(req, timeout=20) as r:
        st, data, hdr = r.status, r.read(), dict(r.headers)
    with open(f1, "rb") as fh:
        origin = fh.read()
    check("下载待发送文件 200", st == 200, st)
    check("下载内容 MD5 一致", md5(data) == md5(origin))
    check("带 Content-Disposition 文件名", "Content-Disposition" in hdr, list(hdr.keys()))

    st, body, _ = get(base + "/api/pushed")
    after = json.loads(body.decode("utf-8"))["files"]
    check("下载成功后该条从手机列表消失", len(after) == 1 and after[0]["id"] != tid,
          [x["name"] for x in after])
    with main._push_lock:
        me = next(dict(x) for x in main._pushed if x["id"] == tid)
    check("电脑端记为已下载", me["status"] == "done" and me["done_at"], (me["status"], me["done_at"]))
    check("已下载只计一次", me["hits"] == 1, me["hits"])
    check("已覆盖字节等于文件大小", me["got"] == me["size"], (me["got"], me["size"]))

    # 关键回归：iPad/浏览器会对同一地址补发请求，重复下载必须仍然可用
    st2, data2, _ = get(base + "/push/" + tid)
    check("同一地址重复下载不 404", st2 == 200 and len(data2) == len(origin), st2)
    st, body, _ = get(base + "/api/pushed")
    check("重复下载不会把已下完的条目又弹出来", len(json.loads(body.decode("utf-8"))["files"]) == 1)

    tid2 = after[0]["id"]
    st, part, _ = get(base + "/push/" + tid2, {"Range": "bytes=0-3"})
    check("待发送文件支持 Range", st == 206 and len(part) == 4, (st, len(part)))
    st, body, _ = get(base + "/api/pushed")
    cur = json.loads(body.decode("utf-8"))["files"]
    check("只取了 4 字节不算下完", len(cur) == 1 and cur[0]["status"] != "done", cur)
    check("记录已发 4 字节", cur and cur[0]["got"] == 4, cur and cur[0]["got"])

    # 断线判定：开一条 socket 读了就断，条目必须变「中断」并留在手机列表里
    big = os.path.join(src, "大文件.bin")
    with open(big, "wb") as fh:
        fh.write(b"\x00" * (32 * 1024 * 1024))
    main.add_push([big])
    bid = next(x["id"] for x in main.list_pushed() if x["name"] == "大文件.bin")
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    s.sendall(("GET /push/%s HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n" % bid).encode())
    s.recv(1024)
    s.close()
    time.sleep(1.5)
    st, body, _ = get(base + "/api/pushed")
    fl = next((x for x in json.loads(body.decode("utf-8"))["files"] if x["id"] == bid), None)
    check("断线的条目仍留在手机列表", fl is not None)
    check("断线被判定为「中断」", bool(fl) and fl["status"] == "failed", fl and fl["status"])
    check("中断时记录已发字节", bool(fl) and 0 < fl["got"] < fl["size"], fl and (fl["got"], fl["size"]))

    # 中断后再下一次，成功则自动转成已下载并从列表消失
    st3, data3, _ = get(base + "/push/" + bid)
    check("中断后可以重下", st3 == 200 and len(data3) == 32 * 1024 * 1024, st3)
    st, body, _ = get(base + "/api/pushed")
    fl2 = next((x for x in json.loads(body.decode("utf-8"))["files"] if x["id"] == bid), None)
    check("重下成功后从手机列表消失", fl2 is None)

    os.remove(f2)
    try:
        get(base + "/push/" + tid2)
        check("源文件已删除时返回 404", False)
    except urllib.error.HTTPError as e:
        check("源文件已删除时返回 404", e.code == 404, e.code)
        page = e.read().decode("utf-8", "replace")
        check("404 是中文提示页而非裸文本", "不在发送列表里" in page, page[:50])
    st, body, _ = get(base + "/api/pushed")
    left = json.loads(body.decode("utf-8"))["files"]
    check("失效条目被自动清掉", left == [], left)

    req = urllib.request.Request(base + "/api/pushed/clear", data=b"", method="POST",
                                 headers={main.CSRF_HEADER: "1"})
    with urllib.request.urlopen(req, timeout=10) as r:
        cleared = json.loads(r.read().decode("utf-8"))
    check("清空接口可用", cleared.get("cleared") == 2, cleared)
    check("清空后手机列表为空", main.list_pushed() == [])

    # 12) 队列总量上限
    keep = main.MAX_PUSH_ITEMS
    try:
        main.MAX_PUSH_ITEMS = 2
        added = main.add_push([f1, f2, big])
        check("待发送列表有总量上限", added == 2 and len(main.list_pushed()) == 2, added)
    finally:
        main.MAX_PUSH_ITEMS = keep
        main.clear_pushed()

    srv.shutdown()
    print("\n通过 %d 项，失败 %d 项" % (len(passed), len(failed)))
    if failed:
        print("失败项：", failed)
    return 0 if not failed else 1


if __name__ == "__main__":
    try:
        code = main_test()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.rmtree(SRC, ignore_errors=True)
    sys.exit(code)
