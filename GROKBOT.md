# grokBot 研究任务书 · GML2-Q-OSS v0.3.0

目标是用你自己的模型逐帧观察陌生行情，自主提出可证伪的猜想。让程序按已冻结的规则验证。只有通过初筛的卡才能调用模型构造因子，冻结后再用独立日期检验。每轮结束保存所有结果，换一批未使用日期继续。研究全程不交易。

## 1　先验证安装

从仓库根目录运行，使用 Python 3.11 以上版本及支持硬链接的文件系统。数据、密钥、模型记录和报告都放在仓库外。以下相对路径可整体替换为自己的私有目录。

```sh
python -m unittest discover -s tests -v
python -m gmlq.observe demo --out ../private/check
python -m gmlq.observe verify --out ../private/check
python -m gmlq.observe sample --out ../private/mock
```

前两条研究命令应得到相同的摘要，73 个模拟请求，第一轮 HOLDOUT_PASS，第二轮 FAIL。这是构造的正反两例。最后一条生成 10 个合成日期，供自有模型联调。新建目录只执行一次。Parquet 适配器的测试还需 NumPy 和 PyArrow。

## 2　选择一种方式接自己的模型

**直接调用**　若有兼容 Chat Completions 的服务，在私有环境注入 GML_CHAT_URL、GML_MODEL、GML_CHAT_KEY。前者为含 /chat/completions 的完整端点。仅使用已获授权的服务及调用预算。详见 [接口约定](docs/PEER.zh-CN.md)。

```sh
python -m gmlq.observe run --peer chat --input ../private/mock --out ../private/connect --rounds 1 --limit 39
python -m gmlq.observe verify --input ../private/mock --out ../private/connect
```

自有模型对合成帧可以没有发现。联调只检查格式、完整性和重放，不强求通过率。

**原生模型**　没有 HTTP 接口时，选择文件交接。分别启动 observe 和 mine 两个角色的回复进程，再启动控制器。每个回复进程只应看到自己的角色子目录。下例的 own_model 由你绑定到自己的推理函数。每次使用新上下文，以 request["instruction"] 为任务，其余字段作为数据，返回解析后的单个 Python 字典。若运行环境能直接处理文件，也可按接口约定逐条原子回复。

```python
from gmlq.observe.worker import serve

# 分别在两个独立进程中执行对应的一行。own_model(role, request) -> dict
serve("../private/box01", "observe", own_model, limit=36, idle_seconds=3600)
# 另一进程
serve("../private/box01", "mine", own_model, limit=3, idle_seconds=3600)
```

```sh
python -m gmlq.observe run --peer mailbox --mailbox ../private/box01 --input ../private/mock --out ../private/native --rounds 1 --limit 39
python -m gmlq.observe verify --input ../private/mock --out ../private/native
```

一个邮箱只运行一个控制器。控制器结束后可以关闭等待中的回复进程。不要把全日文件、结果目录、密钥或其他工具交给观察员。目录约定本身不提供进程隔离。模型不可用时报告阻塞，禁止用模拟程序代答。

## 3　按批准的计划循环

接入本地授权的行情快照、逐笔成交和逐笔委托。按 [输入说明](docs/FEED.zh-CN.md) 制作私有清单。已有同格式的逐日匿名文件可跳过转换。不要下载未知数据或混入合成日期。先核对可用日、已用日清单、数据权限与模型预算，隔离日须报告原因。

```sh
python -m pip install numpy pyarrow
python -m gmlq.observe.feed --config ../private/manifest.json --out ../private/frames
```

以下示例用 10 个合格的新交易日连续做 2 轮，每轮 1 天观察、2 天验证、2 天留出。采用原生模型时把 --peer chat 替换为 --peer mailbox --mailbox ../private/box02，并给两个角色配置本批上限 864 和 48。使用新邮箱、新目录和充足的等待时间。

```sh
python -m gmlq.observe run --peer chat --input ../private/frames --out ../private/batch01 --rounds 2 --discovery 1 --validation 2 --holdout 2 --segment 54 --min-pairs 5 --min-days 2 --limit 912
python -m gmlq.observe verify --input ../private/frames --out ../private/batch01
```

- 每天 432 帧，每段 54 帧，段末冻结 0 至 3 张卡。两轮最多 912 个成功请求位置。限制按位置计算，服务超时重试可能额外计费，另设平台预算。不允许无限重试。
- 同一批按日期递增分成互不重叠的窗口，先排除不合格日。不同批次需自行核对旧报告，避免跨批复用。断点恢复时原样重跑命令，程序核对清单和已有回执。新实验换新目录。输入或计划改变后不得在原目录重算。
- 观察不提供预设因子名、收益标签或未来信息。每步只发当前帧、可用前帧和过去的笔记或猜想。段末可见本段此前笔记。新一轮不回灌旧试验的表现。不要授予模型读取源文件的权限。
- 按 [验证口径](docs/VALIDATION-DSL.zh-CN.md) 生成规则。自然语言必须与规则、窗口一致。跨标的广度、超出窗口的期限或其他暂不能表达的猜想保留原文并填 rule=null。不要强行简化。程序只验证规则语法和数据结果，语义一致性仍需复核。
- NEEDS_SPEC 待定义。INSUFFICIENT 样本不足。FAIL 未通过。以上均跳过挖掘。通过初筛后允许选择放弃或冻结一个二值事件指示因子，最多加入三个对两组同时生效的过滤条件。禁止执行模型返回的代码。再用留出日期给出 HOLDOUT_PASS、HOLDOUT_FAIL 或 HOLDOUT_INSUFFICIENT。禁止按留出结果改规则重测。

## 4　每批交付

保留 manifest.json、q*.json、每轮的 frozen、selection、result 文件和 report.json。verify 应在无模型调用的情况下重放成功。汇报数据范围及隔离原因、模型和代码版本、请求数、弃权段数、全部卡及各状态数量、配对日与配对量、逐日差值和反例，附失败与未完成记录。回执摘要只能核对记录一致性，无法认证模型身份。

这些门槛只用于工程试跑和探索性初筛。逐日差值取配对层命中率差，不能当作收益。考察几天内衰减时，事前延长验证与留出期，固定同一条规则，按距登记日的交易日龄报告样本量和差值，同时保留缺样和未观察完的日期。另列验证、挖掘和交付的等待时间。不要把改过的因子与旧猜想的差异解释为衰减。既有 gmlq.research 模块可单独做合成延迟实验。
