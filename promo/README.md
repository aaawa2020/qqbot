# 群伴 · 让 AI 更合群

成片为 28 秒、16∶9 横屏、60 帧每秒。两个 MP4 均使用 H.264 和 48 kHz AAC 立体声，另附一张 3840 × 2160 的 JPG 封面。

| 时间 | 画面 |
| --- | --- |
| 0–2 秒 | 图标声波与产品名 |
| 2–5 秒 | 读书会、骑行社、摄影群各有自己的角色 |
| 5–8.5 秒 | 输入角色提示词，设置称呼和语气 |
| 8.5–11.5 秒 | 勾选被 @、关键词和上下文触发 |
| 11.5–14.5 秒 | 切换模型服务，微调生成温度 |
| 14.5–18 秒 | 成员档案中的阅读进度与偏好 |
| 18–22.5 秒 | 读书会分条回复示例 |
| 22.5–25 秒 | 五个窗口汇聚到运行仪表盘 |
| 25–28 秒 | 产品标志与片尾文案 |

## 素材

`screens` 保存了从项目 Qt 界面离线截取的五个页面。人物、群聊、书名、对话和运行数字均为演示内容。前景控件和消息气泡是为影片单独绘制的动效。音乐与操作音由 `score.py` 合成。

## 重新导出

在项目根目录使用 Windows、Direct3D 11 和 Python 3.12。渲染依赖 NumPy、Pillow、SoundFile、imageio-ffmpeg 和系统字体 NotoSansSC-VF.ttf。已有截图可直接使用。

```powershell
python promo/render.py --width 3840 --shutter 4 --out picture-4k.mp4
python promo/score.py
python promo/master.py
python promo/cover.py
```

这些命令会覆盖同名成片和封面。中间文件在 `.build/film`。可先用 `python promo/render.py --proof --width 960` 查看关键帧。

调整剪辑节奏和大字文案可编辑 `film.py`，前景控件见 `design.py`，灯光和材质见 `studio.hlsl`。如果应用界面改版，可在装有项目依赖的环境中运行 `python promo/capture.py` 更新离线截图。
