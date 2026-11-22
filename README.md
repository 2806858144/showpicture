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

- **构图**：支持裁剪、旋转、拉直、镜像和透视校正。
- **调色**：支持自动调色、白平衡取样、分区明暗调整，以及曲线、HSL 和直方图处理。
- **图像增强**：平滑、锐化、去雾，以及基于人脸检测的局部美颜。
- **文字**：添加和编辑文字，或从主题模板生成文字。可用普通文字制作署名或可见水印。
- **预览与导出**：支持缩放与平移、原始像素预览、原图对比，以及 PNG 和 JPEG 导出。

在「调色 → 一键调色风格」中可以选择内置效果，也可以记录自己的风格。新记录包含照片的明暗、色彩特征，以及已用调色工具在标准色卡上的颜色变化。在相同取样画面上切回风格可还原调色状态；换图时只用该风格涉及的工具匹配效果。内置目标由本项目设定，暗部和亮部参考了按直方图百分位分析色阶的方法。[Photoshop 自动校色说明](https://helpx.adobe.com/photoshop/desktop/adjust-color/color-corrections/apply-auto-tone-auto-contrast-and-auto-color.html)

人脸检测使用随项目提供的 YuNet 模型。[模型来源](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) · [模型许可](portrait/YUNET-LICENSE.txt)
