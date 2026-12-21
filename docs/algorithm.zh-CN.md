# 最优化算法说明

**求解器如何决定建多少个隔间、共用隔间、潮汐隔间和尿兜，以及为什么这个结果可信。**

本文是模型、算法流程、复杂度与验证的参考文档，对应 `src/toilet_research/` 中的代码；文中的全部数字都由 `scripts/benchmark.py`（`uv run python scripts/benchmark.py`）在本仓库提交的版本上实测得到，可用同一命令复现。英文版见 [algorithm.md](algorithm.md)。

---

## 1. 问题定义

### 1.1 决策变量

一个厕所布局由五个非负整数描述：

$$
L = (n_U,\; n_M,\; n_W,\; n_S,\; n_T)
$$

依次为 **尿兜**、**男隔间**、**女隔间**、**共用（全性别）隔间** 和 **潮汐（可切换）隔间** 的数量。简写为 `U<n_U> M<n_M> W<n_W> S<n_S> T<n_T>`。

**时段** $p \in \{1,\dots,P\}$ 是一段到达率 $\lambda_p$（人/秒）、女性占比 $f_p$、时长 $D_p$（秒）都恒定的时间，期望到达人数 $N_p = \lambda_p D_p$。按到达量加权的时段权重为

$$
w_p = \frac{\lambda_p D_p}{\sum_q \lambda_q D_q}, \qquad \sum_p w_p = 1,
$$

时段 $p$ 的客流构成为男性 $\lambda_{m,p} = (1-f_p)\lambda_p$、女性 $\lambda_{f,p} = f_p \lambda_p$。

### 1.2 可行性

设 $k$ 为一个隔间折合的尿兜位数（`stall_per_urinal`），$c_S, c_T \ge 1$ 为共用 / 潮汐隔间的占地溢价（`shared_cost`、`tidal_cost`，因为两侧都要开门）。布局满足面积预算 $B$ 当且仅当

$$
\mathrm{cost}(L) \;=\; n_U + k\,\bigl(n_M + n_W + c_S n_S + c_T n_T\bigr) \;\le\; B .
$$

若某类顾客完全找不到可用的设施（例如女性可用隔间数 $c_F = n_W + n_S + x = 0$），或某类设施在整个时段内处于过载（排队永远清不完），该时段不可行，布局的目标值记为 $+\infty$，在结果中报告为 *overloaded*。

### 1.3 优化目标

决策准则是**全体人员一天的等待时间之和**——所有人排队等候的时长总和（秒）：

$$
J(L, \mathbf{x}) \;=\; \sum_{p=1}^{P} N_p \,\bar W_p(L, x_p),
$$

其中 $x_p \in \{0,\dots,n_T\}$ 是时段 $p$ 划给女性的潮汐隔间数，$\bar W_p$ 是时段 $p$ 每位顾客的平均等待（男女合并）。**不做任何公平性加权**；男女各自的平均等待和等待超过阈值的人数占比仅作为诊断信息展示。

因为 $N_p$ 是常数，最小化 $J$ 等价于最小化按客流加权的平均等待 $\bar W = \sum_p w_p \bar W_p$，这正是求解器实际排序所用的量（`score`）。

**潮汐分配** $\mathbf{x} = (x_1,\dots,x_P)$ 是第二层决策：对每个时段取使 $\bar W_p(L,x_p)$ 最小的 $x_p$。求解评估时每个时段从空场开始；回放时潮汐隔间在时段交界处等占用者离开后翻转（第 2 节）。

### 1.4 黑箱结构

对本模型 $\bar W_p(L,x)$ 没有闭式解：男性在尿兜与隔间之间的路由是状态相关的（"哪条队看起来更短"），共用隔间服务两条队里等得最久的人，服务时长服从对数正态。因此求解器把 $\bar W$ 当作**黑箱、有噪声、评估昂贵**的函数，用离散事件仿真求值，并借助一个廉价的**代理模型**（第 3 节的闭式估算器）决定把仿真预算花在哪里。

---

## 2. 模型与评估器

### 2.1 离散事件引擎（`simulate.py`）

每个时段模拟为一个**回合**：到达为泊松过程，服务时长对每位顾客独立抽样（对数正态，变异系数 $\mathrm{cv}$；或指数分布）。二元堆按（时间, 插入序号）排序事件；唯一的服务事件是服务完成。

到达规则（按优先级）：

| 顾客 | 依次尝试的设施 |
|---|---|
| 女性 | 女隔间 → 共用隔间 → 划给女性的潮汐隔间 → 加入女厕队 |
| 男性大便 | 男隔间 → 共用隔间 → 划给男性的潮汐隔间 → 加入男厕队 |
| 男性小便（`men_pee_in_stalls` 开启时） | 尿兜空闲则用尿兜 → 男/共用/潮汐隔间空闲则用隔间 → 否则加入**预计等待更短**的那条队 |

尿兜队的预计等待为 $(\lvert Q_U\rvert+1)\,s_\mu / n_U$，隔间队为 $(\lvert Q_M\rvert+1)\,s_{\mathrm{mix}} / n_{\mathrm{live}}$，其中 $n_{\mathrm{live}}$ 是男性当前可进入的隔间数。

服务规则：

* 每条队内**先到先服务**；共用隔间取两条队队首中**等得最久**（到达时间最小）的那位；
* **潮汐隔间**按预先计算的切换表在时段交界翻转；若隔间正被占用，翻转推迟到占用者离开（`pend`）；可选地维护一段停用时间；
* 回合结束时仍在排队的顾客记为 **stranded**，使该回合平均等待为无穷；回放模式（`unfinished="censored"`）下改为计为等到时间窗结束。

公共随机数：到达流按 `(时段, 重复)` 由 32 位种子经 `stream_seed(seed, stream)` 一次生成，同一阶段内所有布局看到**同一批顾客**，因此布局之间的差异不是抽样噪声（第 6 节）。

### 2.2 统计与不确定性

$R$ 次重复下时段平均等待 $\bar W_p = \frac1R\sum_r \bar W_p^{(r)}$，标准误 $s_p = \sqrt{\frac{1}{R(R-1)}\sum_r(\bar W_p^{(r)}-\bar W_p)^2}$。全天得分是加权平均，方差为 $\sum_p (w_p s_p)^2$（各时段是独立随机流）。报告给用户的等待总时长为 $J = \sum_p N_p \bar W_p$；给定种子时求解完全确定，得分旁的"95% 置信区间"为 $\pm 1.96\,\mathrm{SE}$。

### 2.3 回放模式

`simulate_day` 把 $P$ 个时段流按递增的时间偏移拼接成一个整日回合，排队跨时段延续，结束时未服务的记为截尾等待。`day` 命令和浏览器回放都用它。优化评估则逐时段独立仿真（第 2.1 节），时段内到达的顾客全部服务完；求解与回放的唯一区别是排队是否跨时段延续。

### 2.4 求解目标与不确定性

求解器最小化按客流加权的平均等待 $\bar W$；乘以固定的日客流 $N = \sum_p N_p$ 即得到报告的等待总时长 $J = N\bar W$（秒，界面以人·时显示）。得分旁的"95% 置信区间"为加权平均的 $\pm 1.96\,\mathrm{SE}$，由各时段重复的方差合成。

---

## 3. 闭式估算器（`analytic.py`）

估算器是快速代理模型，唯一任务是排序与剪枝。它把每类设施池建模为带**有限时间窗**的 $M/G/c$ 类队列。

### 3.1 设施池等待

$c$ 个设施、到达率 $\lambda$、平均服务时长 $m$、服务时长平方变异系数 $C_s^2$（记 $\mathrm{SCV}=C_s^2$），提供负荷 $a = \lambda m$（Erlang）。设时间窗 $D$ 内有 $u$ 个**松弛时间**：

$$
u = \frac{(c-a)^2 D}{2\,(a + c\,\mathrm{SCV})\,m}.
$$

* **欠载**（$a<c$）：稳态期望等待

$$
W_\infty = E_c(c,a)\,\frac{m}{c-a}\,\frac{1+\mathrm{SCV}}{2},
$$

其中 Erlang-C 概率

$$
E_c(c,a) = \frac{\dfrac{a^c}{c!}\,\dfrac{1}{1-a/c}}{\displaystyle\sum_{k=0}^{c-1}\frac{a^k}{k!} + \dfrac{a^c}{c!}\,\dfrac{1}{1-a/c}}.
$$

由于时段从空场开始，稳态值还要乘以**从零出发的反射布朗运动**在时间窗内的均值作为暂态修正：

$$
R(u) = \frac{1}{u}\int_0^u \Bigl[\operatorname{erf}\sqrt{t} - 2t\,\operatorname{erfc}\sqrt{t} + 2\sqrt{t/\pi}\,e^{-t}\Bigr]\,dt
\;=\; \frac{u-\tfrac14-(u^2+u-\tfrac14)\operatorname{erfc}\sqrt{u} + (u^{3/2}+\tfrac12\sqrt{u})\,\pi^{-1/2}e^{-u}}{u},
\qquad W = W_\infty R(u).
$$

$R(0)=0$、$R(\infty)=1$；重载极限 $u\to 0$ 时 $R(u)\sim \frac{8}{3\sqrt\pi}\sqrt{u}$，正是反射布朗运动的临界 $O(\sqrt t)$ 行为。

* **过载**（$a\ge c$）：积压以漂移 $d=(a-c)/m$、每单位时间方差 $v=(a+c\,\mathrm{SCV})/m$ 增长，期望队长用布朗包络 $\sqrt{(dt)^2 + 2vt/\pi}$ 近似，并在时间窗上用四点 Simpson 公式平均。

分数容量 $c$（共用容量被拆分时女性池为 $n_W+n_S+x-\sigma n_S$）在 $\lfloor c\rfloor$ 与 $\lceil c\rceil$ 之间线性插值；$c<1$ 时视为以速度 $c$ 工作的单服务台，即 $W(\lambda,c,m,\mathrm{SCV},D) = W(\lambda,1,m/c,\mathrm{SCV},Dc)$。

### 3.2 两个路由均衡

给定布局与时段，估算器需要在重叠的设施池之间分流。两个分流都是一维求根，用 12 步对单调的"差值"函数在 $[0,1]$ 上二分：

1. **男性分流** $\phi\in[0,1]$——去隔间队排队的男性小便者比例。给定 $\phi$，去尿兜的男性流 $\lambda_1(1-\phi)$、去隔间的男性流 $\lambda_2+\lambda_1\phi$（其中 $\lambda_1=\lambda_m(1-q_m)$ 为小便者、$\lambda_2=\lambda_m q_m$ 为大便者），得到等待 $W_U(\phi)$、$W_S(\phi)$；取使 $W_S(\phi)-W_U(\phi)$ 变号的 $\phi$。
2. **共用隔间分流** $\sigma\in[0,1]$——共用容量中给女性的份额。女性看到 $c_F - (1-\sigma)n_S$ 个隔间，男性看到 $c_M - \sigma n_S$ 个；$\sigma$ 使两侧**隔间队**等待相等（尿兜不参与共用）。这正是"谁等得久谁先用"规则的均衡：共用隔间会流向隔间队等待更长的一侧。

时段得分为 $\bar W_p = (\lambda_m \bar W_m + \lambda_f \bar W_f)/(\lambda_m+\lambda_f)$；任一侧等待为无穷则时段不可行。

### 3.3 缓存与逐布局估算

男性等待只通过 $(n_U, c_M, \text{时段})$ 依赖布局，因此估算器对每个 `(时段, 尿兜数)` 在 $0.25$ 个隔间的网格上缓存 $(W_m, W_S, \phi)$ 曲线并在网格点间插值。对含潮汐隔间的布局，估算器在每个时段尝试所有 $x\in\{0,\dots,n_T\}$ 并保留最优，与仿真的做法一致。

### 3.4 估算器的定位

它是**用于剪枝的代理模型**，不是优化目标本身：忽略队与队之间的相关性、用 $M/G/c$ 矩近似对数正态服务、把路由均衡当作静态的。它与单次重复的粗仿真的秩相关在第 6 节实测（各预设 Spearman $\rho \approx 0.51$–$0.66$），这正是求解器从不报告估算值、并且要*扩大*筛选集合（第 4.3 节）的原因。报告中的所有得分都来自仿真。

---

## 4. 算法：四阶段筛选漏斗

可行布局数量随预算增长很快：各预设从 216（`night-market`，预算 21）到 7 628（`stadium`，预算 60），最坏情况下为 $O(B^4)$。对每个布局都做足够多次重复仿真的代价要以小时计，因此求解器采用**逐步收紧的筛选 + 渐进精确的仿真**。

```
阶段 0  枚举极大布局                      O(#layouts)            很便宜
阶段 1  闭式估算                          ~0.1–1 s               代理模型
阶段 2  粗仿真（每时段 1 次重复）         ~0.5–4 s               筛选
阶段 3  候选（少量重复）                  ~1–5 s                 排序
阶段 4  决赛（大量重复）                  ~1–10 s                最终答案
```

### 4.1 枚举极大布局

`enumerate_layouts(space, policies)` 列出预算内所有**极大**布局：剩余面积放不下任何设施。任何非极大布局都被再添一个最便宜设施的布局支配，可以跳过；这在不丢失最优解的前提下把候选集合缩小一个常数因子。

枚举顺序固定——总隔间数 $s=0,1,\dots$，再依次潮汐 $n_T$、共用 $n_S$、男隔间 $n_M$ 升序——当

$$
\mathrm{leftover} = B - k\bigl(n_M+n_W+c_S n_S+c_T n_T\bigr) \ge 0,
\quad n_U = \lfloor \mathrm{leftover}\rfloor,\quad
\mathrm{leftover}-n_U+1e-9 < \rho
$$

时加入该布局，其中 $\rho = \min(1, k\min\{1,c_S,c_T\})$ 是任意设施的最小可能占地。平局按枚举顺序打破；Python 与 JavaScript 引擎使用同一顺序，因此两个前端完全确定且一致。

### 4.2 阶段 1——解析估算

对每个布局计算加权估算 $\hat J(L)=\sum_p w_p \hat W_p(L)$ 与潮汐分配 $\hat{\mathbf{x}}$。$\hat J=\infty$（某类顾客无法被服务）的布局作为 **overloaded** 剔除，其余按 $\hat J$ 排序；排序后的列表同时用于生成取舍曲线（每个隔间数下的最优布局，`_tradeoff`）。

### 4.3 阶段 2——带扩宽筛选集的粗仿真

估算器有已知盲区，因此进入仿真的集合不只是它的前 $\alpha$：

* **前** $\max(\lceil \alpha n\rceil, m_{\min})$ 个布局（上限 $m_{\max}$），$n$ 为可行布局数（默认预算：$\alpha=0.30$，$m_{\min}=120$，$m_{\max}=2500$；演示预算：$\alpha=0.35$，$m_{\min}=150$，$m_{\max}=3000$）；
* **加上每个男隔间族** $\{L : n_M = j\}$ **与每个潮汐隔间族** $\{L : n_T = j\}$ 中估算最好的布局，因为估算器倾向于低估专用男隔间的价值。

（`optimize.py` 的 `screen_set` 用纯整数运算确定性地算出这个集合，浏览器端构建出相同的集合。）

每个入选布局在公共随机流上做**每时段 1 次重复**的仿真，并使用估算得到的潮汐分配，得到粗得分 $\tilde J(L)$。

### 4.4 阶段 3——候选

粗排前 $K$ 的布局做 $r$ 次重复（默认 $K=16$、$r=3$；演示档 $K=40$、$r=4$）。重复次数设有上限，保证单个时段模拟的顾客数不超过 `arrivals_per_period`：$r = \min\bigl(r_{\max}, \max(1, \lfloor A / n_p\rfloor)\bigr)$，其中 $n_p$ 是该时段第一条流实际包含的顾客数。每个时段选出总得分最优的潮汐 $x$，候选得分为 $\bar W = \sum_p w_p \bar W_p$。

### 4.5 阶段 4——决赛与最终答案

候选前 $F$ 名（默认 $F=5$，演示档 $F=8$）以更多重复重新仿真（默认 $R=10$，演示档 $R=24$，同样受 `final_arrivals_per_period` 上限约束），并记录逐顾客的详细统计。决赛布局按仿真得分排序，第一名作为 `best` 返回，整个列表即 `ranking`。粗仿真与候选阶段**只是过滤器**：没进决赛的布局不可能胜出；决赛得分是在相同随机流上的无偏估计。

### 4.6 伪代码

```
function SOLVE(scenario, budget):
    layouts ← ENUMERATE_MAXIMAL(scenario.space, scenario.policies)
    for L in layouts:
        (est, tide[L]) ← ESTIMATOR(scenario, L)            # O(P · n_T) 次 pool_wait
    feasible ← {L : est[L] < ∞};  overloaded ← layouts \ feasible
    sort feasible by est
    screen ← top α·|feasible| ∪ best of each (n_M) family ∪ best of each (n_T) family
    for L in screen:
        rough[L] ← SIMULATE_EPISODE(L, tide[L], rep = 0)   # 每时段 1 次重复
    candidates ← K best of screen by rough
    for L in candidates:
        score[L] ← SIMULATE_PERIODS(L, reps = r)           # 每时段选最优潮汐
    finalists ← F best of candidates by score
    for L in finalists:
        score[L] ← SIMULATE_PERIODS(L, reps = R)           # 详细统计
    return ranking = sort(finalists by score)
```

`SIMULATE_PERIODS` 对每个时段 $p$ 在同样的 $r$（或 $R$）次重复上评估所有潮汐 $x\in\{0,\dots,n_T\}$，取总得分最小的 $x$；这是合法的，因为潮汐是逐时段决策且目标中时段相互独立。

### 4.7 复杂度

设 $n$ 为枚举布局数，$S$ 为筛选集合，$P$ 为时段数，$T = n_T+1$ 为潮汐选项数。

| 阶段 | 工作量 | 购物中心（演示档） |
|---|---|---|
| 枚举 | $O(n)$ | 686 个布局 |
| 估算 | $O(n\,P\,T)$ 次池等待评估，每次 Erlang-C 为 $O(\max c)$ | 0.08 s |
| 粗仿真 | $\lvert S\rvert \cdot P \cdot n_p$ 位模拟顾客 | 0.55 s |
| 候选 + 决赛 | $K \cdot r \cdot P \cdot n_p + F \cdot R \cdot P \cdot n_p$ | 2.44 s（整次求解 3.07 s） |

估算器的缓存使男性曲线的代价与 $n_T$、$n_M$ 无关；求解的主要耗时在决赛阶段的仿真。

### 4.8 预算档位

`SimBudget` 控制精度与时间的权衡（`BUDGET_PROFILES`）：

| 档位 | 候选 | 决赛 | 重复 reps | 决赛重复 | 每时段到达上限 | 决赛到达上限 | 筛选比例 / 下限 / 上限 |
|---|---:|---:|---:|---:|---:|---:|---|
| `quick` | 10 | 3 | 2 | 5 | 2 000 | 8 000 | 0.15 / 60 / 600 |
| `default` | 16 | 5 | 3 | 10 | 4 500 | 20 000 | 0.30 / 120 / 2500 |
| `high` | 48 | 10 | 8 | 40 | 12 000 | 80 000 | 1.00 / 5000 / 20000 |
| `demo` | 40 | 8 | 4 | 24 | 6 000 | 40 000 | 0.35 / 150 / 3000 |

`demo` 是浏览器页面内嵌的档位；同一种子下 Python 与 JavaScript 给出同一答案（第 6.2 节）。

---

## 5. 为什么不做穷举？

穷举仿真精确，但代价是 $O(n)$ 倍。第 6 节在两个最小预设上实测了差距：漏斗找到穷举单次重复仿真前 5 名中的 **4 个**，推荐布局位于穷举粗排的前 5 名之内（`mall` 第 3 名、`night-market` 第 5 名）。默认预算下穷举粗排要 1.6 s，而整个漏斗求解 `mall` 只需 1.1 s，差距随预算增大而拉大（`stadium` 有 7 628 个布局，漏斗按预算只筛 218–2 585 个）。

因此漏斗的保证是**统计性与经验性的**，不是精确的：决赛集合由秩相关 $\rho \approx 0.5$–$0.66$ 的代理模型筛选，最终推荐是决赛中*仿真*最好的布局。估算排名很靠后、又不是其 $(n_M, n_T)$ 族最优的布局可能被漏掉；族最优的确定性纳入是一种启发式保护，不是保证。

---

## 6. 验证

全部检查在 `tests/` 中（约 100 个测试，`uv run pytest` 运行）：

* **引擎 vs 精确递推**——单服务台与多服务台队列对闭式 FIFO 递推（`test_simulate.py`）；$M/M/c$ 队列对 Erlang-C 误差 10% 以内（`test_mm_c_queue_agrees_with_erlang_c`）；
* **估算器 vs 仿真**——`pool_wait` 对仿真的 $M/M/c$ 等待在 ±30% 内（含过载与 15 分钟爆发场景，`test_pool_wait_agrees_with_simulation`）；松弛函数对数值积分；分数容量位于相邻整数容量之间；缓存与非缓存估算器一致；单性别场景；
* **求解器不变量**——固定种子可复现、多进程结果相同、更大预算不会让最优布局变差、枚举数量与极大性、筛选集合包含关系、取舍曲线完整、过载检测、进度回调（`test_optimize.py`）；
* **Python ↔ JavaScript 一致性**——`demo/index.html` 内嵌引擎与 Python 在 4 组「预设 × 预算」上比较至 $10^{-6}$（`test_parity_js.py`），32 位随机数序列对参考值逐位校验；
* **演示页自包含**——无外部资源、内嵌预设等于 Python 包预设、构建产物是最新的（`test_parity_js.py`）。

### 6.1 实测表

`uv run python scripts/benchmark.py`（演示预算，顺序执行；计时来自作者机器，绝对秒数因机器而异，比例关系不变）：

**漏斗规模与代理质量**

| 预设 | 布局数 | 过载 | 粗仿真 | 候选 | 决赛 | Spearman ρ（估算 vs 粗仿真） |
|---|---:|---:|---:|---:|---:|---:|
| mall | 686 | 76 | 218 | 40 | 8 | 0.507 |
| arena | 2151 | 151 | 705 | 40 | 8 | 0.523 |
| stadium | 7628 | 272 | 2585 | 40 | 8 | 0.655 |
| office | 943 | 92 | 302 | 40 | 8 | 0.602 |
| night-market | 216 | 42 | 150 | 40 | 8 | 0.657 |

**实际耗时与答案**（单机、顺序 Python、演示预算）

| 预设 | 解析筛选（s） | 粗仿真（s） | 完整求解（s） | 最优布局 | 人均等待 | 等待总时长（人·时/天） |
|---|---:|---:|---:|---|---:|---:|
| mall | 0.08 | 0.55 | 3.07 | `U2 M2 W5 S1 T1` | 8.2 s | 5.47 |
| arena | 0.22 | 2.57 | 12.80 | `U3 M0 W5 S3 T4` | 21.8 s | 21.83 |
| stadium | 0.88 | 3.71 | 6.14 | `U14 M2 W11 S1 T1` | 4.1 s | 1.51 |
| office | 0.15 | 0.73 | 3.07 | `U4 M1 W5 S3` | 9.3 s | 5.76 |
| night-market | 0.02 | 0.46 | 4.38 | `U2 M1 W3 S1 T1` | 27.2 s | 24.51 |

**漏斗 vs 穷举单次重复筛选**（默认预算；每个可行布局每个时段仿真 1 次）

| 预设 | 可行布局 | 穷举粗排前 5 | 漏斗决赛 | 重合 |
|---|---:|---|---|---:|
| night-market | 200 | `U4 M0 W2 S3` `U4 M0 W2 S2 T1` `U4 M0 W1 S2 T2` `U4 M0 W3 S2` `U2 M1 W3 S1 T1` | `U2 M1 W3 S1 T1` `U3 M2 W4` `U4 M0 W2 S2 T1` `U4 M0 W1 S2 T2` `U4 M0 W2 S3` | 4 / 5 |
| mall | 664 | `U2 M2 W6 S1` `U2 M1 W6 S1 T1` `U2 M2 W5 S1 T1` `U4 M0 W5 S3` `U3 M2 W7` | `U2 M2 W5 S1 T1` `U2 M2 W6 S1` `U2 M1 W6 S1 T1` `U3 M2 W7` `U3 M0 W4 S3 T1` | 4 / 5 |

穷举粗排挑的是**单次重复**下最好的布局，而漏斗的推荐来自决赛的多轮重复，所以当真实均值差在仿真噪声以内时两者可以不同（演示档下 `mall` 的 `U2 M2 W5 S1 T1` 与 `U2 M2 W6 S1` 都是 5.47 人·时/天）。

### 6.2 确定性

给定种子时整个流程完全确定：随机数为 32 位 mulberry32，每个 `(时段, 重复)` 的流由 `stream_seed(seed, stream)` 播种，平局按枚举顺序打破。JavaScript 移植版对随机数逐位一致，对解字典一致到 $10^{-6}$（容差来自少数统计量的浮点求和顺序）。

---

## 7. 局限

* **估算器是启发式代理模型。** 它与仿真的秩相关只是中等；族最优扩宽是对已知偏差（低估专用男隔间）的启发式修正，并不保证每个好布局都能进入筛选。
* **求解时各时段相互独立。** 回放（`day` 与演示页）会跨时段延续排队，求解不会。对时段很短（如体育场 15 分钟中场）的场景这是建模选择而非近似误差，并在假设中说明。
* **估算器用矩近似对数正态服务**；仿真直接抽对数正态。
* **不考虑中途放弃、看到长队离开、走不动的时间、清洁停用**（引擎支持停用时间，但预设未暴露）、无障碍或家庭隔间。
* **潮汐决策按段预先确定**，不是随时段内情况自适应调整。
* **所有预设数字均为示意值**，不是实测数据；代码不对真实公厕设计规范作任何断言。

---

## 8. 复现与引用

```bash
uv sync
uv run pytest                              # 约 100 个测试
uv run python scripts/benchmark.py         # 上面的实测表
uv run python scripts/build_demo.py --check
uv run toilet optimize --preset mall --profile demo
```

引用：

```bibtex
@software{toilet_research,
  title  = {Toilet Research: optimal allocation of stalls and urinals},
  author = {StanleyChanH},
  year   = {2026},
  url    = {https://github.com/StanleyChanH/ToiletResearch},
  note   = {Queueing simulation and screening-based optimisation, MIT licence}
}
```

### 参考文献

* Erlang, A. K. (1917). Solution of some problems in the theory of probabilities of significance in telephone traffic. *Nyt Tidsskrift for Matematik*.
* Page, E. (1958). Results from a queue with a non-Poisson input. *Journal of the Royal Statistical Society B*.
* Kingman, J. F. C. (1961). The single server queue in heavy traffic. *Mathematical Proceedings of the Cambridge Philosophical Society*.
* Abate, J. & Whitt, W. (1987). Transient behaviour of the $M/M/1$ queue: a reflected random walk. *ACM Transactions on Modeling and Computer Simulation*.
* Harrison, J. M. & Williams, R. J. (1987). Brownian models of feedforward queueing networks. *SIAM Journal on Applied Mathematics*.
* Abramowitz, M. & Stegun, I. A. (1964). *Handbook of Mathematical Functions*, 7.1.26（`erfc` 多项式）。
* Law, A. M. (2015). *Simulation Modeling and Analysis*, 5th ed.——公共随机数与输出分析。
