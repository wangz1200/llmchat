/**
 * 流式问答的模拟实现。
 *
 * 真实的 SSE 事件格式（见 app/api/chat.py）大致是：
 *   data: {"role": "assistant", "content": "…", "thinking": true}
 *   data: {"role": "tool", "name": "kb.search", "content": "…", "status": "running"}
 *   data: {"role": "reference", "content": "…"}
 *   data: [DONE]
 *
 * 这里用异步生成器产出同样语义的事件，接入后端时替换成 fetch + ReadableStream 即可。
 */
import { files } from './db'

export const models = [
  { value: 'gxllm', label: 'GX-LLM 企业模型', desc: '业务问答默认模型' },
  { value: 'qwen3_5-122b-a10b-ali', label: 'Qwen3.5 122B', desc: '长文档理解' },
  { value: 'deepseek-reasoner', label: 'DeepSeek Reasoner', desc: '深度推理' },
  { value: 'deepseek-flash', label: 'DeepSeek Flash', desc: '低延迟问答' },
]

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

let seed = 7
function random() {
  seed = (seed * 1664525 + 1013904223) % 4294967296
  return seed / 4294967296
}
const randomInt = (min, max) => Math.floor(random() * (max - min + 1)) + min

function pickFiles(count = 3) {
  const pool = files.filter((item) => item.parseStatus === 'parsed')
  return Array.from({ length: Math.min(count, pool.length) }, (_, index) => {
    const file = pool[(index * 5 + 2) % pool.length]
    return {
      name: file.name,
      snippet: `命中《${file.base}》中的相关段落，包含关键指标与执行要求，检索得分 ${(
        0.92 - index * 0.07
      ).toFixed(2)}。`,
      score: Number((0.92 - index * 0.07).toFixed(2)),
    }
  })
}

function buildAnswer(prompt) {
  const text = prompt.trim()

  if (/文档|资料|知识库|有哪些|目录/.test(text)) {
    return {
      thinking: '这是一个知识库清单类问题。先统计已入库文档的总量与分类，再按最近更新排序，最后给出可继续追问的方向。',
      content:
        '当前知识库共收录 **26 份文档**，其中 22 份已完成解析并向量化，累计 **2,846 个检索片段**。按类别整理如下：\n\n' +
        '### 制度与规范\n' +
        '- 《数据安全管理制度》— 账号权限、数据分级、审计要求\n' +
        '- 《财务报销管理制度》— 报销流程、额度标准、审批链\n' +
        '- 《系统运维手册》— 部署架构、巡检项、故障处置\n\n' +
        '### 经营与业务\n' +
        '- 《2026年第三季度经营分析报告》— 营收、毛利、区域对比\n' +
        '- 《竞品调研报告-智能问答》— 竞品能力矩阵与差异化建议\n' +
        '- 《井组生产动态分析表》— 产量、含水率、注采比\n\n' +
        '### 待处理文档\n' +
        '| 文档 | 状态 | 建议动作 |\n| --- | --- | --- |\n| 数据治理白皮书.pdf | 解析中 | 等待解析完成 |\n| 品牌视觉规范.pdf | 待解析 | 手动触发解析 |\n| 供应商准入清单.xlsx | 解析失败 | 检查文件格式后重试 |\n\n' +
        '你可以继续问「数据安全制度对账号权限的要求」，或让我针对某份文档生成摘要。',
      tools: [
        { name: '解析问题意图', detail: '意图：知识库清单查询' },
        { name: '检索知识库', detail: '命中 6 个片段 · llmchat_kb' },
      ],
      refs: pickFiles(3),
    }
  }

  if (/任务|同步|失败|队列/.test(text)) {
    return {
      thinking:
        '用户在问任务执行情况。需要区分运行中、排队中和失败任务，并给出失败原因与重试建议，避免只罗列数字。',
      content:
        '根据任务中心的记录，最近 24 小时共执行 **19 个任务**，其中 15 个成功、2 个运行中、2 个失败。\n\n' +
        '**失败任务**\n\n' +
        '1. `文档解析 · 供应商准入清单` — 上游解析服务返回 `503`，文件为加密 Excel，已执行 74% 后中断。\n' +
        '2. `向量同步 · 井组生产动态分析表` — 片段数超出单批上限，建议将 `chunk_size` 调整为 3000 后重试。\n\n' +
        '**运行中**\n\n' +
        '- `向量同步 · 2026年第三季度经营分析报告`，进度 62%，预计 2 分钟内完成。\n' +
        '- `生成报告 · 年度经营分析`，进度 81%，正在写入 Word 文档。\n\n' +
        '> 建议：先在任务详情里查看日志时间线，再点击「重置」重新入队；连续失败三次的任务会被自动标记为人工介入。',
      tools: [
        { name: '查询任务列表', detail: '筛选条件：最近 24 小时' },
        { name: '读取任务日志', detail: '2 条失败日志' },
      ],
      refs: pickFiles(2),
    }
  }

  if (/用户|权限|账号|管理员/.test(text)) {
    return {
      thinking: '涉及账号与权限，需要区分角色、状态和最近登录情况，并提示停用账号的处理方式。',
      content:
        '平台当前共有 **12 个账号**，其中管理员 2 个、编辑者 5 个、访客 5 个；2 个账号处于停用状态。\n\n' +
        '**角色权限**\n\n' +
        '- **管理员**：用户与知识库的完整管理权限，可执行知识库重建。\n' +
        '- **编辑者**：可上传、解析、同步文档，可创建任务，不能修改用户。\n' +
        '- **访客**：仅可使用问答与历史会话，不能访问管理后台。\n\n' +
        '**近期变化**\n\n' +
        '- 本月新增 3 个账号，均为访客角色。\n' +
        '- `sunyu`、`wuhao` 已停用，历史会话保留 90 天。\n\n' +
        '如果需要在后端落地，对应接口是 `GET /user/list`、`POST /user`、`PUT /user`、`DELETE /user`。',
      tools: [{ name: '查询用户列表', detail: '12 条记录' }],
      refs: pickFiles(1),
    }
  }

  if (/安全|制度|权限要求|合规/.test(text)) {
    return {
      thinking: '这是制度条款类问题，需要引用原文条目，并按账号生命周期组织答案。',
      content:
        '《数据安全管理制度》对账号权限的要求集中在第 3 章：\n\n' +
        '1. **最小权限原则**：账号只授予岗位必需的最小权限，跨部门访问需单独审批。\n' +
        '2. **账号生命周期**：入职开通、调岗调整、离职当日停用；停用后保留审计日志 180 天。\n' +
        '3. **密码策略**：长度不少于 12 位，包含大小写字母、数字与符号，90 天更换一次。\n' +
        '4. **审计要求**：管理员操作全量留痕，敏感数据导出需二次确认并记录用途。\n\n' +
        '> 引用：《数据安全管理制度》第 3.2 节、第 4.1 节；《系统运维手册》第 6 章。',
      tools: [
        { name: '检索知识库', detail: '命中 4 个片段 · 制度类' },
        { name: '重排序', detail: 'bge-reranker · top 4' },
      ],
      refs: pickFiles(2),
    }
  }

  if (/报告|总结|分析|季度/.test(text)) {
    return {
      thinking:
        '需要先确定分析对象与时间范围，再抽取关键指标，最后给出结论和行动建议。当前对话没有指定具体对象，先按季度经营分析作答。',
      content:
        '### 第三季度经营分析结论\n\n' +
        '**整体表现**：营业收入 12.86 亿元，同比增长 8.4%；毛利率 31.2%，环比提升 0.8 个百分点；经营性现金流 1.94 亿元。\n\n' +
        '**结构拆解**\n\n' +
        '| 维度 | 本期 | 同比 | 说明 |\n| --- | --- | --- | --- |\n| 营业收入 | 12.86 亿 | +8.4% | 华东、西南贡献主要增量 |\n| 毛利率 | 31.2% | +0.8pt | 产品结构优化 |\n| 人工成本 | 2.31 亿 | -1.4% | 组织效率提升 |\n| 采购成本 | 4.05 亿 | +2.2% | 原材料涨价 |\n\n' +
        '**风险与建议**\n\n' +
        '1. 华北区域两个项目延期，影响 Q4 收入约 4,200 万元，建议成立专项交付小组。\n' +
        '2. 采购成本上行压力仍在，建议锁定 Q4 关键原材料价格。\n' +
        '3. 毛利率目标上调至 32%，重点压缩低毛利的集成类项目占比。\n\n' +
        '需要我按这个结论生成一份 Word 报告吗？可以在任务中心创建「报告生成」任务。',
      tools: [
        { name: '检索经营分析报告', detail: '定位第 3 章与附录 A' },
        { name: '计算同比指标', detail: '4 项核心指标' },
      ],
      refs: pickFiles(3),
    }
  }

  return {
    thinking:
      '问题比较开放。先确认问题指向，再从知识库检索相关片段；如果没有强相关内容，就用通用知识组织一个可执行的回答，并说明信息来源。',
    content:
      `关于「${text}」，可以从三个层面来看：\n\n` +
      '1. **背景与现状**：先明确业务目标与当前基线，避免在缺少数据的情况下直接给结论。\n' +
      '2. **关键动作**：把目标拆成可验证的小步骤，每一步都定义输入、输出和责任人。\n' +
      '3. **风险控制**：列出最可能失败的两种情形，并准备回退方案。\n\n' +
      '如果需要更具体的答案，可以补充：\n\n' +
      '- 相关的业务范围或文档名称\n' +
      '- 期望的时间范围\n' +
      '- 是否有既定的指标口径\n\n' +
      '> 当前回答基于演示数据生成，接入后端后会先检索知识库，再让模型基于引用片段作答。',
    tools: [
      { name: '解析问题意图', detail: '意图：开放问答' },
      { name: '检索知识库', detail: '未命中高相关片段' },
    ],
    refs: pickFiles(1),
  }
}

/**
 * 产出模拟的 SSE 事件流。
 * @param {{prompt: string, deepThinking?: boolean, useKb?: boolean, stream?: boolean, signal?: {cancelled: boolean}}} options
 */
export async function* streamChat({ prompt, deepThinking = false, useKb = true, stream = true, signal } = {}) {
  const answer = buildAnswer(prompt)
  const cancelled = () => Boolean(signal && signal.cancelled)
  const tools = useKb ? answer.tools : answer.tools.slice(0, 1)

  // 非流式：等待完整结果后一次性返回，仍保留少量延迟以模拟请求耗时。
  if (!stream) {
    if (deepThinking) {
      if (cancelled()) return
      yield { type: 'thinking-start' }
      yield { type: 'thinking', text: answer.thinking }
      await sleep(240)
      if (cancelled()) return
      yield { type: 'thinking-end' }
    }
    for (const tool of tools) {
      if (cancelled()) return
      yield { type: 'tool', name: tool.name, detail: tool.detail, status: 'running' }
      await sleep(160)
      if (cancelled()) return
      yield { type: 'tool', name: tool.name, detail: tool.detail, status: 'done' }
    }
    if (useKb && answer.refs.length) yield { type: 'reference', refs: answer.refs }
    await sleep(220)
    if (cancelled()) return
    yield { type: 'content', text: answer.content }
    yield { type: 'done' }
    return
  }

  if (deepThinking) {
    if (!cancelled()) yield { type: 'thinking-start' }
    const thinking = Array.from(answer.thinking)
    for (let index = 0; index < thinking.length; index += 2) {
      if (cancelled()) return
      yield { type: 'thinking', text: thinking.slice(index, index + 2).join('') }
      await sleep(randomInt(12, 26))
    }
    if (!cancelled()) yield { type: 'thinking-end' }
  }

  for (let index = 0; index < tools.length; index += 1) {
    if (cancelled()) return
    const tool = tools[index]
    yield { type: 'tool', name: tool.name, detail: tool.detail, status: 'running' }
    await sleep(randomInt(220, 420))
    if (cancelled()) return
    yield { type: 'tool', name: tool.name, detail: tool.detail, status: 'done' }
  }

  if (useKb && answer.refs.length) {
    yield { type: 'reference', refs: answer.refs }
  }

  const chars = Array.from(answer.content)
  let index = 0
  while (index < chars.length) {
    if (cancelled()) return
    const size = randomInt(1, 3)
    yield { type: 'content', text: chars.slice(index, index + size).join('') }
    index += size
    await sleep(randomInt(12, 28))
  }

  if (!cancelled()) yield { type: 'done' }
}
