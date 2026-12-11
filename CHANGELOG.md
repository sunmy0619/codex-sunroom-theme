# 晴空之室更新日志

## v0.1.3 · 窗景与光标（2026-12-11）

- **慢启动的窗口也能等到了。** 部分电脑从桌面打开晴空之室时，Codex 窗口出现得较晚，主题会提前报超时。这版合入了 0.1.3 测试包的启动修复。感谢一直陪我们复测的使用者，最初反馈问题的那台电脑已通过测试包恢复正常启动。
- **整扇窗景连起来了。** 新建聊天页在浅色下的白条、深色下的黑条都已修复。进入聊天后，窗景延伸到顶栏和输入框背后，滚动时画面连续，点进输入框仍有聚焦光圈。设置、日历等页面沿用较淡的静态窗景。
- **输入框边的小龙娘可以自己选位置。** 默认跟随框内的鼠标和打字光标。喜欢她待在一处时，打开「晴空之室设置 → 房间 → 小龙娘位置」，可以选靠左、居中、靠右，或用滑杆选一个百分比。已保存的固定位置会继续生效。

感谢 a5307314 贡献窗景延伸和小龙娘定位功能。[原始贡献 #5](https://github.com/sunmy0619/codex-sunroom-theme/pull/5) · [深色窗景 #6](https://github.com/sunmy0619/codex-sunroom-theme/pull/6) · [光标跟随 #7](https://github.com/sunmy0619/codex-sunroom-theme/pull/7) · [新建聊天顶栏 #8](https://github.com/sunmy0619/codex-sunroom-theme/pull/8)

从 v0.1.2 或 v0.1.3-rc.2 升级时，下载 **Sunroom-v0.1.3.zip** 并解压，保存工作，从系统托盘完全退出 Codex。在解压后的目录运行 `python -B manage.py install`，再双击桌面的「晴空之室」。已有偏好和自选窗景会保留。[下载 v0.1.3](https://github.com/sunmy0619/codex-sunroom-theme/releases/tag/v0.1.3)

## v0.1.2 · 慢启动超时（2026-12-10）

延长了启动期间的响应等待时间。若主题仍然超时，提示会标出停在哪一步。[发布说明](https://github.com/sunmy0619/codex-sunroom-theme/releases/tag/v0.1.2)

## v0.1.1 · 桌面入口（2026-12-09）

桌面快捷方式改名为「晴空之室」，换上蓝紫色小云图标。升级会保留字体、窗景和个人偏好。[发布说明](https://github.com/sunmy0619/codex-sunroom-theme/releases/tag/v0.1.1)
