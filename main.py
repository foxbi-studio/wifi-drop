# -*- coding: utf-8 -*-
"""码传 —— 手机扫码把照片视频传进电脑。

单文件程序：双击运行，窗口显示二维码，手机扫码打开网页即可多选上传。
不装 App、不注册、不过云，只走本机局域网。
"""

import ipaddress
import json
import mimetypes
import os
import socket
import sys
import threading
import time
import urllib.parse
import unicodedata
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_NAME = "码传"
APP_VER = "1.1"
DEFAULT_PORT = 8899
RECV_FOLDER_NAME = "接收"
CHUNK = 1024 * 1024

# --- 安全与容量上限（都不改变正常使用体验）
MAX_UPLOAD = 8 * 1024 ** 3      # 单个文件上限 8 GB
MAX_CONCURRENT = 24             # 同时处理的连接数上限
MAX_PUSH_ITEMS = 3000           # 待发送列表最多条目数
LAN_ONLY = True                 # 只接受私有网段 / 本机来源
CSRF_HEADER = "X-MaChuan"       # 写操作必须带这个头（浏览器跨站表单带不上）
MTIME_MIN = 946684800           # 2000-01-01
MTIME_AHEAD = 86400             # 允许比现在晚 1 天

# 会被 Windows 直接执行 / 带宏的文件类型：落到磁盘时改名成 .bin，避免"从网页来的可执行文件"
RISKY_EXT = {
    ".exe", ".bat", ".cmd", ".com", ".scr", ".pif", ".lnk", ".msi", ".msix",
    ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta",
    ".cpl", ".jar", ".reg", ".docm", ".xlsm", ".pptm", ".htc", ".url",
}

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".heif"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".3gp", ".mkv", ".webm", ".avi", ".ts"}

BAD_CHARS = '\\/:*?"<>|\r\n\t'


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


RECV_ROOT = os.path.join(base_dir(), RECV_FOLDER_NAME)

_state_lock = threading.Lock()
_stats = {"count": 0, "last": ""}


# ---------------------------------------------------------------- 工具函数

def safe_name(raw):
    """净化上传文件名：去路径、去非法字符、去控制符和 RTL 伪装字符。"""
    name = os.path.basename(urllib.parse.unquote(raw or ""))
    name = "".join(
        ch for ch in name
        if ch not in BAD_CHARS and unicodedata.category(ch)[0] != "C"
    )
    name = name.strip().strip(".")
    if not name:
        name = "file"
    if len(name) > 120:
        stem, ext = os.path.splitext(name)
        name = stem[:100] + ext
    return name


def tame_ext(ext):
    """可执行/带宏的扩展名落盘时一律变 .bin，避免网页塞进来的可执行文件。"""
    ext = (ext or "").lower()
    if ext in RISKY_EXT:
        return ".bin"
    if not ext.isascii() or not ext.replace(".", "").isalnum() or len(ext) > 12:
        return ".bin"
    return ext


def unique_name(folder, stem, ext):
    name = stem + ext
    i = 1
    while os.path.exists(os.path.join(folder, name)):
        name = "%s_%d%s" % (stem, i, ext)
        i += 1
    return name


_scan_cache = {"t": 0.0, "data": None}


def scan_files(limit=400):
    """列出 接收 目录里的文件（新的在前）。1.5 秒内复用结果，避免多人轮询打满磁盘 IO。"""
    now = time.time()
    if _scan_cache["data"] is not None and now - _scan_cache["t"] < 1.5:
        return list(_scan_cache["data"])
    items = []
    if not os.path.isdir(RECV_ROOT):
        return items
    for day in os.listdir(RECV_ROOT):
        dpath = os.path.join(RECV_ROOT, day)
        if not os.path.isdir(dpath):
            continue
        try:
            names = os.listdir(dpath)
        except OSError:
            continue
        for fn in names:
            if fn.startswith(".incoming_") or fn.endswith(".tmp"):
                continue  # 未完成的临时文件不对外展示
            fp = os.path.join(dpath, fn)
            if not os.path.isfile(fp):
                continue
            try:
                st = os.stat(fp)
            except OSError:
                continue
            items.append((st.st_mtime, day, fn, st.st_size))
    # 同一秒内的多张照片 mtime 相同，加文件名做次级键保证顺序稳定
    items.sort(key=lambda it: (it[0], it[1], it[2]), reverse=True)
    out = []
    for mtime, day, fn, size in items[:limit]:
        ext = os.path.splitext(fn)[1].lower()
        rel = day + "/" + fn
        out.append(
            {
                "name": fn,
                "rel": rel,
                "size": size,
                "when": datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M"),
                "url": "/files/" + urllib.parse.quote(rel),
                "image": ext in IMAGE_EXT,
                "video": ext in VIDEO_EXT,
            }
        )
    _scan_cache["data"] = out
    _scan_cache["t"] = time.time()
    return list(out)


def bump_scan():
    """新增文件后立刻让列表缓存失效，手机上不用等下一轮。"""
    _scan_cache["data"] = None
    _scan_cache["t"] = 0.0


def refresh_stats():
    files = scan_files()
    with _state_lock:
        _stats["count"] = len(files)
        _stats["last"] = files[0]["name"] if files else ""
    return _stats["count"], _stats["last"]


# -------------------------------------------------- 电脑 → 手机（取件式待下载队列）

_push_lock = threading.Lock()
_pushed = []  # 进程退出即清空，不落盘
_push_seq = [0]


def add_push(paths, root_label=None):
    """把电脑上的文件登记进待下载队列，返回实际新增的条数（有总量上限）。"""
    added = 0
    with _push_lock:
        known = {x["path"] for x in _pushed}
        for raw in paths:
            if len(_pushed) >= MAX_PUSH_ITEMS:
                break
            try:
                ap = os.path.abspath(raw)
            except (OSError, ValueError):
                continue
            if not os.path.isfile(ap) or ap in known:
                continue
            try:
                size = os.path.getsize(ap)
            except OSError:
                continue
            _push_seq[0] += 1
            name = os.path.basename(ap)
            rel = name
            if root_label:
                try:
                    rel = os.path.relpath(ap, root_label).replace("\\", "/")
                except ValueError:
                    rel = name
            _pushed.append(
                {
                    "id": "p%d" % _push_seq[0],
                    "name": name,
                    "rel": rel,
                    "path": ap,
                    "size": size,
                    "when": datetime.now().strftime("%H:%M"),
                    "hits": 0,
                    "last_at": "",
                    "status": "pending",
                    "done_at": "",
                    "fail_at": "",
                    "got": 0,
                    "segs": [],
                }
            )
            known.add(ap)
            added += 1
    return added


def list_pushed(include_done=True):
    """手机页只看没下完的（done 的不下发，页面里就消失）；电脑端看全部。"""
    with _push_lock:
        return [
            {
                "id": x["id"],
                "name": x["name"],
                "rel": x["rel"],
                "size": x["size"],
                "when": x["when"],
                "hits": x["hits"],
                "last_at": x["last_at"],
                "status": x["status"],
                "done_at": x["done_at"],
                "fail_at": x["fail_at"],
                "got": x["got"],
            }
            for x in _pushed
            if include_done or x["status"] != "done"
        ]


def take_pushed(pid):
    """把一条取出来准备发送；文件已不存在则顺手清掉并返回 None。"""
    with _push_lock:
        for i, x in enumerate(_pushed):
            if x["id"] == pid:
                if os.path.isfile(x["path"]):
                    return dict(x)
                del _pushed[i]
                return None
    return None


def _merge_seg(segs, s, e):
    """把新发出去的一段并进已覆盖区间，返回合并后的区间表。"""
    out = []
    for a, b in segs:
        if b + 1 < s or a - 1 > e:
            out.append((a, b))
        else:
            s = min(a, s)
            e = max(b, e)
    out.append((s, e))
    out.sort()
    return out


def note_bytes(pid, start, written, error=None):
    """报告一次发送实际覆盖到的字节，据此判定 待下载 / 中断 / 已下载。

    只有累计覆盖满 [0, size-1] 才算拿到；中途断线（error 非空）记「中断」。
    """
    with _push_lock:
        for x in _pushed:
            if x["id"] != pid:
                continue
            if written > 0:
                x["segs"] = _merge_seg(x["segs"], start, start + written - 1)
            covered = sum(b - a + 1 for a, b in x["segs"])
            x["got"] = min(covered, x["size"])
            full = (x["size"] > 0 and covered >= x["size"]
                    and x["segs"] and x["segs"][0][0] == 0)
            if full:
                x["status"] = "done"
                x["done_at"] = datetime.now().strftime("%H:%M")
                x["last_at"] = x["done_at"]
                x["fail_at"] = ""
                x["hits"] += 1
            elif error:
                x["status"] = "failed"
                x["fail_at"] = datetime.now().strftime("%H:%M")
            elif x["status"] == "failed" and covered < x["size"]:
                x["status"] = "failed"
            elif x["got"] > 0:
                x["status"] = "doing"
            return x["status"]
    return None


def clear_pushed():
    with _push_lock:
        n = len(_pushed)
        _pushed.clear()
    return n


def push_count():
    with _push_lock:
        return len(_pushed)


def expand_folder(folder):
    """递归列出文件夹里的文件，跳过隐藏项。"""
    out = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            if fn.startswith("."):
                continue
            out.append(os.path.join(dirpath, fn))
    out.sort()
    return out


def lan_ips():
    """返回本机可用于局域网访问的 IPv4 地址，主地址排最前。"""
    found = []
    # 默认路由出口地址，最可能是手机能连上的那个
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("223.5.5.5", 80))
        found.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    try:
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found:
                found.append(ip)
    except OSError:
        pass
    out = []
    for ip in found:
        if ip.startswith("127.") or ip == "0.0.0.0" or ip.startswith("169.254."):
            continue  # 回环与 APIPA 链路本地地址手机连不到
        out.append(ip)
    # 私有网段优先
    out.sort(key=lambda ip: 0 if ip.startswith(("192.168.", "10.", "172.")) else 1)
    return out


# ---------------------------------------------------------------- 网页

def res_dir():
    """打包后资源解压在 _MEIPASS，源码运行时就是项目目录。"""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", base_dir())
    return base_dir()


FALLBACK_PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>码传</title></head>
<body style="font:16px/1.6 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif;
background:#FFF7EF;color:#4A3B32;padding:28px 18px">
<h2 style="margin:0 0 8px">页面资源缺失</h2>
<p style="color:#9A8878">重新下载一份完整的码传就能恢复；你上传的文件不会受影响。</p>
<p><a href="/api/list" style="color:#4A3B32">查看已收到的文件</a></p>
</body></html>"""


def load_page():
    try:
        with open(os.path.join(res_dir(), "web", "index.html"), encoding="utf-8") as f:
            return f.read()
    except OSError as exc:
        log("page load failed: %s" % exc)
        return FALLBACK_PAGE


PAGE = load_page()


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "MaChuan/" + APP_VER
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    # --- 输出helper
    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    # --- 准入
    def _client_allowed(self):
        """默认只服务私有网段和本机：公共 Wi-Fi 上的陌生人拿不到你的文件。"""
        if not LAN_ONLY:
            return True
        host = self.client_address[0] if self.client_address else ""
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return False
        if ip.is_loopback:
            return True
        return ip.is_private and not ip.is_link_local

    def _write_allowed(self):
        """写操作要求同源 + 自定义头，挡掉其它网页偷偷往你电脑塞文件。"""
        origin = self.headers.get("Origin")
        if origin:
            host = self.headers.get("Host") or ""
            try:
                netloc = urllib.parse.urlsplit(origin).netloc
            except ValueError:
                return False
            if netloc and netloc != host:
                return False
        return self.headers.get(CSRF_HEADER) == "1"

    # --- GET
    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            if not self._client_allowed():
                self._send(403, "Forbidden：码传只在局域网内可访问")
                return
            if path in ("/", "/index.html"):
                self._send(200, PAGE, "text/html; charset=utf-8", {
                    "Content-Security-Policy":
                        "default-src 'self'; img-src 'self' data: blob:; "
                        "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                        "connect-src 'self'; media-src 'self'",
                    "X-Frame-Options": "DENY",
                })
            elif path == "/api/list":
                self._json({"files": scan_files()})
            elif path == "/api/pushed":
                self._json({"files": list_pushed(include_done=False)})
            elif path.startswith("/push/"):
                self._serve_push(path[len("/push/"):])
            elif path.startswith("/files/"):
                self._serve_file(path[len("/files/"):])
            elif path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
            else:
                self._send(404, "Not Found")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # 任何意外都不让服务线程带着 traceback 死掉
            log("GET %s failed: %s" % (path, exc))
            try:
                self._send(500, "Internal Error")
            except Exception:
                pass

    do_HEAD = do_GET

    def _send_path(self, real, download_name=None, on_complete=None):
        """流式发送一个文件，支持 Range；整份发完时回调 on_complete。"""
        try:
            size = os.path.getsize(real)
        except OSError:
            self._send(404, "Not Found")
            return
        ctype = mimetypes.guess_type(real)[0] or "application/octet-stream"
        # html / svg / xml / js 一律当二进制附件发，避免被浏览器当页面执行
        risky = ctype.lower() in (
            "text/html", "application/xhtml+xml", "image/svg+xml",
            "application/xml", "text/xml", "application/javascript", "text/javascript",
        )
        if risky:
            ctype = "application/octet-stream"
            download_name = download_name or os.path.basename(real)
        rng = (self.headers.get("Range") or "")[:64]  # 超长 Range 头直接忽略
        start, end = 0, size - 1
        partial = False
        if rng.startswith("bytes="):
            spec = rng[6:].split(",")[0].strip()
            if "-" in spec:
                a, b = spec.split("-", 1)
                try:
                    if a.strip() == "" and b.strip().isdigit():
                        start = max(0, size - int(b))
                    else:
                        if a.strip().isdigit():
                            start = int(a)
                        if b.strip().isdigit():
                            end = min(size - 1, int(b))
                except (ValueError, OverflowError):
                    start, end = 0, size - 1
                if start > end or start >= size:
                    start, end = 0, size - 1
                else:
                    partial = True
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if partial:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        if download_name:
            ascii_name = download_name.encode("ascii", "ignore").decode("ascii") or "file"
            self.send_header(
                "Content-Disposition",
                "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                % (ascii_name, urllib.parse.quote(download_name)),
            )
        self.end_headers()
        res = {"start": start, "written": 0, "length": length,
               "size": size, "partial": partial, "error": None}
        if self.command == "HEAD":
            return res
        left = length
        try:
            with open(real, "rb") as f:
                f.seek(start)
                while left > 0:
                    chunk = f.read(min(CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    res["written"] += len(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            res["error"] = "连接被对方断开"
        except OSError as e:
            res["error"] = str(e)
        else:
            try:
                self.wfile.flush()
            except OSError:
                res["error"] = "连接被对方断开"
        if left == 0 and not partial and on_complete:
            on_complete()
        return res

    def _serve_file(self, rel):
        rel = rel.replace("\\", "/")
        parts = []
        for seg in rel.split("/"):
            if seg in ("", ".", ".."):
                continue
            parts.append(seg)
        if not parts:
            self._send(403, "Forbidden")
            return
        real = os.path.realpath(os.path.join(RECV_ROOT, *parts))
        root = os.path.realpath(RECV_ROOT)
        if not (real == root or real.startswith(root + os.sep)) or not os.path.isfile(real):
            self._send(404, "Not Found")
            return
        self._send_path(real)

    def _serve_push(self, pid):
        item = take_pushed(pid)
        if not item:
            self._send_not_found_page()
            return
        res = self._send_path(item["path"], download_name=item["name"])
        if not res:
            return
        if res["written"] > 0 or res["error"]:
            note_bytes(item["id"], res["start"], res["written"], res["error"])

    def _send_not_found_page(self):
        page = (
            "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<meta name=\"theme-color\" content=\"#FFF7EF\">"
            "<title>码传</title></head>"
            "<body style=\"margin:0;background:#FFF7EF;color:#4A3B32;"
            "font:16px/1.6 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif;"
            "padding:46px 24px\">"
            "<div style=\"max-width:420px;margin:0 auto;background:#FFFDFA;"
            "border:2px solid #F0E2D0;border-radius:22px;padding:26px 22px\">"
            "<h2 style=\"font-size:20px;margin:0 0 10px\">这个文件已经不在发送列表里了</h2>"
            "<p style=\"color:#9A8878;margin:0 0 18px\">可能是电脑端点了「清空」，"
            "或者源文件被移动、删除了。回到码传页面刷新一下，"
            "还留在列表里的其他文件照样能下。</p>"
            "<a href=\"/\" style=\"display:inline-block;background:#FFA98F;color:#fff;"
            "text-decoration:none;padding:13px 26px;border-radius:16px;font-weight:700;"
            "border:2.5px solid #4A3B32;box-shadow:0 4px 0 #4A3B32\">回到传输页面</a>"
            "</div></body></html>"
        )
        self._send(404, page, "text/html; charset=utf-8")

    # --- POST
    def do_POST(self):
        parsed = urllib.parse.urlsplit(self.path)
        try:
            if not self._client_allowed():
                self._send(403, "Forbidden：码传只在局域网内可访问")
                return
            if not self._write_allowed():
                self._send(403, "Forbidden：请从码传页面操作")
                return
            if parsed.path == "/api/pushed/clear":
                n = clear_pushed()
                self._json({"ok": True, "cleared": n})
                return
            if parsed.path != "/upload":
                self._send(404, "Not Found")
                return
            self._handle_upload(parsed)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            log("POST %s failed: %s" % (parsed.path, exc))
            try:
                self._send(500, "Internal Error")
            except Exception:
                pass

    def _handle_upload(self, parsed):
        qs = urllib.parse.parse_qs(parsed.query)
        raw_name = (qs.get("name") or ["file"])[0]
        try:
            mtime = float((qs.get("mtime") or ["0"])[0])
        except ValueError:
            mtime = 0.0
        if mtime > 1e12:
            mtime /= 1000.0
        now = time.time()
        if mtime <= 0:
            mtime = now
        # 拍摄时间可以被网页随便写，夹在 2000 年 ~ 明天之间，避免造出 9999 年的目录
        mtime = min(max(mtime, MTIME_MIN), now + MTIME_AHEAD)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._json({"ok": False, "error": "empty body"}, 400)
            return
        if length > MAX_UPLOAD:
            self.close_connection = True
            self._json({"ok": False, "error": "文件超过 8 GB 上限"}, 413)
            return

        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        name = safe_name(raw_name)
        stem, ext = os.path.splitext(name)
        if not ext:
            ext = mimetypes.guess_extension(ctype) or ".bin"
        ext = tame_ext(ext)
        if not stem:
            stem = "file"

        when = datetime.fromtimestamp(mtime)
        day = when.strftime("%Y-%m-%d")
        folder = os.path.join(RECV_ROOT, day)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            self._json({"ok": False, "error": str(exc)}, 500)
            return

        tmp = os.path.join(folder, ".incoming_%s.tmp" % uuid.uuid4().hex[:12])
        left = length
        ok = True
        try:
            with open(tmp, "wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(CHUNK, left))
                    if not chunk:
                        ok = False
                        break
                    f.write(chunk)
                    left -= len(chunk)
        except OSError:
            ok = False
        if not ok or left > 0:
            try:
                os.remove(tmp)
            except OSError:
                pass
            self._json({"ok": False, "error": "incomplete"}, 500)
            return

        final = unique_name(folder, when.strftime("%Y-%m-%d_%H%M%S"), ext.lower())
        target = os.path.join(folder, final)
        try:
            os.replace(tmp, target)
            os.utime(target, (mtime, mtime))
        except OSError as exc:
            self._json({"ok": False, "error": str(exc)}, 500)
            return

        bump_scan()

        with _state_lock:
            _stats["last"] = final
        refresh_stats()
        self._json({"ok": True, "name": final, "folder": day, "size": length})


# ---------------------------------------------------------------- 界面

def round_rect(cv, x1, y1, x2, y2, r, **kw):
    """tkinter 画圆角矩形（用平滑多边形近似），返回 item id。"""
    pts = [
        x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y1 + r, x2, y2 - r, x2, y2 - r, x2, y2, x2 - r, y2,
        x2 - r, y2, x1 + r, y2, x1 + r, y2, x1, y2, x1, y2 - r,
        x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1, x1 + r, y1,
    ]
    return cv.create_polygon(pts, smooth=True, splinesteps=24, **kw)


class StickerButton:
    """圆角贴纸按钮：实底 + 深棕描边 + 下沉阴影，按下会往下压。"""

    def __init__(self, master, text, command, fill, bg, font, fg="#FFFFFF",
                 ink="#4A3B32", shade=5, padx=22, height=46, radius=15, width=None):
        import tkinter as tk

        self.cv = tk.Canvas(master, bg=bg, highlightthickness=0, bd=0,
                            width=width or (font.measure(text) + padx * 2),
                            height=height + shade + 2)
        self._t = dict(text=text, fill=fill, fg=fg, ink=ink, shade=shade,
                       h=height, r=radius, font=font)
        self._cmd = command
        self._w = self.cv.winfo_reqwidth()
        self._paint(0)
        self.cv.bind("<Button-1>", self._down)
        self.cv.bind("<ButtonRelease-1>", self._up)
        self.cv.bind("<Enter>", lambda e: self.cv.configure(cursor="hand2"))
        self.cv.bind("<Leave>", lambda e: self.cv.configure(cursor=""))

    def pack(self, **kw):
        self.cv.pack(**kw)
        return self

    def _paint(self, dy):
        c = self.cv
        c.delete("all")
        t = self._t
        w = self._w
        h = t["h"]
        round_rect(c, 3, 3 + t["shade"], w - 3, h + t["shade"], t["r"],
                   fill=t["ink"], outline="", tags="sh")
        round_rect(c, 3, 3 + dy, w - 3, h + dy, t["r"],
                   fill=t["fill"], outline=t["ink"], width=2, tags="bd")
        c.create_text(w // 2, h // 2 + 3 + dy, text=t["text"], fill=t["fg"],
                      font=t["font"], tags="tx")

    def _down(self, _e):
        self._paint(4)

    def _up(self, _e):
        self._paint(0)
        if self._cmd:
            self._cmd()


def build_ui(ips, port):
    import tkinter as tk
    import tkinter.font as tkfont
    from PIL import Image, ImageDraw, ImageTk
    import qrcode

    BG, CARD = "#FFF7EF", "#FFFDFA"
    INK, INK2, LINE = "#4A3B32", "#9A8878", "#F0E2D0"
    PEACH, SKY, MINT = "#FFA98F", "#8FC7FF", "#6FD3B8"
    SHADE = "#E6D5C0"

    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    root = tk.Tk()
    root.title("%s %s" % (APP_NAME, APP_VER))
    root.configure(bg=BG)
    root.geometry("440x780")
    root.resizable(False, False)

    fam = "Microsoft YaHei UI"
    f_title = tkfont.Font(family=fam, size=18, weight="bold")
    f_body = tkfont.Font(family=fam, size=10)
    f_small = tkfont.Font(family=fam, size=9)
    f_btn = tkfont.Font(family=fam, size=11, weight="bold")
    f_addr = tkfont.Font(family="Consolas", size=12, weight="bold")

    # 窗口 / 任务栏图标（exe 图标另由 PyInstaller 打进去）
    # 注意：PhotoImage 自身不持有 Tk 引用，用完必须存进 root 的属性里，
    # 否则会被 Python 回收，标题栏和任务栏的图标就退回默认的小方块。
    logo_big = None
    art_dir = os.path.join(res_dir(), "assets")
    png_path = os.path.join(art_dir, "app.png")
    ico_path = os.path.join(art_dir, "app.ico")
    try:
        logo_big = ImageTk.PhotoImage(Image.open(png_path).resize((72, 72), Image.LANCZOS))
        root._logo = logo_big
    except Exception:
        logo_big = None

    got_ico = False
    try:
        # ico 里有多档尺寸，Windows 会挑最合适的一档画标题栏和任务栏，最清晰
        if os.path.exists(ico_path):
            root.iconbitmap(default=ico_path)
            got_ico = True
    except Exception:
        got_ico = False
    if not got_ico:
        try:
            root._icon = ImageTk.PhotoImage(Image.open(png_path).resize((64, 64), Image.LANCZOS))
            root.iconphoto(True, root._icon)
        except Exception:
            pass

    head = tk.Frame(root, bg=BG)
    head.pack(fill="x", padx=24, pady=(14, 0))
    if logo_big:
        tk.Label(head, image=logo_big, bg=BG).pack(side="left")
    box = tk.Frame(head, bg=BG)
    box.pack(side="left", padx=(10, 0))
    tk.Label(box, text="码传", bg=BG, fg=INK, font=f_title).pack(anchor="w")
    tk.Label(box, text="手机扫码，照片视频直接进电脑", bg=BG, fg=INK2, font=f_body).pack(anchor="w")

    state = {"ip": ips[0] if ips else "127.0.0.1", "img": None}

    def url_for(ip):
        return "http://%s:%d/" % (ip, port)

    # 二维码：直接用二维码像素画在白卡上，不做缩放，小屏手机也扫得清
    qr_holder = tk.Frame(root, bg=BG)
    qr_holder.pack(pady=(12, 0))
    qr_label = tk.Label(qr_holder, bg=BG, bd=0)
    qr_label.pack()

    def render_qr(side=268):
        # 留 2 个模块的静区，加卡片内边距 ≈ 4 个模块，老手机也扫得动
        qr = qrcode.QRCode(border=2, box_size=1, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(url_for(state["ip"]))
        qr.make(fit=True)
        n = qr.modules_count + 4
        box = max(2, (side - 34) // max(1, n))
        qr.box_size = box
        code = qr.make_image(fill_color="#372B24", back_color="#FFFFFF").convert("RGB")
        card = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        d = ImageDraw.Draw(card)
        d.rounded_rectangle([2, 2, side - 3, side - 3], radius=max(16, side // 9),
                            fill=(255, 253, 250, 255), outline=INK, width=3)
        x = (side - code.width) // 2
        y = (side - code.height) // 2
        card.paste(code, (x, y))
        state["img"] = ImageTk.PhotoImage(card)
        qr_label.configure(image=state["img"])

    # 地址卡
    acard = tk.Frame(root, bg=CARD, highlightbackground=LINE, highlightthickness=2)
    acard.pack(fill="x", padx=24, pady=(12, 0))
    arow = tk.Frame(acard, bg=CARD)
    arow.pack(fill="x", padx=14, pady=(10, 6))
    tk.Label(arow, text="手机浏览器打开", bg=CARD, fg=INK2, font=f_small).pack(anchor="w")
    addr_var = tk.StringVar()

    def copy_addr():
        root.clipboard_clear()
        root.clipboard_append(addr_var.get())
        hint_var.set("地址已复制到剪贴板")

    StickerButton(arow, "复制", copy_addr, SKY, CARD, f_small, fg=INK,
                  shade=3, padx=14, height=28, radius=10).pack(side="right")
    tk.Label(arow, textvariable=addr_var, bg=CARD, fg=INK, font=f_addr).pack(side="left")

    ip_var = None
    if len(ips) > 1:
        sel = tk.Frame(acard, bg=CARD)
        sel.pack(fill="x", padx=14, pady=(0, 8))
        tk.Label(sel, text="连不上就换个地址", bg=CARD, fg=INK2, font=f_small).pack(side="left")
        ip_var = tk.StringVar(value=state["ip"])
        opt = tk.OptionMenu(sel, ip_var, *ips)
        opt.configure(bg=CARD, fg=INK, font=f_small, bd=0, relief="flat",
                      highlightthickness=0, activebackground=SHADE, activeforeground=INK)
        opt["menu"].configure(bg=CARD, fg=INK, font=f_small)
        opt.pack(side="right")

    def render_addr():
        addr_var.set(url_for(state["ip"]))
        render_qr()

    def on_ip(*_):
        state["ip"] = ip_var.get()
        render_addr()

    if ip_var is not None:
        ip_var.trace_add("write", on_ip)

    # 存储卡
    fcard = tk.Frame(root, bg=CARD, highlightbackground=LINE, highlightthickness=2)
    fcard.pack(fill="x", padx=24, pady=(8, 0))
    frow = tk.Frame(fcard, bg=CARD)
    frow.pack(fill="x", padx=14, pady=9)
    tk.Label(frow, text="存到", bg=CARD, fg=INK2, font=f_small).pack(side="left")
    tk.Label(frow, text=RECV_ROOT, bg=CARD, fg=INK, font=f_small).pack(side="left", padx=(8, 0))
    StickerButton(frow, "打开", lambda: os.startfile(RECV_ROOT), SKY, CARD, f_small,
                  fg=INK, shade=3, padx=14, height=28, radius=10).pack(side="right")

    hint_var = tk.StringVar(value="")

    def send_files():
        from tkinter import filedialog

        picked = filedialog.askopenfilenames(title="选择要发到手机的文件", parent=root)
        if not picked:
            return
        n = add_push(list(picked))
        if n:
            hint_var.set("已加入 %d 个文件，手机上点「下载」" % n)
        elif len(_pushed) >= MAX_PUSH_ITEMS:
            hint_var.set("待发送列表满了（上限 %d 个），先清空再发" % MAX_PUSH_ITEMS)
        else:
            hint_var.set("这些文件已经在待下载列表里")

    def send_folder():
        from tkinter import filedialog

        folder = filedialog.askdirectory(title="选择要发到手机的文件夹", parent=root, mustexist=True)
        if not folder:
            return
        paths = expand_folder(folder)
        if not paths:
            hint_var.set("这个文件夹里没有可发送的文件")
            return
        n = add_push(paths, root_label=folder)
        hint_var.set("已加入 %d 个文件（含子目录）" % n)

    act = tk.Frame(root, bg=BG)
    act.pack(pady=(14, 0))
    StickerButton(act, "发送给手机", send_files, PEACH, BG, f_btn,
                  shade=5, padx=24, height=46).pack(side="left")
    StickerButton(act, "整个文件夹", send_folder, "#FFFFFF", BG, f_btn,
                  fg=INK, shade=5, padx=22, height=46).pack(side="left", padx=(12, 0))

    count_var = tk.StringVar(value="已收到 0 个文件")
    tk.Label(root, textvariable=count_var, bg=BG, fg=INK, font=f_btn).pack(pady=(16, 0))
    last_var = tk.StringVar(value="")
    tk.Label(root, textvariable=last_var, bg=BG, fg=INK2, font=f_small).pack()

    push_var = tk.StringVar(value="")
    tk.Label(root, textvariable=push_var, bg=BG, fg="#C98A2E", font=f_small).pack(pady=(6, 0))

    def fmt_size(n):
        v = float(n)
        for u in ("B", "KB", "MB", "GB"):
            if v < 1024 or u == "GB":
                return ("%d %s" % (v, u)) if u == "B" else ("%.1f %s" % (v, u))
            v /= 1024.0
        return "?"

    phead = tk.Frame(root, bg=BG)
    phead.pack(fill="x", padx=24, pady=(6, 0))
    tk.Label(phead, text="已发给手机的文件", bg=BG, fg=INK2, font=f_small).pack(side="left")

    pw = tk.Frame(root, bg=CARD, highlightbackground=LINE, highlightthickness=2)
    pw.pack(fill="x", padx=24, pady=(4, 0))
    plist = tk.Listbox(
        pw, height=3, bg=CARD, fg=INK, font=f_small, bd=0, relief="flat",
        highlightthickness=0, activestyle="none", selectbackground="#FFF1E2",
        selectforeground=INK, exportselection=False,
    )
    psb = tk.Scrollbar(pw, orient="vertical", command=plist.yview)
    psb.configure(width=9, bd=0, relief="flat", troughcolor=CARD, bg=LINE,
                  activebackground=SHADE, highlightthickness=0)
    plist.configure(yscrollcommand=psb.set)
    plist.pack(side="left", fill="x", expand=True, padx=(10, 0), pady=7)
    psb.pack(side="right", fill="y", pady=7, padx=(0, 2))

    def clear_list():
        n = clear_pushed()
        hint_var.set(("已清空 %d 条发送记录" % n) if n else "")
        refresh_push_list()

    StickerButton(phead, "清空", clear_list, "#FFFFFF", BG, f_small, fg=INK2,
                  shade=3, padx=12, height=26, radius=9).pack(side="right")

    def refresh_push_list():
        items = list_pushed()
        left = sum(1 for x in items if x["status"] != "done")
        push_var.set(("已发给手机 %d 个 · 还有 %d 个没取走" % (len(items), left)) if items else "")
        try:
            plist.delete(0, "end")
        except Exception:
            return
        if not items:
            plist.insert("end", "  还没有发送过文件")
            return
        for it in items:
            pc = (int(round(it["got"] * 100.0 / it["size"])) if it["size"] else 0)
            if it["status"] == "done":
                mark = "已下载 " + it["done_at"]
            elif it["status"] == "failed":
                mark = "中断 %s · 已发 %d%%" % (it["fail_at"], pc)
            elif it["got"] > 0:
                mark = "传输中 · 已发 %d%%" % pc
            else:
                mark = "待下载"
            plist.insert("end", "  %s  ·  %s  ·  %s" % (it["name"], fmt_size(it["size"]), mark))

    tk.Label(root, textvariable=hint_var, bg=BG, fg="#C98A2E", font=f_small).pack(pady=(6, 0))

    tk.Label(
        root,
        text="手机和电脑连同一个 Wi-Fi 即可；没有路由器就让手机开热点、电脑连上。\n"
             "首次运行若弹出 Windows 防火墙提示，请勾选专用网络并点「允许访问」，\n否则手机打不开这个网页。",
        bg=BG, fg="#C0AE9B", font=f_small, justify="center",
    ).pack(side="bottom", pady=12)

    render_addr()
    root.update_idletasks()
    w = max(440, root.winfo_reqwidth() + 6)
    h = root.winfo_reqheight() + 6
    avail = root.winfo_screenheight() - 90
    if h > avail:  # 小屏幕上把二维码收小一档，保证底部提示不被挤掉
        render_qr(196)
        root.update_idletasks()
        h = min(root.winfo_reqheight() + 6, avail)
    root.geometry("%dx%d" % (w, h))

    def tick():
        try:
            n, last = refresh_stats()
            count_var.set("已收到 %d 个文件" % n)
            last_var.set(("最近：" + last) if last else "")
            refresh_push_list()
        except Exception:
            pass
        root.after(1500, tick)

    tick()

    def on_close():
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    return root

# ---------------------------------------------------------------- 启动

def pick_port(start=DEFAULT_PORT):
    for p in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", p))
                return p
            except OSError:
                continue
    return 0


def log(msg):
    """写运行日志，超过 1 MB 就轮转一份 .1，避免无限增长。"""
    path = os.path.join(base_dir(), APP_NAME + ".log")
    try:
        if os.path.isfile(path) and os.path.getsize(path) > 1024 * 1024:
            try:
                os.replace(path, path + ".1")
            except OSError:
                pass
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


class BoundedServer(ThreadingHTTPServer):
    """限制并发连接数：超出的直接回 503，防止有人开几百条连接把机器拖死。"""

    daemon_threads = True
    request_queue_size = 32

    def __init__(self, addr, handler, max_workers=MAX_CONCURRENT):
        super().__init__(addr, handler)
        self._slots = threading.Semaphore(max_workers)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Content-Length: 0\r\nConnection: close\r\n\r\n"
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        threading.Thread(target=self._run, args=(request, client_address), daemon=True).start()

    def _run(self, request, client_address):
        try:
            self.process_request_thread(request, client_address)
        finally:
            self._slots.release()


def make_server(port, host="0.0.0.0"):
    return BoundedServer((host, port), Handler)


_mutex = None


def focus_existing():
    """把已经在跑的码传窗口提到前台。"""
    try:
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        found = []
        buf = ctypes.create_unicode_buffer(256)
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                user32.GetWindowTextW(hwnd, buf, 256)
                if APP_NAME in buf.value:
                    found.append(hwnd)
            return True

        user32.EnumWindows(EnumProc(cb), 0)
        if found:
            user32.ShowWindow(found[0], 9)
            user32.SetForegroundWindow(found[0])
            return True
        user32.MessageBoxW(None, "码传已经在运行了，看任务栏。", APP_NAME, 0x40)
    except Exception:
        pass
    return False


def single_instance():
    """同一时间只跑一个码传；重复双击就把已有窗口提到前面。"""
    global _mutex
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, "MaChuan_SingleInstance_v1")
        if handle and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            focus_existing()
            return False
        _mutex = handle
    except Exception:
        pass
    return True


def clean_stale_tmp():
    """启动时清掉上次中断留下的临时文件（此时不可能有进行中的上传）。"""
    if not os.path.isdir(RECV_ROOT):
        return
    for day in os.listdir(RECV_ROOT):
        dpath = os.path.join(RECV_ROOT, day)
        if not os.path.isdir(dpath):
            continue
        try:
            names = os.listdir(dpath)
        except OSError:
            continue
        for fn in names:
            if fn.startswith(".incoming_") and fn.endswith(".tmp"):
                try:
                    os.remove(os.path.join(dpath, fn))
                except OSError:
                    pass


def set_app_id():
    """给进程一个独立 AppUserModelID，任务栏才会当成独立程序、用我们自己的图标和分组。"""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FoxbiStudio.MaChuan")
    except Exception:
        pass


def main():
    set_app_id()
    if not single_instance():
        return 0
    os.makedirs(RECV_ROOT, exist_ok=True)
    clean_stale_tmp()
    port = pick_port()
    if not port:
        log("no free port")
        focus_error("8899-8918 端口都被占用了，码传起不来。")
        return 1
    ips = lan_ips()
    if not ips:
        ips = ["127.0.0.1"]

    httpd = None
    try:
        httpd = make_server(port)
    except OSError as exc:
        log("bind failed: %s" % exc)
        focus_error("监听端口失败：%s" % exc)
        return 1
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    log("listening on 0.0.0.0:%d ips=%s root=%s ver=%s" % (port, ",".join(ips), RECV_ROOT, APP_VER))

    root = build_ui(ips, port)
    root.mainloop()
    try:
        httpd.shutdown()
        httpd.server_close()
    except Exception:
        pass
    return 0


def focus_error(text):
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10)
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
