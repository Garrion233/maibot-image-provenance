# 更新日志

## 0.1.1 — 2026-12-21

### 修复

- 0.1.0 在 MaiBot 1.5.0 中加载失败。现在已修复，升级到 0.1.1 后可正常加载。

## 0.1.0 — 2026-12-21

### 新增

- 新增 MaiBot 1.5.0+ 图片来源凭证插件：通过 Planner 可选工具 `image_provenance_check` 或 `/AI吗` 指令检查图片中的 OpenAI 来源信号（C2PA 内容凭证 / SynthID 水印）。
- 支持同条消息带图或引用图片消息；工具用 `msg_id` + `image_index` 指向图片。
- 可选 Sightengine genai 补充评分，默认关闭，仅在 OpenAI 成功返回且未检出时调用。
- 配置项：OpenAI API Key/地址/超时/代理/CA/图片数/明细开关，以及 Sightengine 凭据。
- 明确的文案边界：未检出不能证明不是 AI 生成，也不是通用 AI 检测器。

### 其他

- 本插件为独立重写；没有复制参考项目的源代码或 logo。许可证与致谢见 `THIRD_PARTY_NOTICES.md` 和 README。
