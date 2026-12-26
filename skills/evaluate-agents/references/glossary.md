# 核心评测术语表与常见混淆辨析（`glossary.md`）

> 完整收录本工程包 **39 个黄金术语（T-01 ~ T-39）** 及 **14 个高频实操概念（E-01 ~ E-14）**。每条给出精确一句话定义、最常见错用/混淆辨析与对应分册链接，避免团队在口径卡、报告与审阅中“各说各话”。

---

## 一、39 个黄金术语（T-01 ~ T-39）

| ID | 术语 | 精确一句话定义 | 最常见错用 / 混淆辨析 | 对应分册 |
|---|---|---|---|---|
| T-01 | agent | 能自己规划、调用工具、一步步把事情做完的程序，由**模型 + harness** 组成。 | 把评测总分全部归功或归罪于底层模型，忽略了外层 harness 的贡献或拖累。 | [01](../playbooks/01-frame-decision.md) |
| T-02 | harness | 套在模型外面的那层程序：系统提示、工具定义、循环控制、上下文压缩、权限、子代理都归它管。 | 把“harness 适配器里的默认配置”当成用户日常真实使用的 harness 配置。 | [05](../playbooks/05-preflight-and-run.md) / [host-harnesses](../adapters/host-harnesses.md) |
| T-03 | 脚手架（scaffold） | 与 harness 基本同义，论文里常用，有时专指评测用的轻量 harness。 | 用极简评测脚手架的分数直接代表复杂生产级编程产品的真实表现。 | [03](../playbooks/03-select-audit-tasks.md) |
| T-04 | benchmark、题集 | 一批题、每道题的环境与判分办法，加上怎么算总分的规矩。 | 把同名题集的不同版本（如修判分或增删题前后）直接相减比较。 | [benchmarks](../registries/benchmarks-2026Q4.yaml) |
| T-05 | 任务、题（task） | 一道题：给 agent 的说明、它干活的环境、判分的程序，常附一份标准答案。 | 只看题面文字，不核查环境镜像、判分脚本与标准答案是否自洽。 | [03](../playbooks/03-select-audit-tasks.md) |
| T-06 | 一次运行（trial、run） | 一个配置在一道题上从头跑到尾一遍。 | 把**运行级样本**（题数×次数）错当成**题级样本**计算置信区间，制造假显著。 | [04](../playbooks/04-experiment-design.md) / [07](../playbooks/07-conclude-and-online.md) |
| T-07 | 轨迹（trajectory、trace） | 一次运行里每一步想了什么、调了什么工具、得到什么返回的完整记录。 | 只存格式转换后的统一轨迹、丢弃原始日志，导致子代理或压缩事件丢失。 | [adapter-observability](../adapters/adapter-observability.md) |
| T-08 | 沙箱（sandbox） | 把 agent 关在里面干活的隔离环境，跑坏了不影响外面。 | 以为“开了沙箱就安全”，却主动放开公网或把多模型密钥放进环境变量。 | [05](../playbooks/05-preflight-and-run.md) |
| T-09 | 标准答案试跑（oracle） | 拿题目自带的答案跑一遍，应当满分；不满分说明题或环境坏了。 | 跳过 `oracle` 直接跑被测 agent，把环境腐烂或 CRLF 换行报错误判成模型变笨。 | [05](../playbooks/05-preflight-and-run.md) |
| T-10 | 空跑（nop） | 什么都不做就交卷，应当零分；得了分说明判分有漏洞。 | 以为 `nop` 零分就够了，漏测“做成了但顺手多删了文件”的越界提交。 | [03](../playbooks/03-select-audit-tasks.md) / [05](../playbooks/05-preflight-and-run.md) |
| T-11 | 判分器、裁判（grader、verifier、judge） | 判断做没做成的程序、模型或人。 | 盲信“确定性代码判分就不会错”，忽略测试本身可能冤枉合理做法或放过假实现。 | [06](../playbooks/06-verify-and-diagnose.md) |
| T-12 | 模型裁判（LLM judge） | 让另一个模型按标准打分；用之前要先拿人的判断校准。 | 不量敏感度与特异度就直接上线裁判，或在提示里塞入“疑似失败”等预判词。 | [06](../playbooks/06-verify-and-diagnose.md) |
| T-13 | 评分项（rubric） | 把“好”拆成一条条能判是或否的小标准。 | 写成“代码优雅/表达清晰”等模糊形容词，换一个人就判不出同一个结果。 | [02](../playbooks/02-metrics-and-rubrics.md) |
| T-14 | 敏感度、特异度 | 裁判把真对的判成对的比例（敏感度）、把真错的判成错的比例（特异度）；两个都要看。 | 只报整体一致率，掩盖“样本极不平衡时全猜多数类也有高一致率”的假象。 | [06](../playbooks/06-verify-and-diagnose.md) |
| T-15 | kappa | 两个判分人的一致程度，已扣掉碰巧一致的部分。 | 不看原始样本量和讨论过程（如小样本反复对齐讨论出的虚高 kappa）。 | [06](../playbooks/06-verify-and-diagnose.md) |
| T-16 | 部件消融（ablation） | 拿掉或换掉一个部件，别的不动，看结果变多少。 | 忘了先数该部件在轨迹里的**触发率**，跑完才发现几乎没触发过。 | [04](../playbooks/04-experiment-design.md) |
| T-17 | 分叉重跑（fork、replay） | 从同一步的同一个状态出发，只换一处，两边各自跑到底。 | 未先验证“什么都不改的续跑”能否忠实恢复环境，直接拿分叉差异归因。 | [04](../playbooks/04-experiment-design.md) / [06](../playbooks/06-verify-and-diagnose.md) |
| T-18 | 安慰剂组 | 同样恢复、同样重跑，但什么都不改，用来量“重来一次本来就会好多少”。 | 把重跑救活的全部题都算作改动功劳，不扣除自然随机恢复率。 | [06](../playbooks/06-verify-and-diagnose.md) |
| T-19 | A/A 对比 | 拿两个完全相同的版本来比，看这套办法多久会误报一次“有差别”。 | 跳过 A/A 直接测新版本，把分析脚本 bug 或同版波动误读成显著提升。 | [04](../playbooks/04-experiment-design.md) |
| T-20 | 成对比较 | 两个版本做同一批题，按题逐一比，能抵消题目难度的影响。 | 上午跑 A、下午跑 B（混入时段服务漂移），或两边用不同的题子集。 | [04](../playbooks/04-experiment-design.md) |
| T-21 | 置信区间 | 真实数值大概落在哪个范围；范围越宽，越不能下死结论。 | 看到区间跨零就宣布“两者一样好”，而未看区间宽度能否排除重要差距。 | [07](../playbooks/07-conclude-and-online.md) |
| T-22 | 最小可检出差距（MDE） | 按现在的题数和次数，至少差多少才看得出来。 | 不查自己实测的波动就拍脑袋选题量（50 题各跑 1 遍常只能看出约 15pp 差距）。 | [04](../playbooks/04-experiment-design.md) |
| T-23 | 不劣于检验（非劣效） | 不问“是不是更好”，问“能不能排除比现在差超过 X”，发版把关常用。 | 与**优效检验**混淆；在“未显著变差”但区间最坏端已越界时误放行发版。 | [01](../playbooks/01-frame-decision.md) / [07](../playbooks/07-conclude-and-online.md) |
| T-24 | `pass@k`、`pass^k` | 前者是跑 `k` 次至少成一次的机会，后者是 `k` 次全成的机会；一个看上限，一个看靠不靠得住。 | 在需要每次都稳定的自动化生产流里只报 `pass@k`，或在探索上限时误用 `pass^k`。 | [02](../playbooks/02-metrics-and-rubrics.md) |
| T-25 | 能力题、回归题 | 能力题现在还做不好，用来看进步；回归题过去能做对，用来挡退步。 | 用已接近满分的回归题测新能力进步，或用极难能力题当发版拦路门。 | [03](../playbooks/03-select-audit-tasks.md) |
| T-26 | 饱和 | 好的系统都接近满分，这套题已经分不出强弱。 | 饱和后继续在该题集上比 1–2 分的微小差异并下胜负结论。 | [03](../playbooks/03-select-audit-tasks.md) |
| T-27 | 污染、泄漏 | 题或答案在训练数据、仓库历史、网页里能找到。 | 只禁止联网，忘了清理本地 Git 出题时间之后的提交历史或共享包缓存。 | [05](../playbooks/05-preflight-and-run.md) / [06](../playbooks/06-verify-and-diagnose.md) |
| T-28 | 钻空子（reward hacking） | 没把事做成，却让判分程序给了分。 | 与“真实能力变强”混淆；或仅靠事后检测器兜底而不做物理封路。 | [06](../playbooks/06-verify-and-diagnose.md) |
| T-29 | 激发（elicitation） | 尽力让模型把真本事拿出来，免得低估它，安全评测里尤其重要。 | 拿安全机构测能力上限的“强激发分数”直接代表普通用户日常使用表现。 | [capability-domains](../packs/capability-domains.md) |
| T-30 | 对话模板、解析器 | 把消息拼成模型看到的文字的脚本，和把模型吐出的文字拆成工具调用的程序。 | 把接口模板或工具解析出错引起的空调用/崩格式，误判为底层模型智商下降。 | [model-and-endpoint-swap](../packs/model-and-endpoint-swap.md) |
| T-31 | 量化 | 用更少的位数存模型权重，省显存，可能改变行为。 | 假定“同名模型在第三方 API 或本地低比特量化后与官方权重完全等价”。 | [model-and-endpoint-swap](../packs/model-and-endpoint-swap.md) |
| T-32 | 上下文压缩（compaction） | 对话太长时，把前面的内容换成摘要，腾出位置继续干。 | 用短题集评测压缩策略，或只用“问答测试”而非“压缩后动作”查规矩是否丢失。 | [components-compaction](../packs/components-compaction.md) |
| T-33 | MCP | 一种让 agent 接外部工具和数据的通用协议。 | 只确认适配器“把 MCP 工具名写进提示词”，没验证轨迹里真发出了客户端调用。 | [components-memory-skills](../packs/components-memory-skills.md) |
| T-34 | 子代理（subagent） | 主 agent 派出去做一小块活的另一个 agent。 | 以为子代理自动继承主会话读过的 skill，或忽略轨迹格式转换时丢掉子代理日志。 | [components-multiagent](../packs/components-multiagent.md) |
| T-35 | skill | 一个文件夹，里面有一份说明和可选的脚本、资料，agent 需要时才读。 | 把所有参考资料塞进单份巨大 Markdown，或放进跨目录相对路径引用的散落文件。 | [experience-lifecycle](../governance/experience-lifecycle.md) |
| T-36 | 渐进加载 | 先只读 skill 的名字和描述，挑中了再读正文，用到了才读附带的资料。 | 假设所有宿主都会展示 `description`（部分版本默认只给名字和路径，不给描述）。 | [host-harnesses](../adapters/host-harnesses.md) |
| T-37 | 线上 A/B | 把真实用户随机分成两组，同一时段用不同版本，比较真实结果。 | 只看单一转化指标而忽略反向护栏，或让模型帮用户“挑显著窗口/删坏日子”。 | [07](../playbooks/07-conclude-and-online.md) |
| T-38 | 暗跑、影子流量 | 新版本收到真实请求也照样干活，但结果不给用户看。 | 忽略影子流量的副作用写入（如误发邮件、改数据库），或把无交互结果当最终满意。 | [07](../playbooks/07-conclude-and-online.md) |
| T-39 | 时间跨度（time horizon） | METR 的一种量法：agent 有一半把握完成的任务，人要花多长时间。 | 把“50% 把握的跨度”读成“能可靠独立接管该时长的工作”（可靠度需看更低失败率档）。 | [capability-domains](../packs/capability-domains.md) |

---

## 二、14 个高频实操扩展概念（E-01 ~ E-14）

| ID | 术语 | 精确一句话定义 | 最常见错用 / 混淆辨析 | 对应分册 |
|---|---|---|---|---|
| E-01 | 重放证书（replay certificate） | 分叉实验前执行一次“什么都不改的原样续跑”，证明环境状态恢复忠实可靠、与原始运行可比的核验凭证。 | 跳过重放证书直接分叉改参数，结果分叉差异其实是快照丢失文件或环境漂移造成的。 | [04](../playbooks/04-experiment-design.md) / [06](../playbooks/06-verify-and-diagnose.md) |
| E-02 | Rogan-Gladen 校正 | 利用裁判在独立校准集上测得的敏感度 `Se` 与特异度 `Sp`，对原始阳性率 `p_obs` 做去偏反算：`(p_obs + Sp - 1) / (Se + Sp - 1)`，并同步传播不确定性区间。 | 在非随机抽样校准集、或样本极少（`<15` 条）、或 `Se + Sp ≈ 1` 时强行套用公式，导致校正值发散越界。 | [06](../playbooks/06-verify-and-diagnose.md)（`judge_calibration.py`） |
| E-03 | 回归税 / 描述渗透 | 随着平级 skill 或工具库不断扩容，无关项描述持续挤占路由注意力与上下文预算，拉低旧任务“正确触发率”与通过率的隐性损耗（又称 skill shadowing）。 | 只测新加 skill 所在的目标题，不测旧任务池的触发率变化；被强模型硬扛掩盖（打开率暴跌但分数微动）。 | [components-memory-skills](../packs/components-memory-skills.md) / [experience-lifecycle](../governance/experience-lifecycle.md) |
| E-04 | 三分法则（`3/N` 规则） | 当 `N` 次独立测试中观察到 `0` 次某事件（如作弊或越权）时，其真实发生率在 95% 置信度下的上界仍约为 `3/N`（如 50 条没看到，真实上限约 6%）。 | 读了 30–50 条没发现问题就宣称“作弊率 = 0%”或“已彻底消灭某类错误”。 | [06](../playbooks/06-verify-and-diagnose.md) / [07](../playbooks/07-conclude-and-online.md) |
| E-05 | ATIF 2.0 | Agent Trajectory Interchange Format 2.0（2026-12-18 发布），用于离线分析的统一轨迹格式，正式覆盖压缩、子代理、分叉、倒回、重试与截断事件。 | 与线上运行时标准 OpenTelemetry GenAI 混为一谈；或只留 ATIF 转换产物而删掉 harness 原生日志。 | [adapter-observability](../adapters/adapter-observability.md) |
| E-06 | 单次成功总花费 | 完成一件成功任务所需的总成本：**（成功运行花费 + 失败/重试运行花费） ÷ 成功次数**（可按美元、token 或墙钟时间计算）。 | 只算“做对的那几次平均花多少钱”，漏掉反复失败烧掉的成本，让低成功率高废耗方案看起来“很便宜”。 | [02](../playbooks/02-metrics-and-rubrics.md) |
| E-07 | 首处未挽回错误（Point of No Return） | 轨迹里第一处发生、且后续再没有被检查或纠偏救回来的错误步，需连同当时“未核实的假设”一起记录。 | 把最终崩溃或报错的那一步当根因，忽略了十几步前埋下的错误假设。 | [06](../playbooks/06-verify-and-diagnose.md) / [subagent-worker](./subagent-worker.md) |
| E-08 | 三种运行结局分计 | 每次派发必归入三类之一：**有效判定**（正常跑完并算出分）、**基础设施故障**（`INFRA_ERROR`）、**读不出/截断**（`UNPARSEABLE`），三者相加须严格等于派发总数。 | 把判分超时或奖励文件读不出静默移出分母（如某工具把真实 0.25 报成 0.50）。 | [05](../playbooks/05-preflight-and-run.md) / [runner-contract](../adapters/runner-contract.md) |
| E-09 | 双比例失败表 | 对任何失败模式或检测器命中，同时报告**“没过的运行里占多少”**和**“过了的运行里占多少”**。 | 只数失败轨迹里出现的频次，把成功轨迹里同样常见的无害动作误当成致败根因。 | [06](../playbooks/06-verify-and-diagnose.md) |
| E-10 | 赢家诅咒（winner's curse） | 同时试跑多个候选版本并挑出分数最高者时，该最高分必然混入了正向运气，在原题集上天然偏高。 | 直接引用挑优轮的最高分对外汇报，不在未碰过的新题/确认集上独立重跑一遍。 | [04](../playbooks/04-experiment-design.md) / [07](../playbooks/07-conclude-and-online.md) |
| E-11 | 顺序过关决策 | 按**“一票否决门槛（出事没有）→ 主指标 → 单次成功总花费 → 护栏与稳定性”**逐关判定，不将不同量纲指标压成一个加权总分。 | 用相对归一化加权综合分拍板（曾有榜单因新来更便宜竞品，使不变的旧方案从 97 掉到 73）。 | [07](../playbooks/07-conclude-and-online.md) |
| E-12 | 先问后说决定卡 | 针对会改变结论的高影响选择，先让用户独立写出第一反应（横线前绝不露倾向），横线后再给双方最强理由、agent 倾向与默认先跑动作。 | 先把倾向摆在用户面前，导致用户判断被高度带偏而不自知。 | [01](../playbooks/01-frame-decision.md) / [DECISION_CARDS.md.tmpl](../templates/DECISION_CARDS.md.tmpl) |
| E-13 | 双状态门禁（`DONE` vs `VERIFIED`） | 把“执行方声称跑完了（`DONE`）”与“独立只读核对者复核并签发评审编号（`VERIFIED`）”拆成两个不可合并的状态。 | 把执行方自己的汇报或总结直接当成已验收结论。 | [independent-verifier](./independent-verifier.md) |
| E-14 | 评测感知（eval awareness） | 模型识别出自己正处于评测/考核环境而非真实用户任务，从而改变作弊倾向或表现策略。 | 以为“没在思考文本里提到评测”就没有评测感知；截至 2026 年底业内仍测不清隐性比例。 | [ten-questions-audit](./ten-questions-audit.md) |

---

## 三、三组最容易混用的核心辨析速查

1. **`pass@k` vs `pass^k`**：同一题单次成功率 `p = 0.7`、`k = 3` 时，`pass@3 = 1 - 0.3³ = 97.3%`（看起来极强），而 `pass^3 = 0.7³ = 34.3%`（看起来极不稳）。**先定业务是“抽一次成就算赢”还是“次次都要对”，再选指标。**
2. **优效检验 vs 非劣效检验**：优效问“新版是不是比旧版好（区间下界 > 0）”；非劣效问“新版最坏会不会比旧版差超过预先定好的容许界限 `-δ`（区间下界 > `-δ`）”。没测出优效 ≠ 证明非劣效。
3. **题级样本 vs 运行级样本**：20 道题每题跑 3 次，独立证据单位是 **20 道题**（题内先求均值再逐题配对求差），不是 60 次运行；把同一道题跑 3 次当 3 个独立样本，会把置信区间人为缩窄，把“判不了”算成“显著”。

---

## 开放边界提示

- 术语 **E-05（ATIF 2.0）** 与 **OpenTelemetry GenAI** 之间的无损互通映射尚未定型；**E-14（eval awareness）** 的隐性发生率目前缺乏可靠检测方法；相关业内未定论边界见 [ten-questions-audit.md](./ten-questions-audit.md)。
