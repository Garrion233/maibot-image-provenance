# Third-party notices

本插件是独立重写的 MaiBot 插件。它没有复制参考项目的源代码、logo 或其他图片资源；以下项目仅在**功能流程与产品思路上**提供了参考，特此致谢并按原项目要求保留其版权与许可声明。

## Hitori2136/astrbot_plugin_ai_image_detector

- 来源：https://github.com/Hitori2136/astrbot_plugin_ai_image_detector
- 许可证：MIT
- Copyright (c) 2026 Hitori2136
- 借鉴内容：以 `/AI吗` 指令配合当前消息或引用图片触发检测的交互流程；优先检查 OpenAI 内容来源信号，再按需用 Sightengine genai 评分补充的产品思路；以及“先给出明确结论，再附可选明细”的回复结构。
- 本插件未复制该项目的源代码；实现基于本插件作者编写的代码和 OpenAI 官方内容溯源文档。未使用其 logo 或任何图片资源。

原项目 README 还感谢了其灵感来源 [linyuchen/lucky-lillia-plugin-aiimgdetector](https://github.com/linyuchen/lucky-lillia-plugin-aiimgdetector)；本插件也在 README 的「致谢」中注明，以保留来源脉络。

### Hitori2136/astrbot_plugin_ai_image_detector 的 MIT 许可证全文

```text
MIT License

Copyright (c) 2026 Hitori2136

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## OpenAI Content Provenance API 文档

- 中文指南：https://developers.openai.com/zh-Hans/api/docs/guides/content-provenance
- API reference：https://developers.openai.com/api/reference/resources/content_provenance_checks/methods/create
- 用途：核对 `POST /v1/content_provenance_checks` 的请求/响应字段、支持的图片格式与限制，以及 `not_detected` 的正确解释。
- 文档只用于接口行为参考；OpenAI 的名称、产品名和文档内容归其各自权利人所有。
