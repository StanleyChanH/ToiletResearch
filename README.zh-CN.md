# 厕位优化实验室 · Toilet Research

**一个厕所该建几个隔间、几个尿兜？其中多少给男厕、多少给女厕、多少男女共用、多少按时段切换？**

给定一块面积、一股客流和如厕时长，项目会穷举面积预算内所有「男隔间 / 女隔间 / 共用隔间 / 潮汐隔间 / 尿兜」的分配，仿真排队过程，找出**全体人员等待时间之和最小**的布局。

[![CI](https://github.com/StanleyChanH/ToiletResearch/actions/workflows/ci.yml/badge.svg)](https://github.com/StanleyChanH/ToiletResearch/actions/workflows/ci.yml)
[![在线演示](https://img.shields.io/badge/%E5%9C%A8%E7%BA%BF%E6%BC%94%E7%A4%BA-%E6%B5%8F%E8%A7%88%E5%99%A8%E7%9B%B4%E6%8E%A5%E7%8E%A9-1A1C1E)](https://stanleychanh.github.io/ToiletResearch/)
[![算法说明](https://img.shields.io/badge/%E7%AE%97%E6%B3%95-%E6%9C%80%E4%BC%98%E5%8C%96%E6%96%B9%E6%B3%95%E8%AF%B4%E6%98%8E-1A1C1E)](docs/algorithm.zh-CN.md)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-1A1C1E)](https://docs.astral.sh/uv/)
[![License: MIT](https://img.shields.io/badge/license-MIT-1A1C1E)](LICENSE)
[![English](https://img.shields.io/badge/README-English-1A1C1E)](README.md)
[![中文](https://img.shields.io/badge/README-%E4%B8%AD%E6%96%87-1A1C1E)](README.zh-CN.md)

![浏览器演示（中文）：购物中心场景的推荐布局，下方是一天的回放](docs/demo.png)

**在线演示：[stanleychanh.github.io/ToiletResearch](https://stanleychanh.github.io/ToiletResearch/)** · **English: [README.md](README.md)**

> 先玩演示：选个场景、拖一下滑块，看队列回放和推荐布局怎么变；想自己算数时再用命令行。

- **直接玩**：用浏览器打开 [`demo/index.html`](demo/index.html)（或[在线演示](https://stanleychanh.github.io/ToiletResearch/)）。它是单个自包含文件——不用服务器、不用构建、不联网——内置中文 / English 切换。配置会写进链接：「复制链接」按钮给出的 URL 能原样重新打开你调好的场景。
- **命令行**：`uv run toilet optimize --preset arena` 打印推荐布局、隔间与尿兜的取舍表以及候选排名。
- 继续往下读，了解模型、你可以调的七个旋钮，以及为什么上面那个购物中心最后是 2 个尿兜、2 个男隔间、5 个女隔间、1 个共用隔间和 1 个潮汐隔间。数学建模、四阶段求解器、复杂度与验证表见 [docs/algorithm.zh-CN.md](docs/algorithm.zh-CN.md)（English: [docs/algorithm.md](docs/algorithm.md)）。

> 所有预设里的数字都是示意值，不是实测数据。这是一个用来探索权衡的排队论沙盒，不是建筑设计规范。

---

## 目录

- [快速开始](#快速开始)
- [你要配置的七件事](#你要配置的七件事)
- [「最优」是什么意思](#最优是什么意思)
- [求解流程](#求解流程)
- [最优化算法说明](#最优化算法说明)
- [模型](#模型)
- [内置场景](#内置场景)
- [命令行](#命令行)
- [Python API](#python-api)
- [浏览器演示](#浏览器演示)
- [玩一玩能发现什么](#玩一玩能发现什么)
- [项目结构](#项目结构)
- [开发](#开发)
- [许可](#许可)

## 快速开始

项目用 [uv](https://docs.astral.sh/uv/) 管理，需要 Python 3.10 或更高版本。

```bash
uv run toilet optimize --preset mall --profile demo
```

第一次运行会在本地虚拟环境里安装这个包，然后打印（用演示档 `demo`；`--profile default` 耗时相当，推荐同一个布局，只是误差棒更宽）：

```text
推荐布局
  U2 M2 W5 S1 T1   (2 个尿兜 · 2 个男隔间 · 5 个女隔间 · 1 个共用 · 1 个潮汐)
  占用 29.9 / 30 面积

  优化目标 · 全体人员等待时间之和：每天 5.47 人·时（2400 位顾客，人均 8 s，95% 置信区间 ± 2 s）
  男性平均等待 5 s，女性 11 s · 0.8% 的人等待超过 3 分钟
```

布局代码的读法是 `U<尿兜> M<男隔间> W<女隔间> S<共用隔间> T<潮汐隔间>`。

演示页面直接打开文件就行——双击它，或者把仓库挂成静态服务：

```bash
uv run python -m http.server 8000     # 然后访问 http://localhost:8000/demo/
```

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

此外还有几个模型需要、也允许你调的量：面积预算（以尿兜位计）、共用 / 潮汐隔间多占的面积（两侧都要开门）、如厕时长的波动与分布，以及尿兜排队时男性是否可以进隔间小便。

## 「最优」是什么意思

优化目标是**全体人员的等待时间之和**：一天里所有时段、所有男性与女性排队等候的时长总和（人·时）。不做任何公平性加权。报告里仍会分别给出男性和女性的平均等待，以及等待超过三分钟的人数占比，让你看清一个布局里谁赢谁输——但排名只看总和。

如果某种布局下有人在某个时段完全找不到能用的设施（例如一个女隔间都放不下），它的目标值记为无穷大并被排除；报告会说明这类布局有多少个。

## 求解流程

这是一个离散、带噪声的黑箱优化问题：五个整数计数定义布局；目标（全体人员的等待总时长）没有闭式解，因为顾客在队列之间自适应路由、服务时长服从对数正态；可行集是面积内几百到几千个极大布局。每个都认真仿真要成千上万顾客，所以求解器采用**四阶段筛选漏斗**——先用便宜的代理模型，最后才花仿真预算：

1. **枚举**面积内所有极大布局（不会再剩下一个够放设施的空位）。
2. **解析估算**每个布局：每类设施池用 Erlang-C，因时段从空场开始而乘以反射布朗运动的精确暂态修正；再用两个 12 步二分求路由均衡（男性在尿兜与隔间之间的分流；共用隔间在两条隔间队之间的分配，直到两侧等待相等）。这一步足够快——686 个布局约 0.1 秒——排序也足够准来做剪枝：与单次重复仿真的秩相关 Spearman ρ ≈ 0.51–0.66（见算法说明的实测）。
3. **粗仿真**：对扩宽后的筛选集合（估算前 30% 加上每个男隔间族、每个潮汐隔间族的最优布局）做每时段 1 次重复。
4. **候选**：粗排前 K 名（默认 K=16，演示档 40），每种做几次重复。
5. **决赛**：候选前 F 名（默认 5，演示档 8）做更多次重复（每时段 10–24 次，数万位顾客），带标准误排定名次。返回的是决赛中仿真得分最高者——永远是仿真分，从不是估算值。

所有布局看到的是**同一批到达流**（公共随机数，mulberry32 按「时段 × 重复」播种），所以布局之间的差异不是不同客流带来的噪声；潮汐隔间逐时段决定划给女性的数量。一次求解约 2–13 秒。`--profile quick|default|high|demo` 用来在精度和速度之间取舍；`demo` 就是浏览器页面用的那份精确预算，同一种子下网页和命令行逐位一致。

## 最优化算法说明

完整文档——问题定义与符号、有限时段的 Erlang-C 估算器、两个路由均衡、漏斗各阶段与预算档、复杂度、确定性、实测的漏斗规模 / 耗时 / Spearman ρ / 与穷举搜索的对比、局限与参考文献——见 **[docs/algorithm.zh-CN.md](docs/algorithm.zh-CN.md)**（English: **[docs/algorithm.md](docs/algorithm.md)**）。其中每张表都由 `uv run python scripts/benchmark.py` 生成。

一段话概括：目标是在满足面积预算的极大布局 $L=(n_U,n_M,n_W,n_S,n_T)$ 上最小化 $\sum_p N_p \bar W_p(L, x_p)$；$\bar W_p$ 是仿真均值；估算器是代理模型；漏斗用 1 次重复筛选、几次重复排候选、多次重复定决赛。它的保证是统计性与经验性的，不是精确最优——算法说明第 5 节说明了可能漏掉什么。

## 模型

- **到达**：每个时段是泊松过程，各有自己的到达率和女性占比。顾客到达后排队，按先到先服务开始使用并离开，没有人因为队太长而放弃。
- **如厕时长**：默认对数正态分布（可换指数分布），均值由你设定，与使用哪类设施无关。
- **谁用什么**：女性用女隔间、共用隔间或划给女性的潮汐隔间。男性小便时若尿兜空着就用尿兜；否则用他能进的隔间（男隔间、共用隔间或划给男性的潮汐隔间），或者在两条队——尿兜队和隔间队——里挑一条看起来更短的排。男性大便用隔间。**共用隔间**给两条队里等得最久的人。**潮汐隔间**在时段边界切换为「男」或「女」，等里面的人用完再换。
- **时段是独立评估的**：每个时段从空场开始，时段内到达的人最终都会被服务，等待时间算到开始服务为止。`day` 命令和演示里的回放则把各时段首尾相接成连续一天，排队会跨时段延续。
- **面积**：一个尿兜算一个位；一个隔间占 `stall_per_urinal` 个位；共用或潮汐隔间再贵一点（两侧都要开门）。

演示页底部的「模型假设」用大白话又列了一遍。

## 内置场景

| 预设 | 客流 | 面积 | 求解器推荐的布局（默认预算） |
|------|------|------|------------------------------|
| `mall` | 全天平稳，晚间小高峰，女性 55–60% | 30 | `U2 M2 W5 S1 T1`——共用隔间吃掉了晚高峰 |
| `arena` | 上午亲子展、下午男性为主的电竞决赛、晚上 80% 女性的演唱会 | 42 | `U3 M0 W4 S2 T6`——大部分隔间是潮汐的 |
| `stadium` | 平时几乎没人要隔间，中场休息所有人同时涌来 | 60 | `U14 M2 W11 S1 T1`——尿兜、尿兜、尿兜 |
| `office` | 早晚通勤双高峰加午休高峰 | 33 | `U2 M2 W6 S1 T1` |
| `night-market` | 如厕时间短，深夜酒吧人流 | 21 | `U2 M1 W3 S1 T1` |

所有数字都是示意。用 `uv run toilet presets` 列出（加 `--lang zh` 看中文）。

## 命令行

```text
toilet optimize [--preset NAME] [--budget N] [--ratio R] [--rate R] [--female-share S]
                [--no-shared] [--no-tidal] [--no-pee-in-stalls] [--seed N]
                [--profile quick|default|high|demo] [--jobs N] [--lang en|zh] [--json] [--quiet]
toilet presets  [--lang en|zh] [--json]
toilet compare  [与 optimize 相同的场景参数]             # 固定男女 vs 共用 vs 潮汐 vs 两者
toilet day      [同上] [--layout "U2 M2 W5 S1 T1"]       # 回放连续的一天
```

- `optimize`（别名 `opt`）是主命令。`--budget` 是面积（尿兜位）；`--rate` 和 `--female-share` 会一次性覆盖所有时段的数值。`--json` 输出完整解，包括每个决赛布局的分时段统计。
- `compare` 对同一栋楼求解四次——固定男女、只允许共用、只允许潮汐、两者都允许——一眼看出各种灵活性值多少：

  ```text
    策略                 最优布局                     男等待       女等待      等待总和       人均
    固定男女             U3 M2 W7                        14 s         9 s    7.38 h        11 s
    仅共用               U2 M2 W6 S1                      5 s        13 s    6.31 h         9 s
    仅潮汐               U3 M2 W7                        14 s         9 s    7.38 h        11 s
    共用 + 潮汐          U2 M2 W5 S1 T1                   5 s        13 s    6.31 h         9 s
  ```

- `day` 把时段首尾相接回放，报告每个时段的队列峰值和最长等待；默认回放推荐布局，也可以用 `--layout` 指定一个。
- `--jobs 0` 会在粗仿真阶段启用多进程。结果与单进程完全一致，所以默认是顺序执行，兼容性最好。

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

`solve()` 接受 `progress` 回调，会收到 `{"stage": "screen" | "rough" | "simulate", "done": n, "total": n}` 字典；`solution.to_dict()` 可序列化成 JSON（`Infinity` 变成 `null`）。场景对象可以通过 `Scenario.to_dict()` / `Scenario.from_dict()` 往返。

## 浏览器演示

`demo/index.html` 由 `scripts/build_demo.py` 从 `demo/src/` 生成。它内嵌了：

- **直接来自 Python 包的预设和演示预算**，所以网页和命令行不会各自漂移；
- **`engine.js`**，模型和求解器到 JavaScript 的逐行移植，连随机数生成器都一样。同一种子下它给出的推荐布局与 Python 相同——`tests/test_parity_js.py` 在若干「预设 × 预算」组合上校验这一点；
- 界面：场景预设的快捷片、上面七个旋钮的设置面板（一个**女性占比**滑块，同时显示男女百分比和每天的人数；也能按时段分别设置人流比例；外加「高级」一栏）、吸顶的结果导航（推荐 · 回放 · 取舍 · 排名 · 对比）与「复制当前配置链接」按钮、画成一排门牌的推荐布局、一段大白话的「**这个布局在做什么**」（客流男女比例、尿兜占多少面积、共用和潮汐隔间各自在干什么）、一天的回放（按播放或拖时间轴；可跳到最挤时刻；门锁变红、潮汐隔间换门牌、三条队慢慢变长；点任意设施有提示）、「隔间还是尿兜」取舍图、可点击行的候选排名表（带与最佳的差距）、以及一键对比四种策略并给出一句结论。

全部在浏览器里运行，什么也不会发出去。页面会记住你选的语言。

## 玩一玩能发现什么

沙盒能让你看到的几件事：

- **尿兜是便宜座位。** 一个尿兜给男性服务约 40 秒，只占一个隔间三分之一的面积，所以男性占多数时（体育馆）求解器会把墙排满尿兜；女性占多数时又把它们拆掉。
- **在购物中心里，共用隔间大约值 15%**（7.4 → 6.3 人·时 / 天）：一个共用隔间服务两条队里等得更久的人，能吸收晚高峰，又不会在下午闲着。
- **潮汐隔间在客流翻转时发光**——体育馆的一天里女性占比从上午的 45% 变成演唱会时的 80%，于是大部分隔间变成潮汐的——客流不翻转时则一文不值（购物中心的潮汐隔间全天都划给女性）。
- **十五分钟的中场休息胜过一小时的精心规划**：体育场的问题是一次瞬时爆发，60 个位怎么分都压不住女队的队列。
- **面积有一条「膝盖」。** 取舍图用对数刻度，因为每多一个隔间，等待大约降一个数量级，直到曲线变平；过了那个拐点，再加面积几乎什么也换不来。

## 如果这个项目对你有用

- ★ **给仓库点个 Star**，我会继续做更多这种排队论小玩具。
- 有算错的场景、或者想要的新旋钮（比如清洁停用时间、无障碍隔间、儿童高度尿兜），欢迎开 issue。
- 在线页面由 GitHub Pages 从 `main` 分支提供；根目录的 `index.html` 会跳到 `demo/index.html`。

## 项目结构

```text
src/toilet_research/
  rng.py        mulberry32、到达流生成、对数正态 / 指数抽样
  config.py     Scenario（service、demand、space、policies、objective）、Layout、SimBudget
  analytic.py   Erlang-C 加有限时段修正；快速估算器 Estimator
  simulate.py   离散事件引擎；单时段与整日回放；记录
  optimize.py   枚举、筛选、漏斗、Solution、compare_policies
  presets.py    内置场景
  cli.py        `toilet` 命令
demo/
  index.html    生成的单文件演示（打开这个）
  src/          style.css、body.html、i18n.js、engine.js、app.js
index.html      跳到 demo/index.html（GitHub Pages 根入口）
scripts/build_demo.py
scripts/benchmark.py   算法说明实测表用的基准脚本
tests/          单元测试、与精确递推对照的排队论校验、JS 一致性
docs/algorithm.md, docs/algorithm.zh-CN.md   最优化算法说明
docs/demo.png, docs/demo-en.png  README 用的截图
```

## 开发

```bash
uv sync                                   # 带开发依赖的环境
uv run pytest                             # 约 100 个测试，一分钟内跑完
uv run ruff check src tests scripts       # 代码检查
uv run python scripts/build_demo.py       # 改完 demo/src 后重新生成 demo/index.html
```

测试会拿 M/M/1 和多服务台的精确递推校验引擎、拿暴力计算校验 Erlang-C、拿仿真校验有限时段修正、校验 Python 与 JavaScript 给出的解字典在 1e-6 内一致，并校验仓库里的 `demo/index.html` 是最新的（CI 里跑的是 `scripts/build_demo.py --check`）。

## 许可

MIT——见 [LICENSE](LICENSE)。
