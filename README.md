# 图片来源凭证 | Image Provenance

**仅检查 OpenAI 支持的来源信号（C2PA 内容凭证 / SynthID 水印），不是通用 AI 图片检测器。**
未检测到来源信号不能证明图片不是 AI 生成：其他模型、信号被压缩/截图/移除，或者图片从未带有这些信号，都可能让结果为「未检出」。

MaiBot 1.5.0+ 插件（plugin SDK 2.24.0+）。

## 功能

- **模型可选工具**：`image_provenance_check` 会出现在 Planner 工具列表中，由模型在合适时自行调用；不会对每条含图消息自动检测。
- **指令入口**：发送 `/AI吗`，可以在同一条消息里带图片，也可以先引用一张带图消息，再发送 `/AI吗`。所有用户都能使用。
- 两种入口共用同一套检测逻辑，结果口径一致。
- 检查 OpenAI Content Provenance API 返回的逐条 `results`：
  - `c2pa`：C2PA 内容凭证；
  - `synthid`：SynthID 水印。
- 可选 **Sightengine genai** 评分（默认关闭）：仅在 OpenAI 成功返回且未检测到任何支持信号时调用，分数只作补充参考，不是来源证明。

## 安装与启用

在 MaiBot 1.5.0+ 的插件页安装本插件（ID：`github.garrion233.image-provenance`），打开插件配置页，填写 OpenAI API Key 后保存，再启用顶部总开关。默认安装后为关闭状态。

插件需要 OpenAI 账号/组织具有 Content Provenance API 访问权限；没有访问权限时接口会返回 404。API Key 只从插件配置的 `openai.api_key` 读取（不做环境变量回退），不会发送给模型或写进日志。请勿把插件配置或 Key 分享给他人。

## 配置

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `plugin.enabled` | `false` | 总开关；启用前先确认 API Key 与规则。 |
| `openai.api_key` | 空 | OpenAI API Key；WebUI 中为密码输入框。 |
| `openai.api_base` | `https://api.openai.com/v1` | 可指向兼容网关；插件请求 `{api_base}/content_provenance_checks`。**如果写 `http://`，API Key 与图片会明文发送；请使用 `https://`。** |
| `openai.timeout_seconds` | `30` | 单次 HTTP 请求超时（5–300 秒）；OpenAI 与 Sightengine 共用。 |
| `openai.proxy` | 空 | 可选 HTTP/HTTPS 代理，例如 `http://127.0.0.1:7890`；不支持 socks。 |
| `openai.use_env_proxy` | `true` | 代理留空时是否沿用系统环境代理。 |
| `openai.ssl_verify` | `true` | 是否校验 HTTPS 证书。**关闭后不验证服务器身份，可能被中间人攻击；仅限可信本地调试临时关闭。** |
| `openai.ca_bundle` | 空 | 可选自定义 CA 证书（PEM）位置；填相对路径时以插件目录为基准。 |
| `openai.max_images_per_message` | `1` | `/AI吗` 指令单次最多检查的图片数（1–5）。 |
| `openai.show_details` | `false` | 是否附上 OpenAI 每一条信号的检测明细。 |
| `sightengine.enabled` | `false` | 是否启用 Sightengine 补充评分。 |
| `sightengine.api_user` / `api_secret` | 空 | Sightengine 凭据；secret 为密码输入框。 |

**安全提示：** `api_base` 若配置成 `http://`，OpenAI API Key 和图片都会以明文传输，请使用 `https://`。`ssl_verify=false` 会关闭证书和主机名校验，意味着放弃确认对端身份，可能遭受中间人攻击；不要在公网或长期配置里关闭，只应在完全可信的本地测试中临时使用。

Sightengine 的评分阈值固定为：`>= 0.8` 偏向 AI 生成、`>= 0.4` 不能确定、其余偏向非 AI 生成。回复会标明这是 Sightengine genai 的视觉模型评分，仅供参考，不是来源证明。

## 工具

`image_provenance_check`：

- `msg_id`（必填）：要检查的图片所在消息的 ID。模型可以用消息头里的 `msg_id` 指当前消息，或用同一消息头的 `quote` 值指被引用的消息。
- `image_index`（可选，默认 0）：该消息内的图片序号（从 0 开始）。
- 工具只读检查并返回文本，不会发送聊天消息；普通聊天不应调用。
- 工具直接出现在 Planner 的工具列表中（`visibility="visible"`），由模型自行决定是否调用，不需要先 `tool_search`。

工具取图顺序：先通过 MaiBot 的 Maisaka 上下文 `resolve_image` 读取；如果目标不在当前上下文，再按消息的图片 hash 用 `image.get_by_hash` 回退，因此引用的旧图片消息也有机会被检查。

## 指令

`/AI吗`（不区分 `AI` 大小写）：

1. 当前消息含图片：检查当前消息的图片（按配置最多检查 N 张）。
2. 当前消息没有图片、但引用了图片消息：读取被引用消息中的图片。
3. 都没有：回复如何带图的说明。

指令会发送检测结果并拦截这条消息的后续主链处理；不调用 LLM 生成结论。

## 结果文案

- 检出：`OpenAI 支持的来源信号已被检出：C2PA 内容凭证、SynthID 水印。`（有模型名时显示模型）。
- 未检出：`本次没有检出 OpenAI 支持的来源信号（C2PA 内容凭证 / SynthID 水印）。未检出不能证明不是 AI 生成：图片可能由其他模型生成，也可能经过压缩、截图、转码、元数据移除，或原本就没有这些信号。`
- 启用 Sightengine 后会追加 `Sightengine 参考分：0.93（偏向 AI 生成）`，并提示这是视觉模型评分、不是来源证明，也不能替代 OpenAI 来源信号。
- OpenAI 报错/限流/超时/无访问权限时直接说明检测不可用，不会把失败当成「未检出」，也不会转调 Sightengine。

## 隐私与限制

- 使用工具或 `/AI吗` 时，图片会上传给 OpenAI；开启 Sightengine 且符合条件时，图片也会上传给 Sightengine。请勿提交涉密、隐私或不愿分享的图片。
- 这不是通用 AI 检测器；它只检查 OpenAI 支持的 C2PA / SynthID 来源信号。C2PA 元数据可能被编辑/转换/分享移除；SynthID 是嵌入水印，但不是每张 OpenAI 生成内容都一定有。
- 请将结果作为审核证据之一；涉及高影响决策时结合人工复核。不要反复查询来逆向工程、移除或规避水印。
- OpenAI 官方文档：<https://developers.openai.com/zh-Hans/api/docs/guides/content-provenance>。官方文档也说明 `not_detected` 不能证明内容由人创作，也不能排除其他 AI 模型。
- 当前版本只支持图片消息（PNG、JPEG、WebP、GIF；OpenAI 文档的单文件上限为 50 MiB）。不处理音频、PDF 或任意 URL。
- 插件调用随 MaiBot 插件 RPC 的单帧大小/超时限制；插件对并发请求串行、对 429/5xx 做内存冷却，并有请求超时保护。

## 开发与测试

本插件不要求额外第三方依赖，HTTP 使用 Python 标准库；网络调用放在线程中，不阻塞 MaiBot 事件循环。纯 mock 测试不需要也不调用真实 API：

在已安装 MaiBot 依赖的 Python 环境（例如 MaiBot 的 .venv）里，进到仓库目录运行：

```bash
python -B -m unittest discover -s tests
```

测试覆盖：配置校验/默认值、工具与指令注册、消息与引用图片取图、OpenAI/Sightengine 响应解析、失败/限流/冷却、文案边界。

## 许可证与致谢

- 本插件：MIT，见 [LICENSE](LICENSE)。
- 感谢 [Hitori2136/astrbot_plugin_ai_image_detector](https://github.com/Hitori2136/astrbot_plugin_ai_image_detector)（MIT）：参考了它的交互流程和「OpenAI 来源信号优先、Sightengine 可选补充」的产品思路；本插件是独立重写，未复制其源代码或 logo。完整许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 同时感谢原项目提到的灵感来源 [linyuchen/lucky-lillia-plugin-aiimgdetector](https://github.com/linyuchen/lucky-lillia-plugin-aiimgdetector)，以及 OpenAI 官方 Content Provenance 文档。
