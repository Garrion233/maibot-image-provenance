# 图片来源凭证 — 本地验证记录

- 日期：2026-12-21
- 插件目录：`E:\Workspace\maibot-image-provenance`
- 运行环境：MaiBot 1.5.0 源码目录的 `.venv`（SDK 2.24.0、Python 3.12）
- 命令（在插件目录运行）：

```bash
python -B -m unittest discover -s tests
```

（使用安装了 MaiBot 1.5.0 依赖的 Python 环境，例如 MaiBot 的 `.venv`。）

- 结果：**64 tests OK**（最新一次 0.363 秒）
- 网络：**没有调用真实 OpenAI / Sightengine API**；所有 HTTP 都使用注入的 fake transport 或 fake urllib opener。

## 覆盖

- 配置默认值/范围/校验：`plugin.enabled=false`、OpenAI 参数、Sightengine 默认关闭、密码字段 widget、API Key 不从环境变量回退。
- manifest：id / version / host 1.5.0–1.5.99 / sdk 2.24.0–2.99.99 / capabilities / 仓库 URL。
- 工具注册：`image_provenance_check`，`visibility="visible"`，参数 `msg_id`（必填）+ `image_index`（默认 0），timeout_ms；描述含“未检出不能证明不是 AI 生成”。
- 指令注册：`ai_image_provenance`，`permission="public"`，`/AI吗` 正则匹配（大小写不敏感）。
- 取图：Maisaka `context.resolve_image`；失败后 `message.get_by_id` + image hash；从不请求 `include_binary_data=True`；`image.get_by_hash` 的 base64 读取；当前消息 / reply 目标 / 多图 limit / 序号越界。
- OpenAI：multipart 请求字段、鉴权头、地址、超时/代理参数；逐条解析 c2pa / synthid、无顶层 outcome；detected / not_detected；未知信号容错；格式错误、空结果；400/401/403/404/429(Retry-After)/5xx；网络超时/SSL/响应过大。
- Sightengine：默认关；仅 OpenAI 成功且未检出时调用；请求字段；评分三种响应形态；0.8/0.4 阈值；缺失凭据/401/403/429/500/invalid。
- Service：OpenAI detected 跳过 Sightengine；OpenAI 失败不调 Sightengine；并发串行锁；429 内存冷却；Sightengine 独立冷却。
- 文案：未检出的“不能证明不是 AI 生成”说明；detected 信号/模型；Sightengine 评分免责声明；notice/error 优先级。
- 仓库元数据：MIT LICENSE、THIRD_PARTY_NOTICES（Hitori2136、MIT 全文、来源链接、无源码复制）；README 致谢 Hitori2136 与 linyuchen；无参考 logo；config.example.toml 可解析；config_schema.json 生成物。

## 独立重写自查（2026-12-21，第二轮）

report-guard 指出的重合已全部重写，不是换标点或改词序：

- `provenance/result_text.py`：重写评分档位函数（`score_band` / `score_number`）、阈值文案（改为“偏向 AI 生成 / 不能确定 / 偏向非 AI 生成”）、明细字段与全部用户文案；移除与参考同名的 `sightengine_verdict` / `sightengine_score`。
- `provenance/models.py`：改为 `SignalFinding` / `SightengineScore`，字段 `kind` 和 `cooldown_seconds`；成功判断改为 `usable` 属性，重写字段与属性结构。
- `provenance/sightengine_client.py`：评分解析改为 `_unwrap_candidate` / `_unit_interval` / `_status_ok` / `read_genai_fraction` 新结构；请求字段顺序、错误文案与 HTTP 映射均重写。
- `provenance/openai_client.py`：重写等待时间解析、信号解析和状态映射，全部提示文案改独立表达。
- `provenance/http_client.py`：改用 `HttpReply` / `TransportFailure` / `send_multipart`，multipart 改用 bytearray 逐段写入；TLS/代理处理器重新组装。
- `provenance/service.py`、`plugin.py`、`provenance/image_source.py`：适配新类型、改写重复的验证/循环结构和无图提示；配置描述同步改安全提示。
- README：改写结果示例文字、评分分档说明，并补充 `api_base` 非 HTTPS 明文传 API Key、`ssl_verify=false` 的中间人风险。测试命令保持无本机绝对路径。
- CHANGELOG：保留 lead 已改好的“未检出不能证明不是 AI 生成”措辞。

### 自查方法

1. 读取参考 `astrbot_plugin_ai_image_detector/main.py`，与 `plugin.py` + `provenance/*.py` 做空白归一化后的 `difflib.SequenceMatcher` 长公共子串检查（阈值 ≥20 字符；另看未过滤全部块）。
2. 对归一化非空行求精确交集，并用动态规划求最长连续相同行块。
3. 抽取参考中的连续中文段（CJK 与常见中文标点），检查长度 ≥8 字符的片段是否出现在我们的生产代码/README。
4. `tests/test_independence.py` 固化 21 个参考特征句/标识符作防回归指纹（故意引用参考句，仅测试文件），检查它们不出现在随插件发布的生产文件里。

### 自查结果

- 连续相同归一化行：最多 **3 行**（`sightengine_client.py` 的文档字符串结尾 + `from __future__ import annotations` + `import asyncio`；其余为 0–2 行 import/声明），没有逻辑块。
- 长度 ≥8 字符的共享中文连续段：**0**。
- 剩余 ≥20 字符的归一化公共块：均为通用 import / 标准库调用 / 异常处理 / HTTP multipart 协议字面量 / API 端点与文档 URL / 方法签名等；最长 65 字符是 Sightengine 端点 URL 常量 `https://api.sightengine.com/1.0/check.json`，另一处 54 字符为 Python 标准库 import 序列。用户文案与响应解析逻辑没有共享长块。
- 测试数由 59 增至 **63**（新增 3 个独立重写指纹检查 + 1 个安全提示/可移植测试命令检查），全通过；8004 烟测后又新增 `create_plugin` 工厂防回归测试，**64 tests OK**。

## 额外本地校验（不联网）

- 使用 MaiBot 1.5.0 的 `ManifestValidator(host_version="1.5.0", sdk_version="2.24.0")` 校验 `_manifest.json`：**valid True，errors []，warnings []**。
- `config_schema.json` 由 `ImageProvenancePlugin().get_webui_config_schema(...)` 重新生成，sections = plugin / openai / sightengine。
- 插件 `get_components()`：COMMAND `ai_image_provenance`（public）、TOOL `image_provenance_check`（visibility=visible）。
- 8004 隔离实例烟测（2026-12-21）：v0.1.0 缺 `create_plugin` 工厂 → 已补；重启后 7 个插件加载成功，runtime API 确认 tool/command 注册。
- 无 API Key 烟测：3 张用户图 `/AI吗` 均走通取图并回缺 Key；自然语言问图时 Planner 实际调用 image_provenance_check（返回缺 Key）；未发真实 API 请求。
- 未修改 8002 或 topic-silence-guard 仓库。
