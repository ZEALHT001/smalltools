# 第三方组件与许可声明

本软件（音乐工具箱）以「便携工具」形式分发给个人使用。下列第三方组件随程序一起分发，其版权归各自作者所有。

## FFmpeg / FFprobe

- 项目：https://ffmpeg.org/ ，Windows 构建来自 https://github.com/BtbN/FFmpeg-Builds
- 使用方式：作为独立可执行文件由本程序以子进程方式调用，未修改其源码。
- 许可：GPL v3（本软件使用的构建启用了 GPL 组件，包括 libx264、libmp3lame、librubberband 等）。
- 随附许可文本：`ffmpeg-LICENSE.txt`。
- 源码获取：构建版本与对应的 FFmpeg / BtbN 仓库源码一致，详见上述站点。

## UVR / MDX-Net 人声分离模型（UVR_MDXNET_9482.onnx）

- 来源：https://github.com/k2-fsa/sherpa-onnx/releases/tag/source-separation-models
- 模型说明：该模型由 UVR 社区（https://github.com/TRvlvr/model_repo）公开，存放在 sherpa-onnx 的发布包中。
- 推理运行时：sherpa-onnx（Apache-2.0），https://github.com/k2-fsa/sherpa-onnx
- 单独使用：模型文件位于程序内 `resources/models/`。

## RNNoise 降噪模型（cb.rnnn）

- 来源：https://github.com/GregorR/rnnoise-models （BSD-3-Clause 模型仓库）
- 推理方式：FFmpeg 内置 `arnndn` 滤镜。

## Python 依赖

| 组件 | 许可 |
| --- | --- |
| customtkinter | MIT |
| tkinterdnd2 | MIT（内含 TkDND，BSD 许可） |
| Pillow | HPND / MIT-CMU |
| NumPy | BSD-3-Clause |
| sherpa-onnx | Apache-2.0 |
| requests | Apache-2.0 |
| yt-dlp | Unlicense |
| Python 运行时 | PSF License |

## 免责声明

本软件仅供个人教学与学习使用。下载相关功能仅处理公开可播放的免费内容，不包含账号登录、付费/会员内容或任何 DRM 绕过。请只处理你有权使用、或不侵犯他人权利的内容。因使用本软件产生的任何版权或其它责任由使用者自行承担。
