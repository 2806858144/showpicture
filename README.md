# ShowPicture 桌面修图工具

ShowPicture 是《数字信号与图像处理》课程的实践项目。界面使用 PySide6（Qt Widgets），图像算法使用 OpenCV 和 NumPy。编辑参数保存在当前会话中。拖动滑块时后台更新预览，导出时从原图重新应用当前参数，保留裁剪后的实际像素尺寸。

## Windows 启动

在仓库根目录运行（已在 Python 3.12 上验证）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

也可以在启动命令后附上图片路径。依赖安装完成后，修图和人脸检测均可离线使用。

将图片拖入窗口即可打开，拖动面板左侧的分隔条可调整宽度。调整面板可以用滚轮、右侧滚动条或拖动空白处来滚动。参数旁的「重置」恢复当前参数的默认值。

「编辑」菜单提供撤销（Ctrl+Z）、重做（Ctrl+Shift+Z）和重置编辑。一次连续拖动滑块或曲线点记为一步，编辑历史随当前图片保存于会话中，打开其他图片时清空。「外观」菜单可切换浅色和深色，应用会记住上次选择。

## 功能

- **构图**：自由裁剪或锁定 1:1、4:3、16:9、3:2，使用三等分参考线并查看实际像素尺寸，支持顺时针或逆时针旋转 90°。
- **调色**：光感、亮度、曝光、对比度、色温、色调、饱和度、整体 RGB 与独立 R/G/B 五点曲线、实时亮度直方图、亮度直方图均衡化、六个色彩范围的 HSL。
- **细节**：高斯平滑、反遮罩锐化、暗通道先验去雾、基于 YuNet 检测和双边滤波的局部人脸磨皮。人脸蒙版在边缘羽化，并降低眼睛和嘴部的处理强度。
- **文字和水印**：在同一标签页的两个折叠面板中分别设置内容、位置、颜色、相对字号和不透明度。颜色按钮带色块，文字可输入中文。
- **预览和导出**：按住「查看原图」对照原始图片。导出时可选择 PNG 或 JPEG、调整 JPEG 质量，并查看编码预览、尺寸和文件大小。透明背景在导入时合成为白色。

## 源码目录

| 目录 | 职责 |
| --- | --- |
| `editor/` | 主窗口、编辑状态、后台预览与导出调度 |
| `fileio/` | 图片读取、格式转换和写入 |
| `geometry/` | 裁剪、旋转及缩略预览 |
| `tone/` | 调色、曲线、均衡化和 HSL |
| `detail/` | 平滑和锐化 |
| `dehaze/` | 暗通道先验与透射率细化 |
| `portrait/` | 人脸检测、局部磨皮和 YuNet 模型 |
| `overlay/` | 文字和可见水印 |

## 模型来源

随项目提供的 `face_detection_yunet_2023mar.onnx` 来自 [OpenCV Zoo YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)，模型许可见 [YUNET-LICENSE.txt](portrait/YUNET-LICENSE.txt)。
