# 选择 API 服务

从左下角打开「设置 → API 服务」，点击「添加服务」，选择与密钥签发平台和地域匹配的预设。核对基础地址，填写该平台签发的 API 密钥和有权调用的模型名称。模型名可以修改，预填值仅供起步。测试连接会发送一次简短请求，可能消耗额度。

## 切换模型

- **本次对话**。点首页输入框底部的模型名称。它会用于后续对话和新生成项目中未单独绑定服务的角色。已保存的服务配置不变。
- **长期使用**。进入「设置 → API 服务 → 编辑」，更改「服务模型」并保存。基础地址不变时可以留空密钥栏，沿用已保存的密钥。切换服务商或地址请重新填写。
- **查找其他模型**。点击「读取模型列表」后，合流向选中的 API 请求模型清单，不发送项目内容。部分服务不支持列出模型，此时可直接输入服务商给出的模型 ID。CLI 模型请在对应服务的编辑页修改。

以 DeepSeek 官方接口为例，V4.1 Flash 的调用名为 `deepseek-flash`，V4 Pro 为 `deepseek-v4-pro`。实际版本可能更新，见 [DeepSeek 模型说明](https://api-docs.deepseek.com/quick_start/pricing/)。

## 调整项目的输出上限

从左下角进入「设置 → API 服务」，编辑项目所用的服务。把「项目输出上限」留空即可自动分配。需要指定数值时，填写 1,024 至 131,072 的整数并保存。该值按每个角色的每次 API 请求生效，绑定到其他服务的角色沿用各自的设置。本机 CLI 由对应工具管理。

| 自动分配时的请求 | 每次最多输出的 token 数 |
| --- | ---: |
| DeepSeek 官方 Chat Completions 接口，模型名以 `deepseek-` 开头，项目常规节点 | 32,768 |
| 同一接口生成或返修完整文件 | 65,536 |
| 其他模型 API 的项目节点 | 8,192 |

这项设置只控制项目执行，不影响试连或普通对话。数值是请求上限，实际支持范围取决于服务商、模型和剩余上下文。设置过大可能被接口拒绝，长回复也可能增加费用。中转服务请按该服务实际支持的范围设置。[DeepSeek 接口参数说明](https://api-docs.deepseek.com/api/create-chat-completion)

如果提示回复被截断，可在协作台展开角色查看该次用量和上限。调整设置后回到原项目，点击「重试节点」。任务编排、设计评审和分工编码会先核对现有结果，复用输入与角色配置仍匹配的有效结果。历史尝试保存在「其他尝试」中。

## 接入说明

如果已在电脑上登录 Codex，可以通过「本机发现」接入。使用 OpenAI 预设则需要单独提供 OpenAI API 密钥。

合流会为 Claude 的原生 Messages 接口补上 `/messages`，为其余预设补上 `/chat/completions`。更换平台时请使用对应平台的密钥。分组用于查找接口，数据处理范围和地区限制请以服务商条款为准。

## 全球

| 服务与官方文档 | API 基础地址 | 模型示例或填写说明 |
| --- | --- | --- |
| [OpenAI · ChatGPT](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) | `https://api.openai.com/v1` | [gpt-5.4-mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) |
| [Claude · Anthropic](https://platform.claude.com/docs/en/api/overview) | `https://api.anthropic.com/v1` | [claude-haiku-5-5](https://platform.claude.com/docs/en/about-claude/models/overview) |
| [Gemini · Google](https://ai.google.dev/gemini-api/docs/openai) | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-4-hydrogen`，使用 Gemini API 的 OpenAI 兼容地址 |
| [Grok · xAI](https://docs.grok.com/developers/model-capabilities/text/comparison) | `https://api.x.ai/v1` | `grok-4.7` |
| [Mistral AI](https://docs.mistral.ai/inference/conversations/chat-completion) | `https://api.mistral.ai/openai/v1` | `mistral-small-latest`，使用 OpenAI 兼容路径 |
| [Groq](https://console.groq.com/docs/openai) | `https://api.groq.com/openai/v1` | [openai/gpt-oss-20b](https://console.groq.com/docs/models) |
| [OpenRouter](https://openrouter.ai/docs/api-reference/chat-completion) | `https://openrouter.ai/api/v1` | [openai/gpt-5.4-mini](https://openrouter.ai/openai/gpt-5.4-mini)，保留发布方前缀 |
| [Cohere](https://docs.cohere.com/docs/compatibility-api) | `https://api.cohere.ai/compatibility/v1` | `command-a-plus-05-2026` |
| [Qwen · 新加坡](https://help.aliyun.com/zh/model-studio/base-url) | `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` | [qwen-plus](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)，使用新加坡地域密钥 |
| [Kimi · 国际站](https://platform.moonshot.ai/docs/guide/start-using-kimi-api) | `https://api.moonshot.ai/v1` | `kimi-k3.1-pro` |
| [Z.AI · GLM](https://docs.z.ai/guides/overview/quick-start) | `https://api.z.ai/api/paas/v4` | `glm-5.4`，使用国际站通用 API 密钥 |

## 中国

| 服务与官方文档 | API 基础地址 | 模型示例或填写说明 |
| --- | --- | --- |
| [DeepSeek](https://api-docs.deepseek.com/) | `https://api.deepseek.com` | `deepseek-flash`，可启用 [JSON 输出](https://api-docs.deepseek.com/guides/json_mode/) |
| [通义千问 · 北京](https://help.aliyun.com/zh/model-studio/base-url) | `https://dashscope.aliyuncs.com/compatible-mode/v1` | [qwen-plus](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)，也可换成业务空间专属地址 |
| [智谱 · GLM](https://docs.bigmodel.cn/cn/guide/start/quick-start) | `https://open.bigmodel.cn/api/paas/v4` | `glm-5.4` |
| [Kimi · 月之暗面](https://platform.moonshot.cn/docs/guide/start-using-kimi-api) | `https://api.moonshot.cn/v1` | `kimi-k3.1-pro` |
| [豆包 · 火山方舟](https://docs.volcengine.com/docs/82379/1494384?lang=en) | `https://ark.cn-beijing.volces.com/api/v3` | 填入[模型 ID 或推理接入点 ID](https://api.volcengine.com/api-explorer/?action=ChatCompletionsText&groupName=%E5%AF%B9%E8%AF%9D%28Chat%29+API&serviceCode=ark&version=2024-01-01) |
| [MiniMax](https://platform.minimax.cn/docs/api-reference/text-openai-api) | `https://api.minimax.cn/v1` | `MiniMax-M3.1-Flash` |
| [腾讯混元](https://cloud.tencent.com/document/product/1729/111007) | `https://api.hunyuan.cloud.tencent.com/v1` | `hunyuan-turbos-latest` |
| [百度千帆](https://cloud.baidu.com/doc/qianfan-api/s/wmwbl48n4) | `https://qianfan.baidubce.com/v2` | 填写已开通的模型标识或在线推理服务的 API 名称 |
| [硅基流动](https://docs.siliconflow.cn/cn/userguide/quickstart) | `https://api.siliconflow.cn/v1` | 复制模型广场中的完整模型 ID，保留发布方前缀 |

## 本机和自定义接口

| 服务与官方文档 | 默认基础地址 | 如何确认模型名 |
| --- | --- | --- |
| [Ollama](https://docs.ollama.com/api/openai-compatibility) | `http://127.0.0.1:11434/v1` | 从「本机发现」选择，或复制 `ollama list` 中的名称 |
| [LM Studio](https://lmstudio.ai/docs/developer/openai-compat) | `http://127.0.0.1:1234/v1` | 启动本地服务，按服务页显示的端口和模型标识填写 |

列表未覆盖的平台可选择「自定义接口」。请先核对平台支持的协议，再填写服务商指定的 HTTPS 基础地址和模型名。本机回环地址可以使用 HTTP。仅提供其他协议的平台需要先通过兼容网关接入。

以上地址与模型示例于 2026 年 12 月 15 日按各平台公开文档核对。账号权限、可选模型和计费由各服务商管理。
