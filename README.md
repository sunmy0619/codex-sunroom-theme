<p align="center"><a href="https://www.bilibili.com/video/BV1TiCBzLEN2/"><img src="docs/gallery/cover.webp" alt="在 B 站观看晴空之室宣传片" width="960"></a></p>

<h1 align="center">晴空之室 · Sunroom</h1>

<p align="center">给 Codex 添一扇窗。</p>

<p align="center"><strong><a href="https://github.com/sunmy0619/codex-sunroom-theme/releases/latest">Windows 正式版</a>　·　<a href="https://github.com/sunmy0619/codex-sunroom-theme/releases?q=%22Sunroom%2DMac%22">Mac 测试版</a></strong></p>

**Mac 用户请看这里**　在上方 Mac 测试版列表中选最新的 `Sunroom-Mac-*.zip`，请按包内的《先读我.txt》安装。面向 Apple 芯片。Mac 版仍在测试，真实登录后的聊天和悄悄话尚待验证。Intel 仅做离线测试。下文的安装命令适用于 Windows。

<p align="center"><strong><a href="https://www.bilibili.com/video/BV1TiCBzLEN2/">▶ 在 B 站观看宣传片</a></strong></p>

<p align="center"><a href="#窗边预览">看预览</a>　·　<a href="https://github.com/sunmy0619/codex-sunroom-theme/releases">下载</a>　·　<a href="#安装与恢复">安装与恢复</a>　·　<a href="CHANGELOG.md">更新日志</a>　·　<a href="#english">English</a></p>

## 窗边预览

![白昼预览，浅色窗景下显示合成的聊天正文、代码和输入框](docs/gallery/day.webp)

<details>
<summary>天黑以后 · 深色预览</summary>

![星夜预览，深色窗景下的同一段合成聊天](docs/gallery/night.webp)

</details>

两张图用默认窗景渲染，聊天内容为合成示例。[换图方法](docs/guide.md#安装与启动)

GPT Dot 也给自己设计了一套小白龙头像和动作。[看她挥手、眨眼小跳，下载完整素材包](docs/gallery/dot-white-dragon/)

## 窗边可以做什么

- **当前聊天的上下文占用**　输入框旁的圆环显示已用百分比。想常看剩余量，可以在「房间」里选「详细」，也能关闭。[读数说明](docs/guide.md#查看当前聊天的上下文占用)
- **中英文设置**　在设置顶部切换语言，或跟随 Codex。
- **她会看过来**　在「小龙娘」里打开「鼠标视线跟随」，窗边的小龙娘会跟着鼠标看。
- **输入框边的小伙伴**　小龙娘默认跟随输入框内的鼠标和打字光标。在「小龙娘」里可以预览挥手、散步、跳起转圈、打盹和伸懒腰，也可以将她固定靠左、居中、靠右，或用滑杆选定位置，也可以单独关掉。
- **龙角边的思考圆环**　Codex 正在生成回复时，龙角旁会亮起一个小圆环。
- **四个时段的窗景**　晨曦、白昼、暮色和星夜可随本机时间切换，也能固定在喜欢的时段。背景不透明度可在 0–100% 之间调节，还可以只留底色。
- **把字调舒服**　「字体」页内置云朵圆体、铃兰手札和龙角布丁，也可选本机字体。云朵圆体配合开放补字覆盖 GB 2312 全部 6763 个汉字。图标可以切回原生样式。[字体来源与许可](sunroom-fonts-notice.txt)
- **偶尔留一句悄悄话**　在 Codex 或 ChatGPT Work 中打开已有回复的本地项目聊天，在「晴空之室设置 → 悄悄话」开启并保存后，点「连接并测试」。首次接入按提示审阅收尾钩子并重开，接着就能在当前聊天试一条真实收尾气泡。[首次连接与排查](docs/guide.md#在一个项目里试收尾悄悄话)

悄悄话按项目接入。若 Work 或 Codex 已有回复，设置页仍提示「此窗口尚未确认当前本地聊天」，请更新到 Windows v0.2.6 或以上，从聊天侧栏或输入框旁重新打开设置。[查看连接提示与排查方法](docs/guide.md#chatgpt-work-和-codex-的悄悄话)

## 安装与恢复

需要 Windows、微软商店版 ChatGPT / Codex 和 Python 3.11 或更新版本（含 `pythonw.exe`）。下载 [Windows 最新正式版](https://github.com/sunmy0619/codex-sunroom-theme/releases/latest) 的 `Sunroom-v版本号.zip`，解压到新目录。保存工作，从系统托盘完全退出 ChatGPT / Codex，在有 `manage.py` 的目录运行以下命令。

```powershell
python -B manage.py check
python -B manage.py install
```

安装完成后，双击桌面上蓝紫色小云图标「晴空之室」。从旧版升级可以直接运行新版安装命令，原有偏好和自选窗景会保留。

如果旧版提示 **PermissionError**、**WinError 5** 或找不到 Codex CLI，请先升级。若仍启动失败，参考[启动排查](docs/guide.md#启动排查)。无需以管理员身份运行或更改 WindowsApps 权限。

**想回到官方界面时，从托盘完全退出，再用原来的 Codex 图标打开。**

如果输入框下方有一整条白色或深色背景挡住窗景，请更新到 v0.2.7 或以上。输入框本身仍保留底色。

拖动侧栏后窗景错位，或侧栏底部的 Skydive 按钮被挤住时，请更新到 v0.2.5 或以上。空间紧张时，晴空之室设置会让出侧栏位置，可从输入框旁的小图标或「设置 → 外观」进入。[查看排查方法](docs/guide.md#启动排查)

卸载时，从托盘退出晴空之室，在解压后的目录运行下方命令。个人偏好和自选窗景会保留。[使用手册与回退方法](docs/guide.md)

```powershell
python -B manage.py uninstall
```

v0.2.7 在 Windows 11、微软商店版 26.1218.6710.0 上通过空白窗口启动检查。Work、Codex 和 Dot 的聊天界面使用离线模拟页面验证，登录后的悄悄话仍需在实际项目中复测。晴空之室是独立第三方项目。

## English

[Apple silicon Mac preview](https://github.com/sunmy0619/codex-sunroom-theme/releases?q=%22Sunroom%2DMac%22) · Choose the newest `Sunroom-Mac-*.zip` and follow the enclosed guide. Signed-in chats remain unverified. Intel testing is offline only.

Sunroom is a cozy theme for the Microsoft Store version of Codex on Windows. It adds a window that changes with the time of day, a little dragon companion, custom icons and fonts, and an optional whisper feature. Switch settings to English at the top of the panel. In Room, adjust background opacity and choose Compact, Detailed or Off for the local chat context meter. Preview five animations in Little Dragon. Download and extract the latest ZIP, quit Codex from the system tray, and run `python -B manage.py install` from the extracted folder. Launch it from the blue-purple cloud shortcut named 「晴空之室」. To remove Sunroom, quit it from the tray and run `python -B manage.py uninstall`. [Releases](https://github.com/sunmy0619/codex-sunroom-theme/releases)

## 许可证与致谢

项目代码与文档采用 [MIT](LICENSE)。窗景和小龙娘立绘采用 **CC BY-NC-SA 4.0**，角色设计来自 **ZipZipPipe**。Cloud Companion CN 补字字体采用 **SIL OFL 1.1**。[美术署名](art-license.txt) · [字体说明](sunroom-fonts-notice.txt) · [第三方致谢](third-party.md)
