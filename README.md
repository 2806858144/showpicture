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

## 已实现功能

- **构图**：裁剪和旋转图片。
- **调色**：调整明暗和色彩，支持曲线、HSL 和直方图处理。
- **图像增强**：平滑、锐化、去雾，以及基于人脸检测的局部美颜。
- **文字与水印**：在图片上添加文字和可见水印。
- **预览与导出**：支持实时预览、原图对比，以及 PNG 和 JPEG 导出。

人脸检测使用随项目提供的 YuNet 模型。[模型来源](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) · [模型许可](portrait/YUNET-LICENSE.txt)
