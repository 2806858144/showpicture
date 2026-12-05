# 本地离线语音模型目录

ShowPicture 的本地语音输入（可选依赖 `requirements-speech.txt`）默认在此目录存放并读取 `SenseVoice-Small (int8)` 模型文件：

```text
models/speech/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/
├── model.int8.onnx
└── tokens.txt
```

- 首次点击 AI 助手中的语音输入按钮时，程序会自动下载并解压以上两个文件到本目录。
- 因单个模型文件约 228 MB（超过 GitHub 100 MB 单文件限制），模型权重已通过 `.gitignore` 排除，不会提交到 Git 仓库。
- 如需自定义模型路径，可设置环境变量 `SHOWPICTURE_SPEECH_MODEL_DIR` 指向包含 `model.int8.onnx` 和 `tokens.txt` 的目录。
