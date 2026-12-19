# 音乐工具箱（Music Toolbox）

面向音乐老师的 Windows 小工具：把音频、视频、照片或歌词文件拖到卡片上，就能完成常见的课堂音视频处理。下载并解压一次，以后双击 `MusicToolbox.exe` 即可使用，不需要另外安装 Python 或 FFmpeg。

## 功能

| 分类 | 功能 |
| --- | --- |
| 常用 | 格式转换、视频转音频、调音量、统一音量、升降调、变速练唱、加预备拍、测速、音频剪切、首尾淡入淡出、循环 N 遍、多首拼接、U 盘排号 |
| 声音处理 | 提取人声、提取伴奏、导唱版、录音降噪美化 |
| 视频 / 课件 | MV 变 KTV、视频剪切、PPT 瘦身、照片 + 音频成片 |
| 下载 / 歌词 | 酷狗搜歌与 MV、粘贴链接下载（B 站/抖音/小红书/YouTube 等 yt-dlp 支持的站点）、导出纯文字歌词 |

处理结果默认放在原文件旁边（`原名_标签.ext`），不覆盖原文件；可在设置里改为桌面「音乐工具箱输出」或指定文件夹。

## 下载

到 [Releases](../../releases) 下载 `MusicToolbox-portable-win64.zip` 和 `MusicToolbox-portable-win64.zip.sha256`，解压到一个固定文件夹（例如 `D:\音乐工具箱`），双击里面的 `MusicToolbox.exe` 即可。之后每次启动无需解压，通常在 1~2 秒内打开。

- 解压后请保留整个文件夹，不要只把 `MusicToolbox.exe` 单独拷走（旁边的 `_internal` 目录必须一起保留）。
- 首次运行若出现 SmartScreen 提示，点 **更多信息 → 仍要运行**。
- 升级时下载新压缩包，解压后覆盖旧文件夹即可。
- 下载功能需要联网；其余处理完全本机完成。
- 下载仅处理公开可播放的免费内容，会员/付费内容、登录私密内容和 DRM 不在支持范围。

## 开发

需要 Python 3.12（推荐 64 位）。

```bash
python -m venv .venv
.venv\Scripts\activate           # Windows
pip install -r requirements-dev.txt

# 拉取 ffmpeg.exe / ffprobe.exe（Windows）与分离模型
python scripts/fetch_assets.py

# 本地运行 GUI
python -m app

# 命令行冒烟
python -m app --self-check
python -m app --run convert --params "{\"format\":\"mp3_192\"}" some.wav

# 测试
pytest tests -q -m "not slow"

# 打包（需要 Windows）
python -m PyInstaller --noconfirm --clean packaging/music_toolbox.spec
```

非 Windows 开发机可从系统 PATH 使用 ffmpeg（`MUSICTOOLBOX_FFMPEG` / `MUSICTOOLBOX_FFPROBE` 可指定路径），但发布产物只在 Windows 上构建。

## 发布流程

推送到 `main` 只跑测试与打包验证；推送 `v*` 标签后，GitHub Actions 在 `windows-latest` 上：

1. 拉取并校验固定版本的 ffmpeg、人声分离模型、降噪模型（SHA-256 记录在 `scripts/assets_manifest.py`）；
2. 断言 ffmpeg 含 `rubberband`、`arnndn` 等滤镜与 `libx264`、`aac`、`libmp3lame` 编码器；
3. 运行测试，用 PyInstaller 打出便携文件夹 `dist/MusicToolbox/`；
4. 用 `--self-check` 与一次真实转换做冒烟测试；
5. 压缩成 `MusicToolbox-portable-win64.zip` 并生成 `.sha256`，自动创建 GitHub Release。

发布前把 `app/__init__.py` 里的 `__version__` 改成与标签一致（例如 `v1.0.0` ↔ `1.0.0`）。

## 许可与声明

- 本程序代码：MIT。
- 内置 FFmpeg 为独立可执行文件（GPL v3），其他组件许可见 `THIRD_PARTY_NOTICES.md`。
- 本软件仅供个人教学与学习使用；请只处理你有权使用的内容。
