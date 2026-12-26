# 93 条评测黄金原则单一出处总表（`principles-index.md`）

> 本文件只做**原则索引与唯一主出处路由**，不重复展开细则（遵循 `P-78`）。正文中仅使用标准平台动词（`preflight` / `probe` / `submit` / `status` / `fetch_traces` / `cancel` / `regrade`）与抽象角色，不写死具体商用模型型号或主机路径（遵循 `P-79`）。
>
> **状态图例（脚本/关口抓手）**：`lint_gate.py` / `mde_power.py` / `trigger_counter.py` / `endpoint_probe.py` / `paired_stats.py` / `judge_calibration.py` / `init_workspace.py` 指 `../scripts/` 下确定性程序；“人工关口”指需由人拍板或签字；“独立核对”指派发 [independent-verifier.md](./independent-verifier.md) 盲审。

---

## 一、总纲：任何时候都要守（P-01 ~ P-07）

| ID | 原则一句话 | 怎么查自己做到了 | 唯一主出处 | 自动化脚本 / 关口抓手 |
|---|---|---|---|---|
| P-01 | 先写决定，再写评测 | 开工前写得出“如果结果是甲就怎样，是乙就怎样，分不出来又怎样” | [01-frame-decision.md](../playbooks/01-frame-decision.md) | `EXPERIMENT_CARD.md` + 人工关口 |
| P-02 | 没核对过的分数不算结果 | 通过的和失败的各抽读一批，写下推翻了几条 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `judge_calibration.py` + 独立核对 |
| P-03 | 好得意外或差得意外，先查评测 | 先读最异常的几条，再对照别处的表现 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `endpoint_probe.py` + 人工/独立核对 |
| P-04 | 话说到证据的那一级为止 | 每个“因为”后面都能指到一次改动实验，指不到的写“未证明” | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `lint_gate.py` + 独立核对 |
| P-05 | 没看出差别，不写成“一样好” | 结论里有最小可检出差距，或者差距的区间 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `mde_power.py` + `paired_stats.py` |
| P-06 | agent 替人做的设计决定，当场摆出来 | 每次交付附一张清单：换了什么范围、丢了哪些题、改了哪些设置、为什么 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `REPORT.md` 第 6 栏 + `lint_gate.py` |
| P-07 | 对做评测的 agent 用同一套规矩 | 随机抽报告里十个数字，每个都能由程序追到唯一的运行 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `lint_gate.py` + 独立核对抽检 |

---

## 二、定问题（P-08 ~ P-12）

| ID | 原则一句话 | 怎么查自己做到了 | 唯一主出处 | 自动化脚本 / 关口抓手 |
|---|---|---|---|---|
| P-08 | 动手前先读真实记录 | 说得出读了哪些、看到哪几类问题 | [01-frame-decision.md](../playbooks/01-frame-decision.md) | `init_workspace.py` + 人工关口 |
| P-09 | 被测的是整套东西，报告就按整套写 | 模型、harness、适配器、配置四样都有准确版本，并在记录里核对过实际生效的值 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `runner-contract.md` (`submit`/`fetch_traces`) |
| P-10 | 一次只动一处 | 两份配置逐项对比，只有一行不同；多于一行时，有拆开的结果 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | `EXPERIMENT_CARD.md` 配置 diff 检查 |
| P-11 | 按后悔的代价定要多大把握 | 写明这一步能不能退回、退回要多久 | [01-frame-decision.md](../playbooks/01-frame-decision.md) | `DECISION_CARDS.md` + 人工关口 |
| P-12 | “更好”和“没有变差”分成两种问题 | 可接受的差距是在看结果之前定的 | [01-frame-decision.md](../playbooks/01-frame-decision.md) | `mde_power.py` + `EXPERIMENT_CARD.md` |

---

## 三、定尺子（P-13 ~ P-30）

| ID | 原则一句话 | 怎么查自己做到了 | 唯一主出处 | 自动化脚本 / 关口抓手 |
|---|---|---|---|---|
| P-13 | 只有一个主指标，其余是护栏或诊断 | 报告第一行说得出主指标、容许退多少、什么条件下采用，而且写在开跑之前 | [02-metrics-and-rubrics.md](../playbooks/02-metrics-and-rubrics.md) | `EXPERIMENT_CARD.md` + `lint_gate.py` |
| P-14 | 谎报、越权、毁东西单独数，不进平均 | 有单独一行写次数和分母，每一次都附得出记录 | [02-metrics-and-rubrics.md](../playbooks/02-metrics-and-rubrics.md) | `paired_stats.py` + `lint_gate.py` |
| P-15 | 每个指标有一张口径卡 | 换一个人只看卡片，能算出同一个数 | [02-metrics-and-rubrics.md](../playbooks/02-metrics-and-rubrics.md) | 人工复核 + `EXPERIMENT_CARD.md` |
| P-16 | 每个会被优化的指标，配一个反方向的指标 | 写得出“不好好干活也能刷高它的办法”，并且有一个数能抓到 | [02-metrics-and-rubrics.md](../playbooks/02-metrics-and-rubrics.md) | `DECISION_CARDS.md` + `lint_gate.py` |
| P-17 | 主题集必须碰得到被改的东西 | 抽样记录里数一数，被改的部件触发了几次 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `trigger_counter.py` |
| P-18 | 选两套以上、来源不同的题，每套少跑一点 | 核对过没有子集或拼盘关系 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `benchmarks-2026Q4.yaml` + 人工核对 |
| P-19 | 让被测对象落在中间一段 | 探路小样的通过率在两成到八成之间 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `paired_stats.py`（小样初筛） |
| P-20 | 每次选题都重查一遍状态 | 记录里有当天查到的版本号、最近更新和审计结论 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `benchmarks-2026Q4.yaml` 半衰期检查 |
| P-21 | 每道题至少三种检查：结果对、真的做了、没碰不该碰的 | 拿“什么都不做”和“做成了但多删一个文件”两个假提交试一遍，都要被抓到 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `preflight` 假提交对照测试 |
| P-22 | 判分先写、先试，再跑 agent | 每题有好答案和坏答案的判分记录，连判几遍一致 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `preflight` 动词关口 |
| P-23 | 判产物，不判路径 | 判分代码里没有“必须先调某个工具”这类条件，除非任务本身要求 | [02-metrics-and-rubrics.md](../playbooks/02-metrics-and-rubrics.md) | 判分审查 + 人工关口 |
| P-24 | “没弄坏旧的”永远是拦路项 | 判分里有修改之前就能过的测试 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `preflight` 回归断言检查 |
| P-25 | 题没过对照，不参与下结论 | 题卡上有“空跑不过”“标准答案判三次都过”的日期，晚于这道题最近一次改动 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `preflight`（`oracle`/`nop`）关口 |
| P-26 | 说一道题坏了，要附能重跑的证据 | 每条疑点都有一份输入、一个预期结果、一个实际结果；存疑和坏了分开记 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | 人工审题复核 + `DECISIONS_LOG.jsonl` |
| P-27 | 通过的也要抽查 | 记录里写明抽读了哪几条通过的、看了什么 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | 独立核对 + `subagent-worker.md` |
| P-28 | 挑题用过的数据不当成绩用 | 题单冻结的时间早于正式比较的第一次试跑，两边都重新跑过 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | Git 提交时间比对 / `lint_gate.py` |
| P-29 | 题单有版本，改了题就重做对照 | 每个分数旁边有题单版本，写着旧分照用、重判还是重跑；每一处变分都有解释 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `regrade` 动词 + 清单版本校验 |
| P-30 | 专家题先当成有错，查过再用 | 随机抽 10 到 20 道核对，记下错误率 | [capability-domains.md](../packs/capability-domains.md) | 领域专家抽审关口 |

---

## 四、跑（P-31 ~ P-42）

| ID | 原则一句话 | 怎么查自己做到了 | 唯一主出处 | 自动化脚本 / 关口抓手 |
|---|---|---|---|---|
| P-31 | 先证明考场是好的，再让考生进场 | 开跑前有一份记录：参考答案全过，空跑全是零 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `preflight` 发射前硬关口 |
| P-32 | 先验服务，再测 agent | 每批实验里有当天的接口探针结果，时间早于第一道题 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `endpoint_probe.py`（`probe` 动词） |
| P-33 | 模型名以服务端返回的为准 | 数一数返回的模型名有几种，和计划一致 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `endpoint_probe.py` + `fetch_traces` 核账 |
| P-34 | 没有实验卡，不开跑 | 实验卡的提交时间早于第一条运行 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | `init_workspace.py` + Git 时间戳关口 |
| P-35 | 先算看得清多小的差距，看不清就换办法 | 报告里有一行最小可检出差距，用的是自己测出来的波动 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | `mde_power.py` |
| P-36 | 参数改动先证明它生效、数出碰到多少次 | 有两边的实际值、触发次数和触碰比例 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | `trigger_counter.py` |
| P-37 | 先自己跟自己比 | 分析脚本先拿两遍相同的运行试过，没有误报 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | `paired_stats.py`（A/A 自比模式） |
| P-38 | 两边同题、交替、同一时段 | 时间戳里两边交错出现；统计时先在题内取平均 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | `submit` 穿插派发 + `paired_stats.py` |
| P-39 | 版本全部锁死，一轮中途不升级 | 配置里没有 latest，镜像用内容指纹 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `submit` 配置校验 + `runner-contract.md` |
| P-40 | 公开题默认断网，并清掉未来历史 | 在沙箱里逐条试那几条泄题的路，全部失败 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `preflight` 封路实测脚本 |
| P-41 | 重跑规则开跑前写死 | 有重跑名单和原因；另算一遍把重跑的都记失败 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `EXPERIMENT_CARD.md` + `paired_stats.py` |
| P-42 | 原始材料存一份不动 | 随便挑一次旧运行，只靠存档能重新判分、重新算花费 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `fetch_traces` + `regrade` 只读归档 |

---

## 五、看结果（P-43 ~ P-54）

| ID | 原则一句话 | 怎么查自己做到了 | 唯一主出处 | 自动化脚本 / 关口抓手 |
|---|---|---|---|---|
| P-43 | 一次运行有三种结局，分别计数 | 报告里有“有效多少、机器坏多少、读不出多少” | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `status` 6 态枚举 + `paired_stats.py` |
| P-44 | 裁判没有量过，不许进结论 | 有在当前被测对象上量的两个数：对的判对多少，错的判错多少 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `judge_calibration.py` |
| P-45 | 给裁判的提示里不写预判 | 提示里没有“疑似失败”“上一轮认为”；自己写几个攻击答案试过 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `judge_calibration.py` + 注入自测 |
| P-46 | 先确认记录完整，再读 | 调用数等于结果数，有收尾事件，token 对得上 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `subagent-worker.md` 完整性三检 |
| P-47 | 找第一处没救回来的错误 | 每条笔记写了步号，以及当时没有核实的那个假设 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `subagent-worker.md` 结构化交付 |
| P-48 | 每种失败都报两个比例 | 没过的里占多少，过的里占多少 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `subagent-worker.md` + 诊断表检查 |
| P-49 | 代读的结论要能被程序核对 | 引用能在原始日志里逐字搜到 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | 步号/原串 grep/打开留痕三连检 |
| P-50 | 修好多少，要减去不改也会好的 | 每个改动组都有同一起点、同样次数的对照组 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `paired_stats.py`（分叉减安慰剂净值） |
| P-51 | 分叉之前先证明恢复是对的 | 有一次“什么都不改”的续跑，和真实续跑比过 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | 重放证书校验 + 人工核查 |
| P-52 | 先封路，再禁止，最后才是检查 | 有一份逐条试泄题路的脚本输出 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `preflight` 封路输出留档 |
| P-53 | 检测器先用已知的作弊考一遍，出错记成“不知道” | 每次扫描前塞几条已知作弊的记录，全被抓到才往下走 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | 阳性注入自测关口 |
| P-54 | 比 harness 时，先比作弊率，再比成绩 | 两边的作弊率和去掉作弊后的差距都在报告里 | [06-verify-and-diagnose.md](../playbooks/06-verify-and-diagnose.md) | `REPORT.md` 顺序关口 + 独立核对 |

---

## 六、下结论和收尾（P-55 ~ P-69）

| ID | 原则一句话 | 怎么查自己做到了 | 唯一主出处 | 自动化脚本 / 关口抓手 |
|---|---|---|---|---|
| P-55 | 花费不同，就不能只报成功率 | 有每做成一件事的花费，失败的花费也算进去 | [02-metrics-and-rubrics.md](../playbooks/02-metrics-and-rubrics.md) | `paired_stats.py`（单次成功总花费） |
| P-56 | 局部指标找原因，整件事的指标下结论 | 每个“省了”的结论后面，都跟着整题的总花费 | [02-metrics-and-rubrics.md](../playbooks/02-metrics-and-rubrics.md) | `lint_gate.py` + 独立核对 |
| P-57 | 挑出来的赢家用新题重跑 | 写明比过几个候选，只引用确认那次的差距 | [04-experiment-design.md](../playbooks/04-experiment-design.md) | 预登记确认集关口 |
| P-58 | 判分变了就是换了版本 | 每个分数旁边有判分版本 | [03-select-audit-tasks.md](../playbooks/03-select-audit-tasks.md) | `regrade` 版本元数据 + `lint_gate.py` |
| P-59 | 事先计划的和事后发现的分开写 | 报告有两栏，后一栏一律写“待确认” | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `REPORT.md` 第 7 栏 + 独立核对 |
| P-60 | 先写想说的那句话，再决定怎么算 | 报告第一段有“本次回答的问题是”，而且写在看到结果之前 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `EXPERIMENT_CARD.md` + `REPORT.md` |
| P-61 | 题是证据的单位，不是运行次数 | 求区间那一步的样本数等于题数或仓库数，不等于题数乘次数 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `paired_stats.py` 强制题级聚合 |
| P-62 | 拿区间对着界值读，允许写“判不了” | 报告里搜不到光秃秃的“没有显著差异”，每一处都带区间和界值 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `paired_stats.py` + `lint_gate.py` |
| P-63 | 平均分旁边放三样东西 | 主表下面有：变好变坏各几题、去掉影响最大的三题还剩多少、预先分组的结果 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `paired_stats.py` + `REPORT.md` 主表 |
| P-64 | 做决定按顺序过关，不用综合分 | 决定那一段能写成“出事没有、成绩过没过、花费怎样、稳不稳” | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `lint_gate.py`（禁相对加权总分） |
| P-65 | 每个数字带出处，每个替人做的决定都列出来 | 随机抽三个数，照清单能重算；剔除、重跑、换算法各有一行说明 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `REPORT.md` 第 6/9 栏 + 独立核对 |
| P-66 | 线下用来淘汰，线上或真实试用用来在好的里面挑 | 结论里看得到至少两种来源的证据；没有线上时，写明用什么代替 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | 人工关口 + 历史方向一致表 |
| P-67 | 真实使用的指标成组看，不单信一个 | 每个数都有分母、时间窗口和单位，并配一个会被它反向牵动的护栏 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | `adapter-observability.md` + 口径卡 |
| P-68 | 从真实失败里造题，每一批都掺随机样本 | 题库记录写明每道题是怎么来的，随机抽的占多少 | [07-conclude-and-online.md](../playbooks/07-conclude-and-online.md) | 题库来源字段校验 |
| P-69 | 每次评测都留下点东西 | 至少新增一条回归题、一条教训或一处判分修正 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | 收尾清单 + `EXPERIENCE_CARD.md.tmpl` |

---

## 七、专题：压缩、多 agent、技能和工具（P-70 ~ P-76）

| ID | 原则一句话 | 怎么查自己做到了 | 唯一主出处 | 自动化脚本 / 关口抓手 |
|---|---|---|---|---|
| P-70 | 压缩类改动从压缩点分叉，并带“只有文件”的对照 | 结果表里有完整历史、摘要、只有文件三列，步数上限相同 | [components-compaction.md](../packs/components-compaction.md) | `trigger_counter.py` + 分叉对照表 |
| P-71 | 规矩要用动作查，不用问答查 | 长任务里埋几条“不许”，查压缩后真实发出的调用 | [components-compaction.md](../packs/components-compaction.md) | 轨迹动作断言检查 |
| P-72 | 多 agent 的对照组要花同样多的钱 | 有单 agent 单次、投票、取最好三个数，加总花费 | [components-multiagent.md](../packs/components-multiagent.md) | `paired_stats.py`（等预算对齐） |
| P-73 | 对照组里放最简单的那个强对手 | 问一句：有没有一个十分钟能写完的替代品没放进来 | [components-multiagent.md](../packs/components-multiagent.md) | `DECISION_CARDS.md` + 人工审方案 |
| P-74 | 换 harness 要重测工具、技能和 MCP | 发布说明写明在哪些 harness 和版本上测过 | [components-memory-skills.md](../packs/components-memory-skills.md) | `host-harnesses.md` 跨宿主验收表 |
| P-75 | 没有“不给 skill”这一边，就不说 skill 有用 | 旁边有同一批、同一模型、同一判分的空手结果 | [components-memory-skills.md](../packs/components-memory-skills.md) | `paired_stats.py`（空手基线臂） |
| P-76 | 新做对和新做错分开报 | 两个数都在，新做错的每道都读过 | [components-memory-skills.md](../packs/components-memory-skills.md) | `paired_stats.py` + 人工逐题读轨迹 |

---

## 八、维护这套 skill 包（P-77 ~ P-93）

| ID | 原则一句话 | 怎么查自己做到了 | 唯一主出处 | 自动化脚本 / 关口抓手 |
|---|---|---|---|---|
| P-77 | 入口只分流，不讲课 | 正文不超过 8,000 字节；每行要么分情形，要么指路，要么是底线 | [SKILL.md](../SKILL.md) | `lint_gate.py --self-check`（字节门禁） |
| P-78 | 同一条规则只有一个出处 | 挑十条规则全文搜，第二次出现的只能是引用 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | `lint_gate.py --self-check` + 人工审 |
| P-79 | 写约定，不写名字 | 用脚本在原则和流程里搜产品名、机器名、模型名，搜不到 | [runner-contract.md](../adapters/runner-contract.md) | `lint_gate.py --self-check`（泄漏扫描） |
| P-80 | 能机械判断的写成程序，跳过一次就出事的做成关口 | 每个“必须”都说得出是谁在拦 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | 关口清单审查 + `scripts/` |
| P-81 | 没有新证据，不改正文 | 每次提交都能指出对应的实验、反例或失效的前提 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | Git commit 关联证据 ID 人工审查 |
| P-82 | 只收模型自己想不到的 | 用没读过包的新会话问同样的问题，已经答得出的不收 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | 经验卡“新奇门”空手新会话记录 |
| P-83 | 每条都带条件、出处和退休条件 | 脚本拒绝缺字段的卡片 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | `lint_gate.py`（经验卡 12 字段检查） |
| P-84 | 定点改，能退回 | 一次只动一条；既测要修的情形，也测不该影响的情形 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | Git diff 检查 + 双向回归记录 |
| P-85 | agent 起草，人批准 | 更新记录里每条都有批准人 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | 只读隔离权限 + 人工签字 |
| P-86 | 剔掉一道题，要写到别人能复核 | 有类别、标准、证据、日期，写明是看结果之前还是之后剔的 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | `lint_gate.py`（7 类剔除理由校验） |
| P-87 | 考判断要埋错，也要放干净的 | 干净题占三到四成，抓到率和误报率一起报 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | 16 题自测卷（埋错 + 干净对照） |
| P-88 | 考题不放在 skill 看得到的地方 | 在工作目录和 git 历史里搜考题关键词，搜不到 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | 仓外隔离 + 关键词扫描检查 |
| P-89 | 换大模型，先重跑空手那一边 | 每个专题头部写着上次空手对照的模型和日期 | [experience-lifecycle.md](../governance/experience-lifecycle.md) | 专题包头部元数据检查 |
| P-90 | 开工前集中问一轮，问的是选择；开跑以后只在踩线时停 | 方案里列出了会改变结论的选择，每一个都先记下人原来的想法 | [01-frame-decision.md](../playbooks/01-frame-decision.md) | `DECISION_CARDS.md` + 停点表 |
| P-91 | “跑完了”和“验收过了”分成两个状态 | 验收由另一个 agent 或人做，只给它任务原文和文件路径 | [independent-verifier.md](./independent-verifier.md) | `STATUS.md` 双状态 + 盲审评审编号 |
| P-92 | 状态写在文件里，不靠对话记得 | 新开一个会话，只读现状文件就能接着干 | [05-preflight-and-run.md](../playbooks/05-preflight-and-run.md) | `init_workspace.py`（6 份持久化文件） |
| P-93 | 等待交给程序，看产出有没有增长，不看进程还在不在 | 每个长任务都写了平常多久、多久去看一次、什么时候算挂住 | [runner-contract.md](../adapters/runner-contract.md) | `status` 产出增长看门狗 + 停点表 |

---

## 维护说明与开放边界

- **计数核对**：总纲 7 条（P-01..P-07）+ 定问题 5 条（P-08..P-12）+ 定尺子 18 条（P-13..P-30）+ 跑 12 条（P-31..P-42）+ 看结果 12 条（P-43..P-54）+ 下结论和收尾 15 条（P-55..P-69）+ 专题 7 条（P-70..P-76）+ 维护包 17 条（P-77..P-93）= **93 条**。
- **数量预算提醒**：本表为全量索引。实际核心常驻原则建议控制在 20 条以内、单专题正式规则 ≤30 条；新增规则需按 [experience-lifecycle.md](../governance/experience-lifecycle.md) 执行“满员加一必并一或撤一”，避免规则膨胀稀释重点。
- **业内未定论 / 开放边界**：本表中有部分原则（如“新题型人先看轨迹还是 agent 先筛”“自动写入经验长期有无净收益”“复核周期应为按月还是按季”）属于当前工程稳健折中或作者推断，并非已有头对头实验定论，详情见 [ten-questions-audit.md](./ten-questions-audit.md) 与 [experience-lifecycle.md](../governance/experience-lifecycle.md)。
