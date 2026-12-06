# 屏译 · Timely Translation

给 Windows 上的英文聊天窗口加一层置顶中文字幕，再把你的中文回复翻成自然英文。OCR 在本机执行；程序不会上传屏幕截图，也不会自动向聊天窗口发送消息。

## 开始使用

1. Windows 10/11（64 位）上安装 Python 3.10–3.12。双击 `setup.bat` 安装依赖，再双击 `start.bat`。建议使用 Python 3.12；安装脚本会使用 PATH 中的 Python。
2. 点「选择区域」，框住对方回复的文字。也可以在「设置 → 捕获」里按标题跟随窗口。跟随窗口仍是屏幕采集，被遮挡或最小化时无法识别。
3. 在「设置 → 接口」配置 DeepSeek、OpenAI 或兼容服务的地址、模型和 Key。使用 HTTPS；同一台电脑上的 Ollama、LM Studio 等本机服务可用 HTTP 环回地址。自托管接口不验 Key 时可填任意占位符。
4. 在底部输入中文，回车翻成英文。默认复制成功后的英文，可在外观设置里关掉。输入不会自动发送。「工具」里可自检捕获、复制最新字幕或清空。
5. 点「收起」保留悬浮控制条。系统托盘可以再显示面板，也能恢复点击穿透时的操作。

默认热键：`Ctrl+Alt+R` 重选、`Ctrl+Alt+P` 暂停、`Ctrl+Alt+T` 聚焦输入、`Ctrl+Alt+H` 显隐。默认组合冲突时会尝试加入 Shift；自定义组合不会被自动替换。

## 这一版变了什么

- **重新设计工作区。** 上方是字幕，下方是独立回译区。原文、译文和延迟各有位置；流式输出只更新有变化的卡片，不反复清空整个面板。选区取消会回到原面板。收起再展开保留原尺寸。
- **抓屏和识别/翻译不再阻塞界面。** 采集和处理分别工作，待处理画面最多保留一张。当前结果不会因为下一帧出现就被取消。静止画面提早跳过，字幕视图未提交的译文在失败时会回滚；临时失败可重试同一张画面。
- **减少大图计算与重复请求。** 帧变化检测改用 Pillow 原生缩放；翻译连接复用、缓存只在服务配置变化时失效。主界面可看最近的 OCR 和翻译耗时。以云电脑上的人工合成 BGRA 帧为例，1080p 的帧过滤阶段从约 107 ms 降至 5.1 ms。这个数字不包括抓屏驱动、OCR 或网络，不代表端到端速度提升 21 倍。
- **保留隐私边界。** 屏幕图像留在本机。翻译会把识别到的文字和手动输入发给你配置的服务。新保存的 Key 必须经 Windows DPAPI 加密，失败不落明文；也可用 `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` 环境变量。现有配置文件仍兼容。

### 0.2.1：首条译文与内存峰值专项

限制 RapidOCR 检测图大小，缩小识别批次，关闭横向屏幕文字不需要的旋转分类；捕获自检共用 OCR 实例。全新配置的扫描间隔改为 1000 ms；曾保存过的间隔不会被覆盖。小字号区域仍建议只框选文字。详见 [性能复测记录](docs/performance.md)。

## 验证、打包与限制

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts\smoke_ui.py
.venv\Scripts\python.exe scripts\bench_signature.py
.venv\Scripts\python.exe scripts\e2e_check.py
```

`e2e_check.py` 在交互式 Windows 桌面上用测试窗口和本地假翻译服务，不消耗真实翻译额度。新版还在 Linux 云电脑上以模拟抓屏、真实 RapidOCR、本地 SSE 服务完成从画面到字幕和回译的自动验证。Windows 真机的全局热键、混合 DPI、多屏、驱动抓屏和 exe 仍需实测；Linux 离屏结果不代表这些已验收。

`build_exe.bat` 生成 Windows 文件夹版，`build_exe.bat onefile` 生成单文件版（启动通常较慢）。`verify_exe.bat` 执行打包验证。安装产物不进 Git。

- [架构与验收说明](docs/redesign.md)
- 本仓库 `main` 保留导入时的原版，`redesign` 是本次重构。
