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

### 修图助手

在「助手」中配置接口和模型后，可以直接输入“先将天空曝光调到 -18，再在右下角加上 LAUNCH”。助手先在副本上执行，展示候选图和步骤。选择并应用后，一次撤销即可恢复组合编辑前的状态。日常修图和组合编辑共用一个语言模型。「偏好与隐私」中可以管理预览授权、长期偏好及草稿记忆。需要生成新画面时，可添加支持 OpenAI 兼容图片接口的生图模型（支持图片数据或结果链接）。生成新图使用 images/generations，参考当前照片重绘使用 images/edits，发送参考预览前会单独确认，生成结果可以另存为 PNG。

语言模型支持 OpenAI Chat Completions 和 Anthropic Messages。输入栏的思考档位随当前地址和模型保存。OpenAI 兼容接口使用 `reasoning_effort`，Anthropic Messages 使用自适应思考和 `output_config.effort`。选择「默认」时沿用模型端设置。档位的可用性由模型和接口决定。

点击输入栏的思考档位可打开滑杆。Windows 上可点击麦克风听写，识别的文字会填入草稿。听写使用与界面语言对应的 Windows 本地语音识别器，需安装对应语音包并允许桌面应用访问麦克风。

助手顶部的「＋」会保留旧对话并新建会话。点击「历史」可显示或隐藏左侧会话栏。单击记录切换对话，右键记录可重命名或删除。对话保存在本机；重新打开历史会话可找回消息、候选预览、生成图片及输入草稿。有关联照片时会通过编辑器重新打开文件；历史方案只有在照片和编辑起点匹配时才能应用。原图缺失或内容已变时，仍可阅读记录和继续文字聊天。

例如“如果有两个人，只提亮左边那位”，助手可以先在本地检测，再按从左到右的人脸序号继续编辑。应用候选方案时，如果连续三次在可比较的选项中选择相似的磨皮、锐化、色温或滤镜，助手会询问是否记住。确认后可在「偏好与隐私」中修改这条偏好。

在「偏好与隐私」允许当前模型读取预览后，助手可以按需请求整图、人脸或当前蒙版的预览。每次会先发送问题与编辑状态，模型请求后才提供图像。识别天空使用上面的可选 CPU 推理依赖，首次使用需确认下载约 4.4 MB 的模型。

从项目根目录运行 `.\.venv\Scripts\python.exe -m eval.assistant_eval` 可离线检查参考计划。真实模型评测使用 `--endpoint` 和 `--model`，需要认证时从环境变量 `SHOWPICTURE_EVAL_KEY` 读取密钥。对同一接口可重复传入 `--model` 比较模型。每次报告位于 `vertify/assistant-eval/`。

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

编辑器的 React 开关位于 `assets/squish-switch/`。桌面应用加载随项目提供的本地构建产物。修改 JSX 或 CSS 后，在项目根目录重新构建。

```powershell
npm.cmd --prefix assets/squish-switch ci
npm.cmd --prefix assets/squish-switch run build
```

轻量回归测试覆盖旧版草稿、构图坐标映射、批量导出文件名和调色 LUT，使用程序生成的样本。在项目根目录运行以下 PowerShell 命令。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
New-Item -ItemType Directory -Path .\vertify -Force | Out-Null
.\.venv\Scripts\python.exe -m pytest -q -o cache_dir=vertify/pytest-cache --basetemp=vertify/pytest
```
