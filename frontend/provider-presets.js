// Public defaults only. Credentials and user-edited URLs belong to individual services.
// Keep regional endpoints separate: keys issued in one region may not work in another.
export const PROVIDERS = [
  {
    id: 'openai', name: 'OpenAI · ChatGPT', group: '全球', icon: 'openai',
    url: 'https://api.openai.com/v1', model: 'gpt-5.4-mini', protocol: 'openai', jsonMode: true,
    docs: 'https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create',
    hint: '请使用 OpenAI API 密钥。要沿用 Codex 登录，请选择本机 CLI。'
  },
  {
    id: 'anthropic', name: 'Claude · Anthropic', group: '全球', icon: 'anthropic',
    url: 'https://api.anthropic.com/v1', model: 'claude-haiku-5-5', protocol: 'anthropic', jsonMode: false,
    docs: 'https://platform.claude.com/docs/en/api/overview',
    hint: '使用 Anthropic 工作区的 API 密钥，通过原生 Messages 接口调用。'
  },
  {
    id: 'gemini', name: 'Gemini · Google', group: '全球', icon: 'gemini',
    url: 'https://generativelanguage.googleapis.com/v1beta/openai', model: 'gemini-4-hydrogen',
    protocol: 'openai', jsonMode: false, docs: 'https://ai.google.dev/gemini-api/docs/openai',
    hint: '使用 Google AI Studio 中的 Gemini API 密钥。'
  },
  {
    id: 'grok', name: 'Grok · xAI', group: '全球', icon: 'grok',
    url: 'https://api.x.ai/v1', model: 'grok-4.7', protocol: 'openai', jsonMode: false,
    docs: 'https://docs.grok.com/developers/model-capabilities/text/comparison'
  },
  {
    id: 'mistral', name: 'Mistral AI', group: '全球', icon: 'mistral',
    url: 'https://api.mistral.ai/openai/v1', model: 'mistral-small-latest', protocol: 'openai', jsonMode: false,
    docs: 'https://docs.mistral.ai/inference/conversations/chat-completion'
  },
  {
    id: 'groq', name: 'Groq', group: '全球', icon: 'groq',
    url: 'https://api.groq.com/openai/v1', model: 'openai/gpt-oss-20b', protocol: 'openai', jsonMode: false,
    docs: 'https://console.groq.com/docs/openai'
  },
  {
    id: 'openrouter', name: 'OpenRouter', group: '全球', icon: 'openrouter',
    url: 'https://openrouter.ai/api/v1', model: 'openai/gpt-5.4-mini', protocol: 'openai', jsonMode: false,
    docs: 'https://openrouter.ai/docs/api-reference/chat-completion',
    hint: '模型名称需包含发布方前缀，例如 openai/gpt-5.4-mini。'
  },
  {
    id: 'cohere', name: 'Cohere', group: '全球', icon: 'cohere',
    url: 'https://api.cohere.ai/compatibility/v1', model: 'command-a-plus-05-2026', protocol: 'openai', jsonMode: false,
    docs: 'https://docs.cohere.com/docs/compatibility-api'
  },
  {
    id: 'qwen-intl', name: 'Qwen · 新加坡', group: '全球', icon: 'qwen-intl',
    url: 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus', protocol: 'openai', jsonMode: false,
    docs: 'https://help.aliyun.com/zh/model-studio/base-url',
    hint: '使用百炼新加坡地域的密钥。其他地域请按控制台修改地址。'
  },
  {
    id: 'kimi-intl', name: 'Kimi · 国际站', group: '全球', icon: 'kimi-intl',
    url: 'https://api.moonshot.ai/v1', model: 'kimi-k3.1-pro', protocol: 'openai', jsonMode: false,
    docs: 'https://platform.moonshot.ai/docs/guide/start-using-kimi-api',
    hint: '使用 Moonshot 国际站密钥。国内站请选择「Kimi · 月之暗面」。'
  },
  {
    id: 'zai', name: 'Z.AI · GLM', group: '全球', icon: 'zai',
    url: 'https://api.z.ai/api/paas/v4', model: 'glm-5.4', protocol: 'openai', jsonMode: false,
    docs: 'https://docs.z.ai/guides/overview/quick-start',
    hint: '使用 Z.AI 通用 API 密钥。国内站请选择「智谱 · GLM」。'
  },
  {
    id: 'deepseek', name: 'DeepSeek', group: '中国', icon: 'deepseek',
    url: 'https://api.deepseek.com', model: 'deepseek-flash', protocol: 'openai', jsonMode: true,
    docs: 'https://api-docs.deepseek.com/'
  },
  {
    id: 'qwen', name: '通义千问 · 北京', group: '中国', icon: 'qwen',
    url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus', protocol: 'openai', jsonMode: false,
    docs: 'https://help.aliyun.com/zh/model-studio/base-url',
    hint: '使用百炼北京地域的密钥。也可以填入该业务空间的专属地址。'
  },
  {
    id: 'glm', name: '智谱 · GLM', group: '中国', icon: 'glm',
    url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-5.4', protocol: 'openai', jsonMode: false,
    docs: 'https://docs.bigmodel.cn/cn/guide/start/quick-start'
  },
  {
    id: 'kimi', name: 'Kimi · 月之暗面', group: '中国', icon: 'kimi',
    url: 'https://api.moonshot.cn/v1', model: 'kimi-k3.1-pro', protocol: 'openai', jsonMode: false,
    docs: 'https://platform.moonshot.cn/docs/guide/start-using-kimi-api'
  },
  {
    id: 'doubao', name: '豆包 · 火山方舟', group: '中国', icon: 'doubao',
    url: 'https://ark.cn-beijing.volces.com/api/v3', model: '', protocol: 'openai', jsonMode: false,
    docs: 'https://docs.volcengine.com/docs/82379/1494384?lang=en',
    hint: '填写火山方舟控制台的模型 ID 或已开通的推理接入点 ID。'
  },
  {
    id: 'minimax', name: 'MiniMax', group: '中国', icon: 'minimax',
    url: 'https://api.minimax.cn/v1', model: 'MiniMax-M3.1-Flash', protocol: 'openai', jsonMode: false,
    docs: 'https://platform.minimax.cn/docs/api-reference/text-openai-api'
  },
  {
    id: 'hunyuan', name: '腾讯混元', group: '中国', icon: 'hunyuan',
    url: 'https://api.hunyuan.cloud.tencent.com/v1', model: 'hunyuan-turbos-latest', protocol: 'openai', jsonMode: false,
    docs: 'https://cloud.tencent.com/document/product/1729/111007'
  },
  {
    id: 'qianfan', name: '百度千帆', group: '中国', icon: 'qianfan',
    url: 'https://qianfan.baidubce.com/v2', model: '', protocol: 'openai', jsonMode: false,
    docs: 'https://cloud.baidu.com/doc/qianfan-api/s/wmwbl48n4',
    hint: '填写千帆控制台中已开通的模型 ID 或在线推理服务的 API 名称。'
  },
  {
    id: 'siliconflow', name: '硅基流动', group: '中国', icon: 'siliconflow',
    url: 'https://api.siliconflow.cn/v1', model: '', protocol: 'openai', jsonMode: false,
    docs: 'https://docs.siliconflow.cn/cn/userguide/quickstart',
    hint: '从硅基流动的模型广场复制完整模型 ID，保留发布方前缀。'
  },
  {
    id: 'ollama', name: 'Ollama', group: '本机', icon: 'ollama',
    url: 'http://127.0.0.1:11434/v1', model: '', protocol: 'openai', jsonMode: false,
    docs: 'https://docs.ollama.com/api/openai-compatibility',
    hint: '填写 ollama list 中的模型名，或直接从「本机发现」接入。'
  },
  {
    id: 'lmstudio', name: 'LM Studio', group: '本机', icon: 'lmstudio',
    url: 'http://127.0.0.1:1234/v1', model: '', protocol: 'openai', jsonMode: false,
    docs: 'https://lmstudio.ai/docs/developer/openai-compat',
    hint: '启动 LM Studio 本地服务，核对端口并填写已加载模型的标识。'
  }
];

// Suggestions are public IDs, not a claim that a particular account has access.
// The saved model is always retained, including private deployments.
const common = {
  deepseek:['deepseek-flash','deepseek-v4-pro'],
  openai:['gpt-6.3-astra','gpt-6.2-sol','gpt-6.1-terra','gpt-5.4','gpt-5.4-mini','gpt-5.4-nano'],
  anthropic:['claude-sonnet-5-5','claude-opus-5-5','claude-haiku-5-5'],
  gemini:['gemini-4-carbon','gemini-4-neon','gemini-4-hydrogen','gemini-4-argon'],
  qwen:['qwen-plus','qwen-max','qwen-flash','qwen4-max','qwen3.7-plus','qwen3.8-flash'],
  glm:['glm-5.4','glm-5.3-flash'],
  mistral:['mistral-small-latest','mistral-medium-latest','mistral-large-latest'],
  groq:['openai/gpt-oss-20b','openai/gpt-oss-120b'],
  minimax:['MiniMax-M3.1-Flash','MiniMax-M4','MiniMax-M4-Highspeed','MiniMax-M3'],
};
common['qwen-intl']=common.qwen;
common.zai=common.glm;
const fetched=new Map();
const address=s=>(s.url||'').trim().replace(/\/+$/,'').replace(/\/(chat\/completions|messages)$/,'');
const key=s=>JSON.stringify([s.id,address(s),s.protocol]);
export function rememberModels(service,ids){
  if(service.id)fetched.set(key(service),ids);
}
export function presetFor(service){
  const url=address(service);
  return PROVIDERS.find(p=>p.protocol===(service.protocol||'openai')&&
    (p.url===url||(p.id==='deepseek'&&url===p.url+'/v1')||(p.id==='anthropic'&&url+'/v1'===p.url)));
}
export function modelChoices(service){
  const p=presetFor(service);
  const suggestions=p?[p.model,...(common[p.id]||[])]:[];
  return [...new Set([service.model,...(fetched.get(key(service))||[]),...suggestions].filter(Boolean))];
}
export function modelLabel(id){
  const labels={'deepseek-flash':'V4.1 Flash','deepseek-v4-flash':'V4.1 Flash（旧别名）','deepseek-v4-pro':'V4 Pro'};
  return Object.hasOwn(labels,id)?labels[id]+'  ·  '+id:id;
}
