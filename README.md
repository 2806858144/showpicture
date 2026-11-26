# ShowPicture 桌面修图工具

## 项目背景

ShowPicture 是参考修图软件（醒图，snapseed，泼辣修图等）实现部分功能的一个桌面修图工具，用户可以导入图片、预览处理效果并导出成品。

## 开发框架

项目使用 **Python** 开发，桌面界面采用 **PySide6（Qt Widgets）**，图像处理使用 **OpenCV** 和 **NumPy**。界面与算法按功能分模块组织，预览在后台渲染，导出时基于原图生成结果。

## 启动流程

在 Windows x64 上，当前依赖提供 CPython 3.11 至 3.14 的安装包。项目已在 Python 3.12 上验证运行，其余版本尚未实测。

在项目根目录打开 PowerShell。首次运行时，使用符合上述范围的 Python 创建虚拟环境并安装依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

安装完成后，在项目根目录执行以下命令启动应用。

```powershell
.\.venv\Scripts\python.exe main.py
```

### 可选的本地抠图

需要自动抠图时，在项目根目录补装 CPU 推理依赖。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-cutout.txt
```

打开图片后选择右侧「抠图换底 → 抠出主体」。首次使用下载约 176 MB 的 U²-Net 模型，模型缓存完成后可离线抠图。可保留透明背景，也可选择纯色；抠图结果会随草稿保存。[rembg 模型说明](https://github.com/danielgatis/rembg#models)

## 已实现功能

- **构图**支持裁剪、旋转、拉直、镜像和透视校正。
- **调色**包括自动调色、白平衡取样、分区明暗调整、曲线、HSL 和直方图均衡。局部调色支持径向蒙版和线性渐变蒙版。
- **图像增强**包括降噪、平滑、锐化、去雾、污点修复笔刷和基于人脸检测的局部美颜。照片滤镜和人脸滤镜都可收藏。
- **文字**可从模板创建，也可在画布上直接编辑。多文字层支持复制、排序、显隐和键盘微调，可用于署名和可见水印。
- **草稿和编辑参数**可保存为 `.showpicture` 草稿并重新打开，或选择工具组复制、粘贴到另一张图片。草稿保存原图引用和编辑参数。
- **预览和导出**支持画布缩放、平移、原始像素预览、完整原图查看和同构图分割对比。支持 PNG、JPEG、批量导出和导出队列。
- **界面**支持简体中文和英文、跟随系统或手动选择明暗主题，以及动态主题配色、自选主题色和纯黑模式。

在「调色 → 一键调色风格」中可以选择内置效果，也可以记录自己的风格。新记录包含照片的明暗、色彩特征，以及已用调色工具在标准色卡上的颜色变化。在相同取样画面上切回风格可还原调色状态；换图时只用该风格涉及的工具匹配效果。内置目标由本项目设定，暗部和亮部参考了按直方图百分位分析色阶的方法。[Photoshop 自动校色说明](https://helpx.adobe.com/photoshop/desktop/adjust-color/color-corrections/apply-auto-tone-auto-contrast-and-auto-color.html)

人脸检测使用随项目提供的 YuNet 模型。[模型来源](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) · [模型许可](portrait/YUNET-LICENSE.txt)

## 开发验证

`editor/window.py` 负责界面和工作区协调。撤销重做、调色风格存储、草稿会话和导出流程分别由 `editor/edit_history.py`、`editor/tone_style_store.py`、`editor/draft_session.py` 和 `editor/export_workflow.py` 处理。

轻量回归测试覆盖旧版草稿、构图坐标映射、批量导出文件名和调色 LUT，使用程序生成的样本。在项目根目录运行以下 PowerShell 命令。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
New-Item -ItemType Directory -Path .\vertify -Force | Out-Null
.\.venv\Scripts\python.exe -m pytest -q -o cache_dir=vertify/pytest-cache --basetemp=vertify/pytest
```
