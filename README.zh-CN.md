# Toilet Research · 厕位优化实验室

**厕所隔间与尿兜的最优配置：一个关于「厕所平权」（potty parity）的排队论与离散事件仿真研究。**

[![CI](https://github.com/StanleyChanH/ToiletResearch/actions/workflows/ci.yml/badge.svg)](https://github.com/StanleyChanH/ToiletResearch/actions/workflows/ci.yml)
[![在线演示](https://img.shields.io/badge/%E5%9C%A8%E7%BA%BF%E6%BC%94%E7%A4%BA-%E6%B5%8F%E8%A7%88%E5%99%A8%E7%9B%B4%E6%8E%A5%E7%8E%A9-1A1C1E)](https://stanleychanh.github.io/ToiletResearch/)
[![算法说明](https://img.shields.io/badge/%E7%AE%97%E6%B3%95-%E6%9C%80%E4%BC%98%E5%8C%96%E7%AC%94%E8%AE%B0-1A1C1E)](docs/algorithm.zh-CN.md)
[![研究结果](https://img.shields.io/badge/%E7%BB%93%E6%9E%9C-%E6%95%8F%E6%84%9F%E6%80%A7%E7%A0%94%E7%A9%B6-1A1C1E)](docs/results.zh-CN.md)
[![引用](https://img.shields.io/badge/%E5%BC%95%E7%94%A8-CITATION.cff-1A1C1E)](CITATION.cff)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-1A1C1E)](https://docs.astral.sh/uv/)
[![License: MIT](https://img.shields.io/badge/license-MIT-1A1C1E)](LICENSE)
[![English](https://img.shields.io/badge/README-English-1A1C1E)](README.md)
[![中文](https://img.shields.io/badge/README-%E4%B8%AD%E6%96%87-1A1C1E)](README.zh-CN.md)

![浏览器演示（中文）：购物中心场景的推荐布局，下方是一天的回放](docs/demo.png)

**在线演示：** [stanleychanh.github.io/ToiletResearch](https://stanleychanh.github.io/ToiletResearch/) · **English:** [README.md](README.md)

---

## 摘要

女厕排队比男厕长，「厕所平权」（potty parity）讨论的是面积应如何在两性之间分配。这种不对称首先是机械的：一个尿兜不到一分钟就能服务一位小便男性，占地只有隔间的三分之一；隔间则要服务所有人，且要几分钟。本仓库把这一观察写成一个明确的优化问题。一个厕所是五类设施数量的向量——尿兜、男隔间、女隔间、共用（全性别）隔间、潮汐（可切换）隔间。给定面积预算、一天中不同客流形态的若干时段以及如厕时长分布，求解器在面积内所有极大布局中搜索，返回**全体访客等待时间之和最小**的布局。目标函数没有闭式解——访客在队列之间自适应路由——因此布局由带公共随机数的离散事件仿真打分，并用有限时段的 Erlang-C 估算器做筛选。本文给出模型、算法、针对精确排队递推的验证、可复现的敏感性研究，以及一个在浏览器里运行同一套引擎的 JavaScript 演示。所有结论都是关于示意模型的，不是对真实建筑的实测。

## 研究问题

研究围绕四个问题组织，答案由 `scripts/sensitivity.py` 可复现地写入 `results/*.csv` 与 `docs/figures/*.svg`，全文见 [docs/results.zh-CN.md](docs/results.zh-CN.md)（英文：[docs/results.md](docs/results.md)）：

| | 问题 | 简短答案（除注明外为购物中心场景） |
|---|---|---|
| **RQ1** | 客流越来越偏女性时，面积归谁？ | 最优组合单调但并非平滑地移动；女性占比 20% → 80%，等待总时长涨约 18 倍（1.22 → 21.80 人·时/天）；潮汐隔间在 50% 以上才出现。 |
| **RQ2** | 答案对隔间 : 尿兜占地比有多敏感？ | 非常敏感：比值 2 → 6，最优等待总时长相差约 5 000 倍（0.15 → 770 人·时/天）；比值超过 3.5 后共用/潮汐隔间退出最优解。 |
| **RQ3** | 共用隔间与潮汐隔间各值多少？ | 购物中心里共用节省 14.5%；日内不翻转时潮汐为 0%；arena（女性占比 45% → 80%）的最优解用 6 个潮汐隔间。 |
| **RQ4** | 各场景的推荐布局是什么？ | 购物中心 `U2 M2 W5 S1 T1`、arena `U3 M0 W4 S2 T6`、体育场 `U14 M2 W11 S1 T1`、写字楼 `U2 M2 W6 S1 T1`、夜市 `U2 M1 W3 S1 T1`。 |

## 背景

模型落在三条文献的交汇处：多服务台排队论（Erlang-C、$M/G/c$；Erlang 1917、Page 1958）、重载近似（反射布朗运动；Kingman 1961、Abate & Whitt 1987、Harrison & Williams 1987）与仿真方法（公共随机数；Law 2015）。政策争论的来龙去脉见背景笔记 [docs/background.zh-CN.md](docs/background.zh-CN.md)（英文：[docs/background.md](docs/background.md)）。

有两个选择是规范性的，且被明确写出：(i) **目标是全体等待时间之和**（功利主义准则；分组之间的公平被报告但不被优化）；(ii) 预设里的每个数字都是**示意值**，凭常识取，不是实测。假设、模型结论与价值判断的区分见背景笔记中的表格。

## 模型

一个厕所是布局 $L=(n_U, n_M, n_W, n_S, n_T)$——尿兜、男隔间、女隔间、共用（全性别）隔间、潮汐（可切换）隔间——面积成本为 $n_U + k(n_M + n_W + c_S n_S + c_T n_T) \le B$，其中 $k$ 是隔间 : 尿兜的占地比。一天分为若干时段 $p$，各有时段到达率 $\lambda_p$、女性占比 $f_p$ 与时长 $D_p$。

- **到达**在各时段内为泊松过程；**如厕时长**服从对数正态（或指数）分布，均值按性别与需求（小便 / 大便）设定，与所用设施无关。
- **路由。** 女性使用女隔间、共用隔间或划给女性的潮汐隔间。男性小便时尿兜空闲就用尿兜，否则用能进的隔间，或加入预计等待更短的队；男性大便用隔间。
- **规则。** 每条队先到先服务。共用隔间给两条队里等得最久的人。潮汐隔间在时段交界处等占用者离开后翻转。
- **目标。** 在布局与逐时段潮汐分配 $\mathbf{x}$ 上最小化 $J(L,\mathbf{x})=\sum_p N_p\,\bar W_p(L,x_p)$：一天的等待时间之和（人·秒）。让某类顾客无设施可用的布局得 $+\infty$。

完整表述、路由均衡与公式见 [docs/algorithm.zh-CN.md](docs/algorithm.zh-CN.md)（英文：[docs/algorithm.md](docs/algorithm.md)）。

## 最优化算法

决策空间离散，可行集不大（几百到几千个极大布局），但每次评估都是昂贵且有噪声的仿真，目标函数没有闭式解。求解器采用**四阶段筛选漏斗**：

1. **枚举**面积内所有极大布局。
2. **闭式估算**每个布局：每类设施池用有限时段 Erlang-C，加上从空场起步的反射布朗运动暂态项；再用两个 12 步二分求路由均衡（男性在尿兜 / 隔间之间的分流；共用隔间在两条隔间队之间的分流）。代理模型只负责排序——实测它与单次重复仿真的 Spearman ρ ≈ 0.51–0.66。
3. **粗仿真**：对扩宽后的筛选集合（估算前 30% 加上每个男隔间族、每个潮汐隔间族的最优布局）做每时段 1 次重复，使用公共随机数。
4. **候选**（粗排前 K，做几次重复）与**决赛**（前 F，做多次重复，每时段数万访客）。报告的分数永远是仿真均值，从不是估算值。

所有比较都用公共随机数：每个布局看到相同的到达流，差异不是客流噪声。方法笔记给出伪代码、复杂度、预算档（`quick`、`default`、`high`、`demo`）以及验证表，包括漏斗规模、耗时与在两个最小场景上的穷举搜索对照。浏览器演示内嵌了同一引擎的逐行 JavaScript 移植，与 Python 的答案一致到 $10^{-6}$。

## 结果

各内置场景的推荐布局（默认预算档，种子 7；完整表格见 [docs/results.zh-CN.md](docs/results.zh-CN.md)）：

| 预设 | 推荐布局 | 人均等待 | 等待总时长（人·时/天） |
|---|---|---:|---:|
| `mall` | `U2 M2 W5 S1 T1` | 9.5 s | 6.31 |
| `arena` | `U3 M0 W4 S2 T6` | 23.7 s | 23.71 |
| `stadium` | `U14 M2 W11 S1 T1` | 3.5 s | 1.29 |
| `office` | `U2 M2 W6 S1 T1` | 9.3 s | 5.74 |
| `night-market` | `U2 M1 W3 S1 T1` | 28.3 s | 25.49 |

![女性占比从 20% 到 80% 时的等待总时长与设施构成](docs/figures/sensitivity.svg)

四条发现各用一句话：最优解从 20% 女性时的 4 个尿兜、3 个共用隔间，变为 80% 女性时的 2 个尿兜、7 个女隔间、1 个共用隔间，等待总时长涨约十八倍——组合是分段跳变而非平滑移动；隔间 : 尿兜占地比主导几何（比值 2 与 6 之间，等待总时长相差约 5 000 倍）；购物中心里共用值约 15%，而潮汐在日内客流不翻转时一文不值，翻转时（arena）就拿下 6 个隔间；每个场景的答案反映其客流形态，而不是一条普适规则。

验证：引擎与精确 FIFO 递推、Erlang-C 一致；估算器在多种工况下与仿真相差 ±30% 以内；求解器给定种子可复现、多进程结果一致；Python 与 JavaScript 一致到 $10^{-6}$；在两个最小场景上，漏斗决赛与穷举单次重复前 5 重合 4/5。

## 可复现性

- **环境。** `uv sync`（Python 3.10+；锁文件 `uv.lock`）；Node 22 仅用于一致性测试。
- **每个产物一条命令。** `uv run pytest`（107 个测试）、`uv run python scripts/benchmark.py`（`docs/algorithm.md` 的耗时与漏斗表）、`uv run python scripts/sensitivity.py`（`docs/results.md` 背后的 CSV 与 SVG）、`uv run python scripts/build_demo.py --check`（演示页是最新的）。
- **已提交的产物。** `results/sensitivity.csv`、`results/benchmark.csv`、`results/exhaustive.csv`、`docs/figures/sensitivity.svg`、`docs/figures/rho.svg`。文档中引用的每个数字都来自这些文件；没有手工录入的数字。
- **确定性。** 随机数为 32 位 mulberry32，每个 `(时段, 重复)` 的流由运行种子派生，平局按枚举顺序打破。
- **机器。** 时间是作者机器上的墙钟秒；绝对数值因机器而异，比例关系不变。

## 快速开始

```bash
uv run toilet optimize --preset mall --profile demo
```

运行求解器（首次使用会在本地环境安装本包），打印推荐布局、分时段统计、隔间与尿兜的取舍曲线以及候选布局（加 `--lang zh` 看中文报告，`--json` 输出完整解）。

演示页双击 [`demo/index.html`](demo/index.html) 或访问[在线页面](https://stanleychanh.github.io/ToiletResearch/)；它是单个自包含文件，不联网，中英双语。配置写进链接：「复制当前配置链接」给出的 URL 能原样重新打开你调好的场景。

## 你要配置的七件事

| # | 配置项 | 在哪里改 | 默认值（mall） |
|---|--------|----------|----------------|
| 1 | **隔间与尿兜的占地比例**——一个隔间顶几个尿兜位 | `space.stall_per_urinal`、`--ratio` | 3.0 |
| 2 | **男、女小便时长** | `service.male_urination`、`service.female_urination` | 40 s、90 s |
| 3 | **男、女大便时长** | `service.male_defecation`、`service.female_defecation` | 300 s、300 s |
| 4 | **人流量比例**——每个时段的每分钟到达人数与女性占比（演示页有一个「女性占比」滑块统一所有时段，也能按时段分别设置） | `demand.periods[]` | 4 个时段，女性 55–60% |
| 5 | **是否允许男女共用部分隔间** | `policies.allow_shared`、`--no-shared` | 允许 |
| 6 | **男、女各自大便的比例** | `demand.male_defecation_share`、`demand.female_defecation_share` | 12%、10% |
| 7 | **是否允许潮汐隔间**——按时段在「男」「女」门牌之间切换的隔间 | `policies.allow_tidal`、`--no-tidal` | 允许 |

模型还需要几个参数，也可以调：面积预算（以尿兜位计）、共用 / 潮汐隔间的面积溢价、如厕时长的波动与分布、以及尿兜排队时男性能否进隔间小便。

## 命令行

```text
toilet optimize [--preset NAME] [--budget N] [--ratio R] [--rate R] [--female-share S]
                [--no-shared] [--no-tidal] [--no-pee-in-stalls] [--seed N]
                [--profile quick|default|high|demo] [--jobs N] [--lang en|zh] [--json] [--quiet]
toilet presets  [--lang en|zh] [--json]
toilet compare  [与 optimize 相同的场景参数]             # 固定男女 vs 共用 vs 潮汐 vs 两者
toilet day      [同上] [--layout "U2 M2 W5 S1 T1"]       # 回放连续的一天
```

- `optimize`（别名 `opt`）是主命令；`--budget` 是面积（尿兜位），`--rate` 与 `--female-share` 一次性覆盖所有时段。
- `compare` 在四种灵活策略下分别求解同一栋楼，直接读出共用与潮汐隔间的价值。
- `day` 把时段首尾相接回放，排队跨时段延续。
- `--jobs 0` 在粗仿真阶段启用多进程；结果与单进程一致。

## Python API

```python
from toilet_research import (
    BUDGET_PROFILES, Layout, PRESETS, analytic_layout, simulate_day, solve,
)

# 从一个预设出发，改成你想要的样子。嵌套字段用「节__字段」。
scenario = PRESETS["arena"].with_(
    space__budget=50.0,                 # 更大的面积
    service__female_urination=75.0,     # 如厕更快
    policies__allow_tidal=False,        # 不允许潮汐隔间
)

solution = solve(scenario, BUDGET_PROFILES["demo"])
best = solution.best
print(best.layout.code())               # U2 M0 W5 S9：9 个共用隔间
print(round(best.wait_total_seconds / 3600, 2), "人·时 / 天")
for period in best.periods:
    print(period.name, round(period.wait_mean_female, 1), "s 女性平均等待")

# 把推荐方案当成连续的一天回放（每个时段一个潮汐划归数）
replay = simulate_day(best.layout, best.tide, scenario, BUDGET_PROFILES["demo"])
print(round(max(replay.stats.wait_max_male, replay.stats.wait_max_female)), "s 最长等待")

# 单独用解析估算——每个布局只需毫秒级。
# Layout(尿兜, 男隔间, 女隔间, 共用隔间, 潮汐隔间)
print(round(analytic_layout(Layout(2, 2, 5, 1, 1), PRESETS["mall"])[0], 1), "s 估算人均等待")
```

`solve()` 接受 `progress` 回调，会收到 `{"stage": "screen" | "rough" | "simulate", "done": n, "total": n}` 字典。`solution.to_dict()` 可序列化成 JSON（`Infinity` 变成 `null`）；场景对象可通过 `Scenario.to_dict()` / `Scenario.from_dict()` 往返。

## 内置场景

所有预设数字都是示意值，不是实测数据。

| 预设 | 客流 | 面积 | 推荐布局（默认预算） |
|------|------|------|----------------------|
| `mall` | 全天平稳，晚间小高峰，女性 55–60% | 30 | `U2 M2 W5 S1 T1`——共用隔间吃掉了晚高峰 |
| `arena` | 上午亲子展、下午男性为主的电竞决赛、晚上 80% 女性的演唱会 | 42 | `U3 M0 W4 S2 T6`——大部分隔间是潮汐的 |
| `stadium` | 平时几乎没人要隔间，中场休息所有人同时涌来 | 60 | `U14 M2 W11 S1 T1`——尿兜、尿兜、尿兜 |
| `office` | 早晚通勤双高峰加午休高峰 | 33 | `U2 M2 W6 S1 T1` |
| `night-market` | 如厕时间短，深夜酒吧人流 | 21 | `U2 M1 W3 S1 T1` |

`uv run toilet presets` 用英文列出。

## 浏览器演示

`demo/index.html` 由 `scripts/build_demo.py` 从 `demo/src/` 生成。它内嵌了直接来自 Python 包的预设与演示预算，以及 `engine.js`——模型与求解器的逐行 JavaScript 移植（同一随机数、同一枚举顺序、同一结果）。界面包含：七项参数的设置面板（含一个「女性占比」滑块并显示每天男女的人数）、画成一排门牌的推荐布局、大白话的「这个布局在做什么」、一天的回放（播放、拖动、跳到最挤时刻、点任意设施）、隔间还是尿兜的取舍图、可点击的排名表（带与最佳的差距）、四种策略的对比与一句结论，以及页脚的「求解算法」说明。全部在本地运行；页面只在 `localStorage` 里保存语言偏好。

## 项目结构

```text
src/toilet_research/
  rng.py        mulberry32、到达流、对数正态 / 指数抽样
  config.py     Scenario（service、demand、space、policies、objective）、Layout、SimBudget
  analytic.py   有限时段 Erlang-C 估算器与路由均衡
  simulate.py   离散事件引擎；单时段与整日回放；记录
  optimize.py   枚举、筛选、漏斗、Solution、compare_policies
  presets.py    内置场景
  cli.py        `toilet` 命令
demo/           index.html（生成）与 src/（style.css、body.html、i18n.js、engine.js、app.js）
scripts/        build_demo.py、benchmark.py、sensitivity.py
results/        sensitivity.csv、benchmark.csv、exhaustive.csv（生成并提交）
docs/           algorithm.md、results.md、background.md、references.bib（及 .zh-CN.md 对应文件）
                figures/*.svg、demo.png、demo-en.png
tests/          单元测试、精确递推校验、JS 一致性、仓库检查
CITATION.cff、CHANGELOG.md、CONTRIBUTING.md、CODE_OF_CONDUCT.md、SECURITY.md、Makefile
index.html      跳到 demo/index.html（GitHub Pages 根入口）
```

## 局限、伦理与数据

- 模型是**探索权衡的决策辅助**，不是建筑规范、合规工具，也不是关于任何真实场所的经验结论。
- **等待总时间是功利主义目标**，可能让某一群体平均多等；分组平均值与尾部占比始终与总时间并排报告。
- 假设：时段内到达为泊松过程；没有中途放弃或看到长队离开；估算器里路由均衡是静态的、对数正态服务用矩近似；求解时各时段独立（回放是连续的）；潮汐决策按段预先确定。
- 预设里的人口与时长数字都是**示意值**，不应被读作对任何人群的断言。`docs/background.zh-CN.md` 说明了需要什么实地数据来替换它们。
- 不收集任何个人数据；演示完全在浏览器里运行。

## 引用

如果你在教学或研究中使用 Toilet Research，请引用本软件（元数据见 [`CITATION.cff`](CITATION.cff)，BibTeX 见 [`docs/references.bib`](docs/references.bib)）：

```bibtex
@software{toilet_research,
  title   = {Toilet Research: optimal allocation of stalls and urinals},
  author  = {{StanleyChanH}},
  year    = {2026},
  version = {1.0.0},
  url     = {https://github.com/StanleyChanH/ToiletResearch},
  note    = {Queueing theory, discrete-event simulation and screening-based optimisation. MIT licence.}
}
```

## 开发与贡献

```bash
uv sync                                   # 带开发依赖的环境
uv run pytest                             # 107 个测试
uv run ruff check src tests scripts       # 代码检查
uv run python scripts/build_demo.py       # 改完 demo/src 后重新生成 demo/index.html
```

贡献规则见 [CONTRIBUTING.md](CONTRIBUTING.md)（保持数字可复现、保持 Python 与 JavaScript 同步、改 `demo/src/` 而不是 `demo/index.html`）、[行为准则](CODE_OF_CONDUCT.md) 与 [更新日志](CHANGELOG.md)。CI 在每次 push 与 pull request 时运行代码检查、演示页检查与测试；GitHub Pages 从 `main` 提供演示页。

## 许可

MIT——见 [LICENSE](LICENSE)。文档文字与脚本生成的图表以同一许可发布。

## 参考文献

方法来源（完整 BibTeX 见 [`docs/references.bib`](docs/references.bib)）：

- Erlang, A. K. (1917). Solution of some problems in the theory of probabilities of significance in telephone traffic. *Nyt Tidsskrift for Matematik*.
- Page, E. (1958). Results from a queue with a non-Poisson input. *Journal of the Royal Statistical Society B*.
- Kingman, J. F. C. (1961). The single server queue in heavy traffic. *Mathematical Proceedings of the Cambridge Philosophical Society*.
- Abate, J. & Whitt, W. (1987). Transient behaviour of the M/M/1 queue: a reflected random walk. *ACM Transactions on Modeling and Computer Simulation*.
- Harrison, J. M. & Williams, R. J. (1987). Brownian models of feedforward queueing networks. *SIAM Journal on Applied Mathematics*.
- Abramowitz, M. & Stegun, I. A. (1964). *Handbook of Mathematical Functions*.
- Law, A. M. (2015). *Simulation Modeling and Analysis*, 5th ed.

政策争论的背景与延伸阅读见 [docs/background.zh-CN.md](docs/background.zh-CN.md)。
