// Only use typed receipts from the active attempt. Free-form model output and
// project text belong in the log, never in a recommendation to spend more.
function budgetAdvice(b) {
  if (b.remaining === 0) {
    return {title:'研发请求已达上限', guidance:'先核对本项目已用次数。需要继续时再调整上限，已消耗的次数会保留。'};
  }
  for (const [key, missing, label] of [
    ['tokens','tokens_unknown','Token 用量'],
    ['usd','cost_unknown','费用估算'],
    ['seconds','seconds_unknown','请求时长']
  ]) {
    if (b.limits?.[key] && b[missing] > 0 && !b.in_flight) {
      return {title:label+'记录不完整', guidance:'先核对缺失的用量记录。未知用量不能按零计算，单纯提高请求次数不能解除暂停。'};
    }
  }
  return {title:'用量限制阻止了派发', guidance:'在项目预算中核对触发暂停的项目和累计用量，再决定是否调整上限。'};
}

export function diagnosis(run, active) {
  if (!active?.id || !run || run.replay || run.stage !== active.id ||
      !['failed','ready'].includes(run.status)) return null;
  const node = run.nodes?.find(n => n.id === active.id);
  if (node && (node.status !== active.status || node.attempt !== active.attempt)) return null;
  const pause = run.pause?.reason, budget = run.budget || {};
  if (pause === 'receipt_pending' || budget.pending > 0) {
    const ids = run.pause?.pending_request_ids || budget.pending_request_ids || [];
    const tag = ids.length ? `待核对请求编号：${ids.slice(0, 6).join('、')}。` : '';
    return {
      title: '有请求尚未核对（已禁止自动重发）',
      guidance: `${tag}请求可能已计费。请先核对服务商的调用记录，再点击「确认回执」继续，系统不会自动重发。`,
    };
  }
  if (pause === 'budget_exhausted') return budgetAdvice(budget);
  if (run.status !== 'failed' || active.status !== 'failed') return null;

  const route = run.orchestration?.router?.decisions?.at(-1);
  const category = route?.node === active.id && active.attempt > 0 &&
    route.attempt === active.attempt ? route.category : null;
  if (pause === 'review_dispute') {
    return {title:'补证后仍有争议', guidance:'本版已停止复核。核对阻塞条款和实测结果，从此版继续调整方案并重新验收。'};
  }
  if (pause === 'retry_limit') {
    return {title:'补证未解决问题，已停止重试', guidance:'当前版本保留了每次操作和失败原因。核对分工或调整方案后，点「从此版继续」建立新版本。'};
  }
  if (category === '变更范围') {
    return {title:'需要调整变更范围', guidance:'从原版本发起新迭代，说明要修改的文件和需要重新验收的行为。'};
  }
  if (pause === 'stalled') {
    if (active.id === 'review' && run.review_hold?.items?.length) {
      return {title:'审查需要补证', guidance:'对照阻塞条款，补充可复现的操作、预期和实测结果。每个阻塞角色只有一次补证机会。'};
    }
    return {title:'已暂停重复尝试', guidance:'先对照节点日志，记录新增的复现证据或已做的调整。没有新线索时请保留当前版本。'};
  }
  if (category === '证据') {
    return {title:'需要核对交接证据', guidance:'在质量验收中核对冻结规格、上游产物和本次检查对应的版本。'};
  }
  if (category === '环境') {
    return {title:'需要检查运行环境', guidance:'在节点日志中核对本机依赖和文件访问情况，先排除环境问题。'};
  }
  if (active.id === 'meeting' && run.research?.sufficient === false) {
    return {title:'产品调研资料不足', guidance:'查看「产品调研与取舍」中的缺口，检查对应的公开页面能否访问。资料不足时不应重复调用模型。'};
  }
  if (Number.isInteger(node?.attempt_start) && node.attempt_start >= 0) {
    const failures = (run.agent_runs || []).slice(node.attempt_start)
      .filter(a => a.node === active.id && a.status === 'failed');
    const codes = new Set(failures.map(a => a.output?._reason));
    if (codes.has('context_limit')) {
      return {title:'模型上下文超限', guidance:'精简输入材料或选择支持更长上下文的模型。增加请求次数无法扩大上下文。'};
    }
    if (codes.has('output_limit')) {
      return {title:'模型输出被截断', guidance:'核对失败角色的输出上限，缩小单次生成范围或换用支持更长输出的模型。'};
    }
    if (codes.has('transport_unknown')) {
      return {title:'请求结果不确定', guidance:'核对服务商调用记录和本机连接状态，确认请求结果前请勿重复提交。'};
    }
  }
  return {title:'当前节点未通过', guidance:'打开节点日志，核对本次失败的操作和检查结果，确认原因后再决定是否继续。'};
}
