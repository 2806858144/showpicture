# ShowPicture 项目协作指南

## 开始前

- 本指南适用于整个仓库。ShowPicture 是基于 Python、PySide6（Qt Widgets）、OpenCV 和 NumPy 的桌面修图工具。
- 先查 `git status --short --branch` 和相关差异，按当前分支的源码确认行为。保留用户已有改动。仅在用户明确要求时提交、推送或合并。
- 用户只要求核查进度、设计或审计条目时，按指定范围读取和汇报。区分当前代码、已有验证记录和本次实测。

## 启动与依赖

在项目根目录使用 PowerShell。已有 `.venv` 时可以直接执行最后一行。新建环境优先使用项目已验证的 Python 3.12。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

自动抠图使用 `requirements-cutout.txt` 中的可选 CPU 推理依赖，首次使用会下载 U²-Net 模型。基础启动和其他功能应继续支持只安装 `requirements.txt` 的环境。

## 代码入口

| 位置 | 职责 |
| --- | --- |
| `main.py`、`editor/window.py` | 应用启动、主窗口、工具与编辑状态、撤销重做 |
| `editor/tool_navigation.py`、`editor/workspace_routes.py`、`editor/preview.py` | 工具导航、工作区切换、画布交互与叠加层 |
| `editor/pipeline.py`、`editor/worker.py`、`editor/preview_cache.py` | `EditSettings`、渲染管线、后台任务及预览缓存 |
| `geometry/`、`tone/`、`detail/`、`dehaze/`、`filters/`、`portrait/`、`overlay/`、`cutout/` | 各工具的算法、参数或界面 |
| `fileio/images.py`、`fileio/drafts.py`、`editor/export_dialog.py`、`editor/batch_export.py` | 图像读写、草稿兼容、导出与批量导出 |

## 修改约定

- 图像处理逻辑放在对应功能模块，通过现有渲染管线接入预览和导出。保持原图和编辑参数快照可供重新渲染。耗时处理继续走后台任务，界面更新走 Qt 主线程。
- 修改编辑参数时沿用 `EditSettings` 和主窗口的历史记录机制。检查连续拖动是否合并为一次撤销。改动草稿字段时同步检查旧版草稿读取、字段校验和保存后重开。
- 修改渲染、坐标变换或缓存时，核对换图和连续操作后的最终预览。涉及裁剪、旋转、修复笔迹、局部区域或文字时，检查画布位置与实际导出位置。导出以原图渲染为基础，涉及透明度时分别核对 PNG 与 JPEG。
- 界面组件优先复用 `editor/widgets.py` 和现有主题样式。新增界面文案沿用 `editor/i18n.py` 的 `tr()` 与 `UiText`，同步 `editor/en.json` 的英文翻译及格式占位符。切换语言时保留已打开的图片和编辑状态。
- 设置沿用 `QSettings("ShowPicture", "ShowPicture")`。主题相关改动复用 `editor/theme.py` 和 `editor/style.qss`，动画遵循 `editor/theme_transition.py` 中的开关。文案、字号或交互有明确要求时按要求实现。

### 按钮、下拉框的高亮与焦点

- 普通操作按钮只在鼠标悬停时显示悬停底色。鼠标点击后移开、弹窗关闭或按钮文案变化后，背景和文字都应恢复常态。此规则也适用于图标按钮，以及「应用参数 → 撤销 → 再次应用」这种复用同一控件的操作。
- 鼠标点击留下的焦点与键盘导航焦点分别处理。使用 Tab 导航时保留可见焦点提示；持续选中样式仅用于确实处于选中状态的控件，如当前工具或已开启的开关。
- 新增或修改按钮时，在 Windows 窗口依次检查悬停、点击、移开鼠标、Tab 聚焦。涉及弹窗或按钮切换动作时，再检查返回后的显示。验收时将鼠标移到空白处，确认按钮没有残留底色或变色文字。
- 所有新增或修改的下拉框和下拉菜单按钮（如「调整范围」「一键调色风格」）都遵循同一规则：鼠标移入时触发控件高亮，点击展开时立即恢复常态。选择选项或取消菜单后，即使指针仍停在控件上，也保持常态；移开再移入才重新高亮。使用 Tab 聚焦时保留可见的键盘焦点提示。
- 验收下拉控件时，在 Windows 窗口分别走一遍「点击展开 → 选择选项」和「点击展开 → 按 Esc 取消」，检查展开时和关闭后的底色与文字颜色，再检查移开后重新悬停和 Tab 聚焦。

## 验证

- 小改动由用户自行验证。
- 本地测试脚本、样图、截图、测试草稿和导出结果统一放进 `vertify/<任务名>/`。`vertify/` 是项目约定的拼写，整个目录受 Git 忽略。运行已有脚本前先确认当前工作区有该文件。
- 仅用于本地验证的产物，以及与项目无关的本地文件，应通过 `.gitignore` 排除。`vertify/` 中的文件沿用现有忽略规则。位于其他位置的文件，按具体文件或目录路径补充忽略规则，并用 `git check-ignore -v` 确认。
- 根据改动范围做针对性验证。界面改动从实际入口操作，检查相关的点击、拖动、键盘或状态切换。涉及原生窗口、主题、布局或动画时，在正常 Windows 窗口中检查受影响的表现。设置自动化验证使用隔离的 `QSettings`（例如 `vertify/` 下的临时 INI）。
- 渲染和导出改动须检查实际生成的图片。根据改动核对输出尺寸、像素位置、颜色或透明通道。只修改文档时，核对引用、路径和命令即可。
- 交付时说明实测范围、结果和仍未验证的行为。Python 源码改动可用以下命令作基础检查，再运行相关功能验证。

```powershell
.\.venv\Scripts\python.exe -m compileall -q main.py editor geometry tone detail dehaze filters portrait overlay cutout fileio
git diff --check
```
