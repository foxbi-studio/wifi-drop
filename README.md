# 码传 · MaChuan

> 电脑上双击一个 exe，手机扫一下码，照片和视频就进电脑了。
> 不装 App、不注册、不过云、不要口令，只想少几步。

![platform](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-8FC7FF?style=flat-square)
![python](https://img.shields.io/badge/python-3.13-FFA98F?style=flat-square)
![size](https://img.shields.io/badge/exe-~21%20MB-6FD3B8?style=flat-square)
![license](https://img.shields.io/badge/license-MIT-4A3B32?style=flat-square)

## 界面

电脑端（左）只做三件事：给出二维码、告诉你文件存哪儿、把要发的东西排成队。手机端（右）是扫码即开的网页，上半屏上传，下半屏接电脑发来的文件。

| 电脑端 | 手机网页端 |
| :---: | :---: |
| <img src="screenshots/desktop.png" width="330" alt="电脑端窗口"> | <img src="screenshots/phone.png" width="300" alt="手机网页"> |

图里不是摆拍的空状态：电脑端已收到 4 个文件、待发送列表同时挂着「已下载 22:31 / 传输中 · 已发 42% / 待下载」三种状态；手机页上那条 `产品演示.mp4` 是**下载中途断了**，所以它留在页面上并标着「没下完 · 已发 42%」，而已经下完的 `报价单.pdf` 已经从页面消失——这是本程序对「传没传丢」的态度：成功就消失，失败就留在原地等你再点一次。

## 它解决什么

把手机里的照片传到电脑，常见做法要么装客户端（两边都要装），要么插线，要么先用聊天软件发给自己。

| | 插数据线 | 聊天软件发自己 | LocalSend | 码传 |
| --- | --- | --- | --- | --- |
| 手机要装东西 | 不用 | 要装 App | 要装客户端 | **不用，浏览器扫码** |
| 电脑要装东西 | 不用 | 要装客户端 | 要装客户端 | **一个 exe，双击** |
| 走不走服务器 | 不走 | 走 | 不走 | **不走** |
| 要账号吗 | 不要 | 要 | 不要 | **不要** |
| 传丢看得出来吗 | — | 要翻聊天记录 | 客户端内有记录 | **失败条目留在网页上标着已发百分比** |

典型场景：家里给电脑导一趟手机相册、活动现场把手机素材归到电脑、临时换机先把东西挪过去、开会时把手上的文件甩给旁边那台电脑。

## 特点

- **单文件 exe**：双击就跑，不写注册表、不装服务，删掉即卸载。
- **手机零安装**：扫码即用的网页，Android Chrome / Edge 实测通过，iOS Safari 未实测。
- **双向**：手机 → 电脑上传；电脑 → 手机下载。
- **不经过任何服务器**：没有账号、没有云端中转，数据只在你的局域网里。
- **落盘有秩序**：`接收/2026-12-31/2026-12-31_143002.jpg`，按拍摄时间归日，同秒重名自动加 `_1`。
- **大文件不爆内存**：1 MB 分块流式写入，落盘先写临时文件再 `os.replace` 原子改名；实测传 984 MB 视频，进程内存稳定在 55 MB 上下。
- **不会传丢也不知道**：没下成或中途断掉的条目会留在手机页上，标着「上次中断 22:33 · 已发 37%」，再点一次就行；下成功的自动从页面消失。
- **手机页面上能看到电脑里收到了什么**：缩略图、大小、时间都有，点一下直接在浏览器里看/播。

## 四步用起来

1. 打包一次（见下方「从源码构建」），得到 `dist\码传.exe`。
2. 双击 `码传.exe`，Windows 防火墙弹窗选「允许访问」（只需专用网络）。
3. 手机连**同一个 Wi-Fi**，扫窗口里的二维码。
4. 网页里点「传照片 / 视频 给电脑」多选，进度条走完就落进电脑的 `接收\` 目录。

> 手机打不开页面？见下方「常见问题」。

## 界面说明

**电脑端**

- 左上角标题、二维码、当前访问地址（点「复制地址」可发给别人）。
- 存储位置卡：显示 `接收` 目录的真实路径，「打开文件夹」直接跳资源管理器。
- 「发送给手机」：选文件后这些条目出现在手机网页的「电脑发来的」里，手机点一下才下载（不自动推、不建连接）。
- 「整个文件夹」：把文件夹里的文件逐个加进队列（不打包成 zip，手机端能看到每个文件）。
- 文件列表会标状态：`待下载` / `传输中 · 已发 42%` / `已下载 22:31` / `中断 22:33 · 已发 37%`。

**手机网页**

- 上方是上传区（多选、进度条、失败可重试）。
- 中间「电脑发来的」是电脑推过来的文件，每条一个下载按钮；下完即从页面消失，没下成会留着重试。
- 下方「电脑里已收到」列出电脑当前收到的文件，可按缩略图翻一遍。
- 页面切到后台会暂停轮询，省电。

## 安全设计

这个程序会把电脑的一个目录暴露给局域网，所以下面这些不是可选项：

| 措施 | 作用 |
| --- | --- |
| 仅私有网段 | 只接受本机与 RFC1918 私网来源，其他一律 403；排除 link-local |
| 自定义请求头 `X-MaChuan` | 写操作（上传、清空队列）必须带该头，普通网页的跨站表单带不上，挡 CSRF |
| Origin 同源校验 | 跨站来源的写请求直接 403 |
| 危险扩展名改写 | `.exe/.bat/.ps1/.docm/...` 落到磁盘时改成 `.bin`，避免「网页塞过来的可执行文件」 |
| 文件名净化 | 去掉路径、非法字符、控制符与 RTL 伪装字符（`照片\u202egnp.exe` 这类） |
| 下载强制附件 | `/files/` 一律 `application/octet-stream` + `attachment`，不让浏览器把上传的 html/svg 当页面执行 |
| 安全响应头 | `X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer`、首页 `CSP` 与 `X-Frame-Options: DENY` |
| 并发与队列上限 | 同时 24 个连接（超出回 503）、推送队列 3000 条；上传不设单文件大小上限 |
| 时间戳夹取 | 客户端给的 mtime 夹在 2000-01-01 ~ 现在+1 天，不能伪造出 9999 年的目录 |
| Range 头限制 | 头长度截断、非法数字回退全量，避免解析异常打挂线程 |
| 单实例 | 重复双击不会起两个服务、抢同一个端口，已启动的窗口会被提到前台 |
| 日志轮转 | 超过 1 MB 自动轮转成 `.1`，不会塞满磁盘 |

**它不做什么**：不做传输加密（同一局域网内的明文 HTTP）、不做账号与权限分级、不开放给公网。请只在你自己信得过的 Wi-Fi 下使用；咖啡馆、酒店、公司访客网络这类共享环境不要开。

## 自测

```powershell
& .\.venv\Scripts\python.exe .\selftest.py
```

66 项覆盖：落盘规则与重名、分块写入与 `os.replace` 原子落盘、Range 下载与断线记账、成功即从手机列表消失、危险扩展名改写、RTL 伪装字符剥离、伪造 mtime 夹取、缺自定义头 403、跨站 Origin 403、html 只能当附件下载、超长 Range 被忽略、nosniff/CSP 存在、并发上限与队列上限等。

## 从源码构建

需要 Python 3.11+（开发环境为 3.13.9）与 PowerShell 7。

```powershell
cd D:\wifi-drop
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
& .\build.ps1
```

产物是 `dist\码传.exe`（单文件，约 21 MB）。`build.ps1` 会把 `web/`（手机页面）和 `assets/`（图标）一起打进 exe；图标缺失时自动跳过 `--icon`，并顺手把桌面快捷方式的图标指正。

> 用 Windows PowerShell 5.1 跑 `build.ps1` 可能因文件编码报解析错误，请用 pwsh 7。另外不要写成 `& .\build.ps1 | Select-Object -First 3`，管道提前关闭会打断 PyInstaller。

## 目录结构

```
main.py                 主程序：HTTP 服务 + tkinter 窗口
web/index.html          手机端页面（可爱浅色，独立文件便于改样式）
assets/app.ico          应用图标（16~256 多尺寸）
assets/app.png          512px 透明贴纸图
assets/icon_src.png     图标原图
assets/make_icon.py     从原图生成透明 PNG 与 ICO
build.ps1               一键打包单文件 exe
selftest.py             66 项自测
tools/make_shots.py     生成 README 截图（造数据 → 截图 → 清理）
tools/make-shortcut.ps1 建/修桌面快捷方式，图标指向 assets\app.ico
tools/                  其余手工验收脚本（断线复现 / 内存压测 / 截图）
screenshots/            README 用的界面截图
DEVLOG.md               开发日志，按轮次记录每次改动与踩坑
```

## 常见问题

**手机打不开页面**

1. 确认手机连的是同一个 Wi-Fi（不是移动数据，也不是访客网络 / 开了 AP 隔离的访客 Wi-Fi）。
2. 确认 Windows 防火墙放行了 `码传.exe`（第一次运行时的弹窗里勾「专用网络」）。公司电脑可能被组策略拦住。
3. 电脑装了 VPN 或多网卡时，二维码里的地址可能是错的：在窗口里点「复制地址」会复制当前首选地址，必要时手动换成 `192.168.x.x`。
4. 手机浏览器如果提示证书或"不安全"，点继续——本地服务是普通 HTTP，没有证书。

**扫了码但一直转圈**：多半是端口被占用或走了代理。程序会自动从 8899 往上试 20 个端口，窗口上显示的地址就是真实地址；手机端如果有全局代理，把它关掉。

**下载到一半失败**：条目会留在手机页，显示「没下完 / 上次中断 · 已发 x%」，再点一次是从头传（浏览器端不做断点续传），局域网内重传一般很快。

**杀毒软件报毒**：PyInstaller onefile 打包的程序常见误报，可自行用源码运行或把 exe 加入白名单。

**桌面快捷方式显示成空白程序图标**：快捷方式的图标要直接指向 `assets\app.ico`，不能指 `码传.exe,0`（PyInstaller 打进去的图标组 ID 是 1，取 0 取不到，Windows 就退回空白程序图标）。跑一次下面的命令会自动建好或修正：

```powershell
& .\tools\make-shortcut.ps1
```

## 已知限制

- 只在 Windows 上跑（tkinter + Windows 防火墙行为）。手机端是网页，不限系统。
- 必须在同一局域网；不支持外网、不支持跨网段。
- 传输是明文 HTTP，没有加密。
- 上传不设单文件大小上限，磁盘写满时会失败（日志里会记一笔）。
- 电脑 → 手机是「手机点一下才下载」，不是自动推送。
- 文件夹是逐个文件列出，不打包。

## English

MaChuan ("code transfer") is a tiny Windows app that turns your PC into a one-shot file drop for phones. Run the exe, scan the QR code with your phone on the same Wi-Fi, and upload photos/videos from the browser — no app, no account, no cloud. It also lets you queue files on the PC and download them from the phone. Files land in `接收/YYYY-MM-DD/`. MIT licensed, Windows 10/11 only.

## License

MIT © 2026 foxbi-studio
