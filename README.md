# Timely Translation · 屏幕实时翻译助手

在 Windows 上盯住屏幕上任意一块区域（比如虚拟机里 Claude / ChatGPT 的聊天窗口），把里面的英文实时翻成中文，显示在置顶的悬浮条里；**悬浮条底部还有输入框，写中文回车就变成地道英文**，复制粘贴进聊天框即可。

- 抓屏 → 本地 OCR（离线，不上传截图）→ 增量差分 → 大模型流式翻译
- 悬浮条置顶、可拖动、可调大小、可鼠标穿透，不挡视线
- 中文输入框：一键把中文润色成适合发给 AI 的英文，自动复制
- API Key 用 Windows DPAPI 加密保存，不落明文
- 支持任意 OpenAI 兼容接口（DeepSeek / OpenAI / 硅基流动 / Ollama / LM Studio …）

![悬浮条](artifacts/overlay_offscreen.png)

真实端到端跑出来的界面（本地假翻译服务，见 `scripts/e2e_check.py`）：

![端到端](artifacts/e2e_overlay.png)

---

## 1. 安装

要求：Windows 10/11 + Python 3.10 以上（安装 Python 时勾选 *Add python.exe to PATH*）。

1. 双击 **`setup.bat`**（自动建 `.venv`、装依赖，默认源慢会回落到清华镜像）
2. 双击 **`start.bat`** 启动；要看报错就运行 `start.bat debug`

第一次启动会依次要求：

1. **框选翻译区域** —— 屏幕变暗，拖动鼠标框住聊天文字区域即可，`Esc` 取消（`Ctrl+Alt+R` 可随时重选）
2. **填写 API Key** —— 设置窗口「接口」页，DeepSeek 的 Key 在 <https://platform.deepseek.com/api_keys> 申请

填完保存，悬浮条就开始工作：绿色「监听中」表示在盯着屏幕，识别到新内容会变成黄色「翻译中…」。

### 用 exe 运行（目标机器不用装 Python）

1. 双击 **`build_exe.bat`**（首次会自动装 PyInstaller，约 5 分钟），产物是 `dist\TimelyTranslation\TimelyTranslation.exe`，整个文件夹 313 MB，启动到出窗约 0.4 秒
2. 把整个 `dist\TimelyTranslation` 文件夹拷到别的机器就能跑；配置文件仍在 `%APPDATA%\TimelyTranslation\config.json`
3. 想要**单个文件**：`build_exe.bat onefile` → `dist\TimelyTranslation.exe`（129 MB；每次启动要先解压到临时目录，出窗约 3–4 秒）
4. 打包后自检：双击 **`verify_exe.bat`**（单文件版加参数 `--exe dist\TimelyTranslation.exe`），它本地起假接口，验证冻结后的 OCR、流式翻译、ping 和界面都能跑，结果写到 `artifacts/exe_result.json`

exe 也能当命令行用：`TimelyTranslation.exe --cli ocr --image shot.png --out ocr.txt`。

## 2. 怎么用

| 场景 | 操作 |
| --- | --- |
| 看英文回复的中文 | 什么都不用做，区域里文字一变就自动翻译 |
| 把中文发出去 | 在悬浮条底部输入框写中文 → 回车（或点「译」）→ 英文出现在下方 → 点「复制」 |
| 换一块区域 | 点「区域」或按 `Ctrl+Alt+R` 重新框选 |
| 暂时别翻 | 点「暂停」或按 `Ctrl+Alt+P` |
| 让悬浮条不挡鼠标 | 设置 → 外观 → 勾选「鼠标穿透」（需按 `Ctrl+Alt+H` 才能再操作它） |
| 只留托盘 | 点「收起」把悬浮条折叠到标题栏；托盘图标右键有全部菜单 |

热键（可在设置 → 热键里改）：

| 热键 | 作用 |
| --- | --- |
| `Ctrl+Alt+R` | 重新框选区域 |
| `Ctrl+Alt+P` | 暂停 / 继续 |
| `Ctrl+Alt+T` | 把焦点移到中文输入框 |
| `Ctrl+Alt+H` | 显示 / 隐藏悬浮条 |

热键被别的软件占用时，程序会自动换成 `Ctrl+Alt+Shift+` 前缀的同名组合（R/P/T/H），并在悬浮条底部提示；自己改过的热键不会被自动替换。

## 3. 它是怎么工作的

```
每 2.5 秒抓一次区域截图 (mss)
        │  画面没变（16×16 缩略图差异 < 0.004）→ 直接跳过，不花钱
        ▼
RapidOCR 离线识别（图片放大 2 倍，中英混排）
        │  清洗：合并硬换行、修 "inter-\nnational" 断词、丢噪声行
        ▼
增量差分：和上一次比较，只翻「新增/变化」的段落（缓存命中不重复请求）
        ▼
OpenAI 兼容 /chat/completions，SSE 流式返回，边收边显示
```

几个关键取舍：

- **OCR 在本地跑**，截图不出机器，只有识别出的**文字**会发给大模型
- **区域越小越快**：OCR 单次约 2–5 秒，区域越大越慢；框住聊天文字本身（别框整个窗口）最合适
- **画面没变就不请求**，长对话挂机不会一直烧 token
- 翻译是**分段增量**的，已经翻过的段落不会重翻；缓存 512 条

## 4. 在虚拟机里用

截图抓的是**宿主机屏幕**，所以：

- 虚拟机窗口只要在宿主机上**看得见**就行，框选时框住虚拟机里的聊天文字
- 虚拟机窗口经常挪位置？设置 → 捕获方式选「跟随窗口」，填窗口标题的一部分（如 `Ubuntu` / `VMware`），之后窗口怎么移动都跟得住
- 如果虚拟机用「独占全屏」或某些 GPU 直通/3D 加速，抓出来可能是全黑 —— 换成窗口模式，或在虚拟机设置里关掉 3D 加速/显卡加速
- 悬浮条别放在虚拟机的翻译区域里，否则会被自己截进去（它检测到内容剧变会重翻，浪费钱）
- 也可以直接在虚拟机里装本程序，两者都行

## 5. 配置说明

配置文件：`%APPDATA%\TimelyTranslation\config.json`（设置窗口「关于」页可一键打开目录）。可用环境变量 `TT_CONFIG_DIR` 指向别处。

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `api.base_url` | `https://api.deepseek.com/v1` | 任意 OpenAI 兼容地址（填到 `/v1` 即可） |
| `api.model` | `deepseek-chat` | 模型名 |
| `api.api_key_enc` | `dpapi:…` | DPAPI 加密后的 Key（明文不入盘） |
| `api.timeout_s` | `20` | 单次请求超时 |
| `api.temperature` | `0.3` | 温度 |
| `capture.mode` | `region` | `region` 固定区域 / `window` 跟随窗口 |
| `capture.window_title` | 空 | `window` 模式下要跟的窗口标题（子串匹配，不分大小写） |
| `capture.region` | 框选结果 | `[x, y, w, h]`，**物理像素** |
| `capture.interval_ms` | `2500` | 抓屏间隔 |
| `capture.diff_threshold` | `0.004` | 画面变化阈值，越大越迟钝越省钱 |
| `ocr.engine` | `auto` | `auto` / `rapid` / `windows`（Windows 自带 OCR，实验性） |
| `ocr.scale` | `2.0` | 识别前放大倍数，小字号建议 2–3 |
| `ocr.min_score` | `0.5` | 置信度阈值，噪声多就调高 |
| `ocr.threads` | `2` | OCR 用的 CPU 线程数。**别设 0**：0=不限制，onnxruntime 会开满所有核心，既慢又吃满 CPU |
| `ui.opacity` / `ui.font_size` | `0.92` / `16` | 不透明度、字号 |
| `ui.show_original` | `true` | 是否在译文上方显示灰色原文 |
| `ui.click_through` | `false` | 鼠标穿透 |

环境变量 `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` 也能当 Key 用（配置文件里没存 Key 时生效）。

## 6. 常见问题

**Q：一直显示「监听中」但不翻译？**
A：① 区域里还没出现文字；② 画面没有变化（试着点一下聊天窗口）；③ 区域框错了/框到全黑，点「捕获自检」看抓到的图对不对。

**Q：翻译很慢？**
A：OCR 占大头。把区域框小一点（只框聊天文字），或者在设置里把「刷新间隔」调到 3000ms 以上。

**Q：CPU 占用高？/ 风扇狂转？**
A：默认 `ocr.threads=2`，正常占用是「一个多核心」（24 核机器在任务管理器里约 5%）。如果看到 50% 以上，检查配置里 `ocr.threads` 是不是被改成了 0——0 表示不限制，onnxruntime 会开满所有核心（实测 24 线程一次识别要 113 秒 CPU，还比 2 线程慢一倍）。设置 → 捕获 →「OCR 线程数」保持 2 即可；嫌慢想更快可以试 3–4，但 CPU 会跟着涨。

**Q：提示「API Key 无效」？**
A：设置 → 接口 →「测试连接」看具体报错；确认 `base_url` 和 `model` 匹配（DeepSeek 用 `deepseek-chat`）。

**Q：提示「网络错误：ConnectionError」？**
A：说明请求根本没发出去。先看设置 → 接口里的**接口地址**是不是 `https://api.deepseek.com/v1`——如果变成了 `http://127.0.0.1:xxxx/v1` 或别的本地地址，说明配置被测试脚本改过，改回来并重填 Key。其次检查代理/防火墙，或公司网络是否拦了 `api.deepseek.com`。

**Q：抓到的图是全黑？**
A：多半是受保护窗口（部分播放器/DRM）或虚拟机的独占全屏/3D 加速，见第 4 节。

**Q：热键没反应？**
A：被别的软件占用了（控制台/`error.log` 会提示「热键已被其它程序占用」）。设置 → 热键改成别的组合。

**Q：程序没反应/闪退？**
A：`start.bat debug` 看控制台；崩溃栈也会写到 `%APPDATA%\TimelyTranslation\error.log`。

## 7. 自测（开发者）

```powershell
.venv\Scripts\python.exe -m pytest -q                    # 82 个单测：差分、配置、OCR 拼行/线程、翻译、热键、窗口跟随
.venv\Scripts\python.exe scripts\smoke_ui.py             # 界面渲染冒烟（本机真实渲染并截图）
.venv\Scripts\python.exe scripts\cpu_probe.py --mode stream --seconds 20   # 量 CPU：应 ≈1.6 核
.venv\Scripts\python.exe scripts\window_mode_check.py    # 跟随窗口：移动窗口后抓到的画面跟着变
.venv\Scripts\python.exe scripts\exit_check.py           # 真实启动 App（悬浮条+托盘+热键）再正常退出
.venv\Scripts\python.exe scripts\e2e_check.py            # 真实截屏 + 真实 OCR + 本地假翻译服务（约 35 秒）
powershell -ExecutionPolicy Bypass -File scripts\selfcheck.ps1   # 以上全部 + 编译检查，一次跑完
```

打包相关：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_exe.ps1            # 目录版 exe
powershell -ExecutionPolicy Bypass -File packaging\build_exe.ps1 -OneFile   # 单文件 exe
.venv\Scripts\python.exe packaging\verify_exe.py                           # 冻结版冒烟（OCR/翻译/ping/界面）
.venv\Scripts\python.exe packaging\make_icon.py                            # 重新生成 app.ico
```

`scripts\e2e_check.py` 不需要虚拟机和真 Key：它自己开一个白色模拟聊天窗口、一个本地 OpenAI 兼容假服务，断言「屏幕上新出现的英文」被 OCR 读出来并翻成了预期中文，截图存 `artifacts/e2e_overlay.png`。

最近一次完整自验收的结果与截图证据在 [`artifacts/verify-report.md`](artifacts/verify-report.md)（含每层实测数据、修掉的缺陷、以及需要你手动确认的 2 分钟清单）。

也可以单独调试各层：

```powershell
.venv\Scripts\python.exe -m app.cli capture --region 100,100,600,400 --out shot.png
.venv\Scripts\python.exe -m app.cli ocr --image shot.png
.venv\Scripts\python.exe -m app.cli translate --text "hello world" --dir en2zh --stream
.venv\Scripts\python.exe -m app.cli ping
```

## 8. 目录结构

```
app/
  config.py      配置读写、DPAPI 加密、默认值
  capture.py     mss 区域抓屏、帧签名、黑帧检测
  textdiff.py    OCR 行清洗、增量差分、译文分段缓冲
  translate.py   OpenAI 兼容流式客户端（重试/缓存/取消）
  pipeline.py    抓帧→OCR→差分→翻译 的线程与信号编排
  hotkeys.py     RegisterHotKey 全局热键
  winutil.py     DPI 感知、置顶、鼠标穿透、窗口枚举
  main.py        入口：悬浮条 + 托盘 + 热键 + 流水线
  cli.py         命令行：capture / ocr / translate / ping / gui
  ocr/           OCR 引擎（RapidOCR 默认，Windows OCR 备选）
  ui/            悬浮条、区域框选、设置、捕获自检、托盘
demo/            模拟聊天窗口 + 本地假 OpenAI 服务（自测用）
packaging/       PyInstaller 打包：entry.py、spec、图标、冻结版验证
tests/           pytest 单测
scripts/         冒烟、端到端、一键自检
artifacts/       验收报告与截图
```

## 9. 已知限制

- OCR 单次 2–5 秒，做不到「字幕级」实时；它适合聊天这种几秒一条的节奏
- 只处理屏幕文字，不翻译图片里的内容结构，也不保留代码高亮
- 悬浮条最多保留最近 200 段译文，往上翻更早的会滚掉
- 仅 Windows（依赖 DPAPI / RegisterHotKey / mss GDI 抓屏）
