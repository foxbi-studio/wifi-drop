# 码传 开发日志

## 2026-12-31 初次立项与实现

**目标**：双击一个 exe，手机扫码把照片视频传进电脑。手机端不装 App、不注册、不过云。

**需求确认（用户答复）**
- 手机：荣耀 X30 Max（Android）
- 手机端形态：扫码开网页，不装 App
- 电脑端形态：单文件 exe，双击就用
- 主要用途：手机 → 电脑的照片和视频
- 接收目录：exe 同级的「接收」文件夹
- 口令：不要，同一 Wi-Fi 内可连即可

**明确不做**：Wi-Fi Direct 底层 P2P、手机原生 App、账号体系、云中转、断点续传、传输加密。

**实现要点**
- `main.py` 单文件：`ThreadingHTTPServer` 提供网页与上传接口，tkinter 出窗口 + qrcode 出码，Pillow 缩放。
- 上传走 `POST /upload?name=&mtime=`，请求体即文件原始字节，前端用 XHR 直传，能拿到逐文件进度。
- 落盘：`接收/YYYY-MM-DD/YYYY-MM-DD_HHMMSS.ext`，时间取文件 `lastModified`；同秒重名自动加 `_1`。
- 1 MB 分块流式写入临时文件，完成后 `os.replace` 原子改名，再 `os.utime` 还原拍摄时间。
- 文件名净化：去路径分隔符与非法字符，防 `../` 穿越。
- `/files/<rel>` 做了 realpath 校验，限定在接收目录内；支持 Range，手机浏览器能直接播放视频。
- 多网卡时窗口给出地址下拉框，主地址取默认路由出口 IP。
- 运行日志写 exe 同级 `码传.log`。

**验收结果**
- `selftest.py`：26 项全过（首页、上传、命名、日期目录、MD5 一致、同秒重名、中文名视频、注入净化、列表顺序稳定、下载长度、Range 206、路径穿越 404、空 body 400、统计计数）。
- `memtest.py` / `qa_mem.py`：独立进程实测，推 400 MB 视频，服务端工作集稳定 7.5 MB 不变，约 260 MB/s，文件字节数完全一致。
- 打包：PyInstaller 单文件 + windowed，输出 `dist\码传.exe`。

**实机联调（用户手机真实上传）**
- 192.168.1.2 扫码上传一段 mp4，1031776130 字节（984 MB），全程约 55 秒、18 MB/s。
- 落盘为 `接收\2026-12-31\2026-12-31_162734.mp4`：命名取视频自身的 lastModified（16:27:34），不是上传时间。
- 传输期间 exe 进程工作集 53.6 MB，没随文件大小增长，与 400 MB 压测结论一致。
- 顺带暴露并修掉的问题：
  - 传输中断会留下 `.incoming_*.tmp`，此前会被列表读出来；现在 `scan_files` 跳过 `.tmp`，并在启动时 `clean_stale_tmp()` 清理。
  - 手机网页右侧链接被挤出可视区，改成整行可点 + `›` 指示，并为窄屏加了 `overflow-x` 与 `min-width:0` 保护。
  - 无头浏览器截图在 360/400 px 下右边缘被切，排查为 Windows 最小窗口宽度把布局撑到 500 px，不是页面问题；截图统一用 500 px 出图。
  - 窗口按内容自适应尺寸：先填地址再 `update_idletasks` 取需求宽高，避免长 IP 被裁。

**交付物**
- `dist\码传.exe`（17.8 MB，单文件、免安装）
- `screenshots\电脑端窗口.png`、`screenshots\手机网页.png`
- `selftest.py`（26 项接口自测）、`qa_mem.py`（大文件内存压测）、`build.ps1`（一键出包）

## 2026-12-31 第二轮：桌面快捷方式 + 电脑 → 手机

**需求（用户答复）**
- 电脑端入口：窗口里加「发送给手机」按钮
- 文件夹：按原样逐个列出，不压缩成 zip
- 取件策略：手机下载完成后从列表消失（取件式）

**实现**
- 进程内待取件队列 `_pushed`，不落盘、退出即清空；`add_push` / `list_pushed` / `take_pushed` / `drop_pushed` / `push_count` / `expand_folder`。
- 同路径重复登记自动跳过，避免同一条目出现两份。
- 新增 `GET /api/pushed`、`GET /push/<id>`。把原 `_serve_file` 拆成通用 `_send_path(real, download_name, on_complete)`，Range 与 `Content-Disposition` 都在其中处理。
- 取件判定：**只有完整 200 传输写完才调用 `drop_pushed`**；206 Range 请求不销毁条目，避免手机分段播放视频时把条目误删。
- 源文件在手机取件前被删掉，`take_pushed` 会顺手清掉该条目并回 404。
- 网页新增「电脑发来的」区块：文件名 + 大小 + 子目录相对路径 + 下载按钮；点下载后本行立即消失，再拉一次接口对齐真实状态。轮询从单一 `loadList` 改为 3 秒同时拉两个接口。
- 桌面快捷方式：`C:\Users\qq345\Desktop\码传.lnk` → `dist\码传.exe`，起始位置设为 dist，图标取 exe 内置。

**验收**
- `selftest.py` 扩到 40 项全过，新增覆盖：文件夹递归展开、重复登记去重、子目录相对路径、下载内容 MD5、`Content-Disposition`、取完即消失、已取走再取 404、Range 不销毁条目、源文件被删自动清条目。
- 独立端口实例塞 3 个文件（含 128 MB 视频、带子目录），渲染「电脑发来的」区块截图核对，相对路径与大小显示正确。
- 窗口自适应后 447x833，两个按钮未被裁。

**注意**
- 取证截图时误把用户文件对话框的画面也拍进全屏截图，该图已立刻删除、不再保留或展示；后续取证改用按窗口句柄或独立实例渲染，不再用全屏截图。



## 2026-12-31 第三轮：修多文件下载 404 / 中断即丢失

**报障**（iPad）
- 同时点两个文件的下载，前一个被冲断；iPad 浏览器里也没有下载记录。
- 手机/平板浏览器页面变成 404，重新扫码后才能继续下载。

**复现结论**（`qa_repro.py`）
- 同一 `/push/<id>` 连续请求：第 1 次 200，第 2 次 404，第 3 次 404，队列只剩 1 条。
- 只读 277 字节就断开连接，服务端仍判「发送完成」，条目被删，重下 404。

**根因**
1. 把「字节写进 socket」当成「用户已拿到」。TCP 写成功只代表进了系统缓冲，小文件能一次塞进缓冲区，客户端明明断了服务端也返回成功，于是走到 `drop_pushed`。
2. 前端用 `location.href` 触发下载，浏览器对 attachment 常请求两次（导航一次、下载器补发一次），第二次撞上已删条目回 404；而 404 是纯文本，把整页顶成 Not Found。
3. 所以单个 984 MB 视频没出事（第一次传不完、条目还在），多选小照片反而必崩。

**改动**
- 服务端不再「发完即删」：`drop_pushed` 删除，改为 `mark_hit(pid)`（hits+1、记 `last_at`），条目一律保留到用户主动清空或退出程序。
- `/push/<id>` 变幂等：保留期内重复请求都返回 200，浏览器补发不再 404。
- 找不到条目时返回中文提示页（`_send_not_found_page`，带「回到传输页面」按钮），不再是裸 `Not Found` 文本。
- 新增 `POST /api/pushed/clear`（清空发送记录）。
- 前端：`<button>` + `location.href` 改为 `<a download>` + `href=/push/<id>`，点击不再导航、不再删行；每条固定显示「大小 · 待下载 / 已下载过 HH:MM · 子目录」，按钮文案在「下载 / 重下」间切换，点完立刻变「下载中…」并 2.5 秒后回拉状态。
- 区块加提示文案：没下成功或中途断了，回这一页再点一次即可，条目不会消失。
- 电脑端窗口新增「已发给手机的文件」列表（Listbox，3 行高）+ 清空按钮；计数改为「已发给手机 N 个，其中 M 个下载过」，每条显示 `文件名 · 大小 · 待下载/已下载 HH:MM`。
- 布局：窗口 447x833 → 447x928（屏幕 2560x1600，余量充足）。

**验收**
- `selftest.py` 45 项全过。删掉与新语义冲突的 3 条（取完即消失、再取 404、Range 后仅剩 1 条），新增：下载后条目仍留列表、记录 hits/last_at、同一地址重复下载不 404、重复下载累计次数、Range 后条目仍在、404 为中文提示页、清空接口、清空后列表为空。
- `qa_repro.py` 复跑：[A] 连续 3 次请求全部 200，队列 2 条不动；[B] 断开 277 字节后条目仍在，重下 200。
- 窗口截图改用 `qa_shot.py`（按窗口句柄 `PrintWindow` + PW_RENDERFULLCONTENT），不抓桌面，杜绝再拍到用户其他窗口；`qa_shot_page.py` 用独立端口实例 + Edge headless 500 宽渲染手机页。
- 新增 `screenshots\电脑端窗口.png`（447x928）、`screenshots\手机网页-可重下.png`（500x900）。

**注意**
- `dist\接收` 目录当前为空：之前那条 984 MB 的 mp4 已不在工程目录内（程序本身没有任何删除收到文件的代码，`clean_stale_tmp` 只清 `.incoming_*.tmp`）。若用户未自行挪走需复查。

## 2026-12-31 第四轮：下完即从手机页消失，只有失败才留下

**需求（用户原话）**
「已完成的项目要在下载端的浏览器界面删掉已下载的条目。只有失败的时候才会重新弹上来。」

**判定口径**
- 只有累计覆盖满 `[0, size-1]` 才算拿到（`note_bytes` 维护区间表 `segs` 并合并），一条 200 全量、或浏览器分几段 Range 拼满，都算。
- 中途断线（BrokenPipe / ConnectionReset / OSError，含 flush 抛错）记 `status="failed"` + `fail_at` + `got`。
- 取了一部分但没断（Range 预览、下载卡住）记 `doing`，页面标「没下完 · 已发 x%」，仍留在页面上。
- 成功后 `hits += 1`，此后再请求同一地址仍返回 200（幂等），但条目已不在手机页。

**服务端**
- `_send_path` 改为返回 `{start, written, length, size, partial, error}`，写出字节实算；`wfile.flush()` 的异常也归到 error。
- 新增 `note_bytes(pid, start, written, error)` 取代 `mark_hit`，做区间合并 + 状态迁移。
- `list_pushed(include_done=True)`：电脑端全量；`/api/pushed` 传 `include_done=False`，已下完的不下发 —— 手机页因此「自动消失」，不是删行动画。
- 条目本身不物理删除，避免浏览器补发请求撞 404（这是第一轮 404 事故的根）。

**前端**
- 手机页每条按状态显示：`待下载` / `没下完 · 已发 x%` / `上次中断 22:33 · 已发 37%`（红），按钮在「下载 / 重下」间切换。
- 提示文案改为「下完的那条会自动从这页消失。没下成或中途断了的会留在这里，标着『上次中断』，再点一次就行。」
- 电脑端列表显示 `已下载 22:31` / `中断 22:33 · 已发 37%` / `传输中 · 已发 x%` / `待下载`；计数改为「已发给手机 N 个 · 还有 M 个没取走」。
- 电脑端**保留**已下载条目（用户上一轮选过「全部显示、用状态区分」，本轮只要求浏览器界面删掉）。

**验收**
- `selftest.py` 53 项全过，新增：下载成功后该条从手机列表消失、电脑端记为 done、已下载只计一次、覆盖字节等于文件大小、重复下载不会把已下完的又弹出来、只取 4 字节不算下完、断线条目仍在且判为 failed 并记录已发字节（实测 1 MB/32 MB）、中断后重下成功即消失。
- `qa_repro.py` 重写为回归：[A] 连打三次 200，p1 从手机页消失、电脑端记 done；[B] 读 276 字节断开 → p3 变 failed 留在页面，重下 200 后消失。
- 界面核对：`qa_ui.py` 预置 done/failed/pending 三态截图 `screenshots\电脑端窗口-状态.png`；`qa_shot_page.py` 渲染 `screenshots\手机网页-失败留页.png`（done 那条确实不在页面上）。
- 截图仍走 `qa_shot.py`（按 PID + PrintWindow），未使用全屏截图。

**踩坑记录**
- `& .\build.ps1 | Select-Object -First 3` 会提前终止管道，PyInstaller 被打断、exe 时间戳不动，看似打包成功实则没出包。改为一律 `*>&1 | Out-File build.log` 再读尾部。

## 2026-12-31 第五轮：漏洞体检 + 图标 + 双端界面重绘 + 开源化

**需求确认（采访）**
- 范围：只做「加固 + 图标 + UI 重绘」，功能范围不动。
- 界面：可爱浅色；图标：小纸飞机。
- 代码托管：推到我自己的 GitHub 账号。

**漏洞与缺陷体检（逐条已修）**
1. 局域网无准入：原来监听 0.0.0.0 且不限来源，同网段任何人可拉列表 / 下载 / 上传 / 清空队列。加 `LAN_ONLY` + `_client_allowed()`，只放行 loopback 与 RFC1918 私网（排除 link-local），其余 403。
2. 跨站写入（CSRF）：任意网页可用 form POST 往电脑塞文件。加 `CSRF_HEADER = "X-MaChuan"`，`_write_allowed()` 要求自定义头 + Origin 与 Host 同源。
3. 上传无大小上限：加 `MAX_UPLOAD = 8 GB`，超限 413 并关连接。
4. 并发无上限：新增 `BoundedServer(ThreadingHTTPServer)`，信号量 `MAX_CONCURRENT = 24`，超出直接 503；`make_server()` 工厂供 main 与 selftest 共用。
5. 文件名可含控制符 / RTL 伪装（如 `照片\u202egnp.exe`）：`safe_name` 增加 `unicodedata.category(ch)[0] != "C"` 过滤。
6. 网页可塞可执行 / 带宏文件：新增 `RISKY_EXT` 黑名单 + `tame_ext()`，落盘强制改 `.bin`。
7. `/files/` 的 html/svg/xml/js 会被浏览器当页面执行（存储型 XSS 链）：强制 `application/octet-stream` + `Content-Disposition: attachment`；全部响应加 `nosniff`、`Referrer-Policy: no-referrer`；首页加 CSP 与 `X-Frame-Options: DENY`。
8. mtime 可伪造出 9999 年目录：夹到 [2000-01-01, now+1 天]。
9. Range 头无长度限制、超大数字会抛 ValueError：截断到 64 字符并 try/except，`start >= size` 回退全量。
10. 上传临时文件名用线程 id（会复用）：改 `uuid4().hex[:12]`。
11. 日志无限增长：`log()` 超 1 MB 轮转 `.1`。
12. 队列无上限：`MAX_PUSH_ITEMS = 3000`，`add_push` 到顶即停。
13. 重复双击起两个实例：命名互斥 `MaChuan_SingleInstance_v1` + `focus_existing()`（枚举窗口提窗，失败则 MessageBox）；实测二次启动不新增窗口。
14. 列表每 3 秒全量遍历磁盘：`scan_files` 加 1.5 秒缓存 + `bump_scan()` 在落盘后立即失效（否则刚传的照片要等下一轮才出现）。
15. 二维码模糊：原来生成后 resize 到 290 导致锯齿。改为按模块数直接算 `box_size`、`border=2` 留静区、卡片 268px、颜色 `#372B24`，不再缩放；小屏幕自动降到 196。
16. onefile 下 `stderr` 为 None，未捕获异常会炸线程：`do_GET` / `do_POST` 统一 try/except 记日志并回 500。

**图标**
- `image_gen` 出 1024 方图（奶油底圆角方贴纸、深棕手绘描边、浅蓝天蓝纸飞机、蜜桃色虚线轨迹、两张小文件卡片），存 `assets\icon_src.png`。
- `assets\make_icon.py` 洪水填充把贴纸外围纯白转透明、按 alpha 裁边、留 3% 内边距，导出 `assets\app.png`（512）与 `assets\app.ico`（256/128/64/48/32/24/16）。
- `build.ps1` 增加 `--icon assets\app.ico`（缺文件自动跳过）。

**手机页重绘（结构调整）**
- 内嵌 `PAGE` 大字符串整体抽出为 `web\index.html`；`main.py` 改 `res_dir()` + `load_page()`（frozen 读 `sys._MEIPASS`），保留 `FALLBACK_PAGE` 兜底。
- 奶油底 `#FFF7EF`、白卡 `#FFFDFA`、深棕 `#4A3B32`、次要 `#9A8878`、描边 `#F0E2D0`、蜜桃主按钮 `#FFA98F`、天蓝 `#8FC7FF`、薄荷 `#6FD3B8`。
- 主按钮为贴纸样式（2.5px 深棕描边 + 5px 实心投影 + 按下下沉）；卡片 2px 描边圆角 18；顶部内联 SVG 小纸飞机 logo；进度条天蓝 / 绿 / 红；「电脑发来的」用薄荷图标块；新增 `visibilitychange` 切后台停轮询；404 页同步改成同色系。

**电脑窗口重绘**
- `build_ui` 整段重写：新增 `round_rect()`（平滑多边形近似圆角）与 `StickerButton`（Canvas 绘制圆角贴纸按钮，带下沉阴影、按下位移、hover 手型）。
- 窗口：奶油底、72px 图标 + 「码传」标题副标题、二维码改 PIL 直接合成的白卡（圆角 30、深棕 3px 描边、内含 QR）、地址卡与存储卡为白底描边 Frame、主按钮蜜桃色、「整个文件夹」白色、「复制/打开/清空」为小天蓝贴纸按钮、Listbox 白底深棕字 + 浅描边滚动条、底部提示 `#C0AE9B`；尺寸自适应，实测 456x982。

**验证**
- `selftest.py` 扩到 66 项全过（新增：可执行扩展名改 .bin、RTL 伪装字符被去、伪造 mtime 被夹、缺自定义头 403、跨站 Origin 403、html 只能当附件下载、超长 Range 被忽略、nosniff/CSP 存在、首页来自 web/index.html、BoundedServer、队列上限）。
- 打包版实测：`dist\码传.exe` 20.8 MB，启动后 `http://127.0.0.1:8899/` 返回 200、长度 12560、含新文案，证明 `web/` 与 `assets/` 正确打进 exe。
- 截图：`tools\qa_shot.py`（按 PID + PrintWindow，PW_RENDERFULLCONTENT）出电脑窗口；`tools\qa_shot_page.py`（独立端口 + Edge headless 500 宽 + virtual-time-budget）出手机页。

**目录整理**
- 新建 `tools\`，把 `qa_mem.py`/`qa_repro.py`/`qa_shot.py`/`qa_shot_page.py`/`qa_ui.py` 移入并修好相对路径；删除 `assets\_splice*.py`、`_pageblock.txt`、`_uiblock.txt`、`build.log`、根目录 `码传.log`。
- 补 `README.md`、`LICENSE`（MIT）、`.gitignore`、`requirements.txt`、`requirements-build.txt`；旧版深色界面截图移入 `screenshots\legacy\`（不入库），新截图改名为 `screenshots\desktop.png`、`screenshots\phone.png`。

**踩坑**
- `build.ps1` 再确认一次：`& .\build.ps1 | Select-Object -First N` 会提前终止管道导致 PyInstaller 被打断、exe 时间戳不变、看似成功实则没出包；必须 `*>&1 | Out-File build.log` 再读尾部。
- `scan_files` 加缓存后，自测的「文件计数」断言一度失败，靠落盘后 `bump_scan()` 修复。

## 2026-12-31 第六轮：桌面快捷方式 / 窗口 / 任务栏图标不更新

**报障**：桌面快捷方式和电脑端窗口的图标都没换成纸飞机。

**定位（都是实测截图定位，不是猜）**
- 桌面 `.lnk` 的 `IconLocation` 是 `码传.exe,0`。PyInstaller 打进去的图标组 ID 是 1，取 `0` 拿不到 → shell 退回通用的"白窗口+齿轮"空白程序图标。重启资源管理器后依旧，所以不是图标缓存的问题。放大截取桌面图标像素确认。
- 窗口图标：`root.iconphoto(True, ImageTk.PhotoImage(...))` 把临时对象直接传进去，没有留引用；PhotoImage 被 Python 回收后 Tk 侧图像随之销毁，标题栏 / 任务栏就退回残缺的小方块。截取标题栏放大 4 倍确认。

**修复**
- 桌面快捷方式重建：`IconLocation` 改为 `D:\wifi-drop\assets\app.ico,0`（ico 内含 16/24/32/48/64/128/256 多档，shell 直接取用），随后 `ie4uinit -ClearIconCache` + 刷缓存。
- 窗口图标：优先 `root.iconbitmap(default=assets\app.ico)`（Windows 自己挑最合适的尺寸画标题栏与任务栏，16px 下最清晰）；ico 缺失时退回 `iconphoto`，并把 PhotoImage **存进 root 属性**，避免被回收。
- 新增 `set_app_id()`：`SetCurrentProcessExplicitAppUserModelID("FoxbiStudio.MaChuan")`，任务栏据此把码传当成独立程序归组、用程序自己的图标，不再跟宿主混在一起。

**验收**
- `selftest.py` 66 项仍全过；重新打包 `dist\码传.exe`（20.8 MB）。
- 逐处截图核对：标题栏是纸飞机、任务栏按钮放大 8 倍是纸飞机、桌面快捷方式放大 4 倍是纸飞机（带快捷方式箭头）。
- 期间重启过一次资源管理器，仅用于刷新图标缓存。

## 2026-12-31 第七轮：把快捷方式修复固化进仓库

**背景**：上一轮只修了本机桌面上的那个 .lnk，仓库里没有任何能生成 / 修正快捷方式的代码，换台机器打包后仍会拿到空白程序图标。

**改动**
- 新增 `tools\make-shortcut.ps1`：在桌面创建或修正「码传」快捷方式，目标 `dist\码传.exe`、起始位置 dist、图标一律指向 `assets\app.ico,0`（ico 缺失时退回 `exe,0`），保存后 `ie4uinit -show` 刷缓存。
- `build.ps1` 收尾加一步：桌面已存在 `码传.lnk` 且图标不是 `assets\app.ico,0` 时自动改正（不新建，不做别的改动）。
- README 目录结构补上该脚本，常见问题补「桌面快捷方式显示成空白程序图标」的成因与修法。

**验证**
- `build.ps1` 通过 PowerShell 语法解析，0 错误。
- `tools\make-shortcut.ps1` 实跑一遍，产出的 lnk：`TargetPath=dist\码传.exe`、`WorkingDirectory=dist`、`IconLocation=assets\app.ico,0`。

## 2026-12-31 第八轮：README 介绍重做 + 截图重做

**需求**：把软件介绍和截图做好，同步到 GitHub。

**截图**
- 新增 `tools\make_shots.py`：一条命令产出 README 的两张图 —— 造 4 个「刚收到」的文件（按日期分目录、按拍摄时间命名，跟真实落盘一致）+ 预置「已下载 / 传输中 42% / 待下载」三种发送状态，启动真实窗口用 PrintWindow 抓自己，再起 Edge headless 渲染手机页，最后把自己造的数据删干净。
- 电脑端截图改为有内容的实况：`已收到 4 个文件`、最近文件、`已发给手机 3 个 · 还有 2 个没取走`、列表三态齐全；窗口宽 440，地址显示 `8899` 与真实存储路径 `D:\wifi-drop\dist\接收`。
- 修掉两处会露馅的细节：待发送的源文件原本放在 `接收\_src` 里，被「已收到」列表算进去（显示 7 个文件），改放系统临时目录；PrintWindow 会在窗口四周画出黑边，按「整列/整行 95% 以上像素近黑」裁掉。
- 手机页截图同步重出：小纸飞机 logo、贴纸主按钮、`产品演示.mp4` 标「没下完 · 已发 42%」、`会议记录.docx` 待下载、下完的 `报价单.pdf` 已消失，下方「电脑里已收到 4 个 · 16.2 MB」带缩略图。

**介绍**
- README 重写：开头换成两张截图 + 图注（说明这不是空状态摆拍，而是同时展示三种发送状态与失败留存），加「它解决什么」的四方案对比表（插线 / 聊天软件发自己 / LocalSend / 码传），补「特点」里的内存实测数据与手机页可看已收文件，四步上手改为对齐实际按钮文案「传照片 / 视频 给电脑」，目录结构补 `make_shots.py`。

## 2027-01-02 第九轮：去掉上传的 8 GB 单文件上限

**来由**：用户看到「单文件 8 GB」的说明后直接质疑「手机传给电脑还有上传文件大小上限？」，明确不要这个限制。

**改动**
- `main.py`：删掉 `MAX_UPLOAD` 常量和 `_handle_upload` 里的 413 分支 —— 按 `Content-Length` 实收多少写多少，不再有单文件上限。
- `web/index.html`：413 文案不再提 8 GB，只在网络中间层真的回 413 时兜底显示「文件太大」。
- `selftest.py`：新增「上传不设单文件大小上限」一项（断言 `main` 上已不存在 `MAX_UPLOAD`），67 项全过。
- `README.md`：安全设计表那一行改成「并发与队列上限」，已知限制补一句「上传不设单文件大小上限，磁盘写满时会失败，日志里会记」。

**验证**
- `py_compile` 0 错误；`selftest.py` 67 项全过。
- 重新打包 `dist\码传.exe`（20.8 MB）并启动，`http://127.0.0.1:8899/` 返回 200、长度 12543（比上一版少 17 字节，正是删掉的那句上限提示）。
