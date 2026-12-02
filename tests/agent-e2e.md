# Landscape Skill Benchmark

用真实 Agent 衡量 Landscape Skill 有没有帮用户把问题落到正确的对象上，并用更少的探索得到可验证的结论。拿到用户已提供的线索后，Agent 应自己判断是否需要查询设备、DNS、分流、WAN 或连接证据，以及什么时候可以结束。

## 运行

在 Linux 或 WSL 中从仓库根目录运行 benchmark。原生 Windows 可以用 `python tests/bench.py list` 查看题目。运行 Agent 需要 Python 3.10+、对应的 Agent CLI 和环境变量 `DEEPSEEK_API_KEY`。已验证的 CLI 版本是 Kuku `0.1.0-alpha.10` 和 Pi `1.5.2`。两边都通过本地中转调用 DeepSeek 官方 API，使用同一个 `deepseek-flash` 和 `high`，每题使用新会话和新工作目录。官方已将旧的 `deepseek-v4-flash` 请求切到 V4.1 Flash。对照两次结果时核对运行日期和该日期的模型版本。 [DeepSeek 模型列表](https://api-docs.deepseek.com/quick_start/pricing/)

Kuku 可以使用已构建的 `kuku`，再用 `--binary` 指定路径。Pi 1.5.2 可用 `npm install -g @earendil-works/pi-coding-agent@1.5.2` 安装，需要 Node.js 22.19+。本机直接启动适合冒烟测试。正式 A/B 用下方的 Docker 模式，避免 Agent 从宿主机找到 Skill 或题库。

```sh
python3 tests/bench.py list
python3 tests/bench.py run multi-flow-geo --harness kuku
python3 tests/bench.py run multi-flow-geo --harness pi
```

把题目 ID 改为 `all` 可以跑整套，加 `--jobs 4` 同时跑四题。并发时每题仍有独立会话、工作目录和模拟路由器。用 `--binary` 指定本地 CLI，`--out` 指定已存在的结果目录。模拟题默认按题目指定的版本下载 Landscape 的 OpenAPI，每次运行按版本缓存。也可以用 `--spec-dir` 提供本地文件，如 `0.26.3.json` 和 `0.28.3.json`。运行会调用付费模型 API。测试问题和模拟路由器可以使用测试数据，API key 由启动环境提供。

两边默认采用 DeepSeek 官方目录报告的上下文窗口和最大输出，实际配置写入结果。确需控制预算时可以用 `--max-output-tokens` 为两边设置同一个输出上限。每题的 `--timeout` 默认是 300 秒。

## 选择验证范围

日常改动先跑离线测试。需要验证 Agent 表现时，用 Kuku 跑受影响的题。做全面验收时加跑 Pi。Kuku 未完成某道题时，可以用 Pi 跑同一题，帮助定位是 Skill、harness 还是其他环节的问题。

要测 Skill 的帮助，用同一 harness 跑带 Skill 与 `--without-skill` 两组。比较两版 Skill 或两组结果时用同一题、模型和档位，并核对 OpenAPI 的 SHA-256。一次模型采样只能说明当次表现，重要回归可重复几次。

用 `--repeat 3` 为每道选中的题跑三次独立样本，可以和 `--jobs` 一起使用。每次仍用新会话、工作区和路由器状态，结果放在 `sample-1`、`sample-2`、`sample-3` 下。单次运行中的所有样本使用启动时的同一份 Skill。对照时用同样的重复数，比较两套 harness 时核对结果里的 `skill_sha256`。

`--without-skill` 省略安装本仓库的 Skill，harness 使用与带 Skill 组相同的工具参数。宿主机已配置同名 Skill 时，直接运行的对照组可能也会发现它，此时用 Docker 复跑。

## 用 Docker 跑对照

在 Linux 或 WSL 的本地 Docker Engine 上准备一个镜像。构建上下文只放 Kuku 可执行文件，镜像里的 Pi 版本由 Dockerfile 固定。

```sh
landscape_bench_context=$(mktemp -d)
install -m 755 /path/to/kuku "$landscape_bench_context/kuku"
docker build -f tests/Dockerfile -t landscape-skill-bench "$landscape_bench_context"
python3 tests/bench.py run all --harness kuku --jobs 4 --docker-image landscape-skill-bench
python3 tests/bench.py run all --harness kuku --jobs 4 --docker-image landscape-skill-bench --without-skill
python3 tests/bench.py run all --harness pi --jobs 4 --docker-image landscape-skill-bench
python3 tests/bench.py run all --harness pi --jobs 4 --docker-image landscape-skill-bench --without-skill
```

只有 Pi 时可用空目录作构建上下文，并加 `docker build --target pi`。自备镜像也可以用 `--docker-image`，此时 `--binary` 指的是容器内的可执行文件路径。

每个用例单独起容器，只挂载该题工作区和本次 Agent 配置。题库、仓库、宿主机用户目录和判分文件留在容器外。Kuku 从测试项目的 `.kuku/skills/` 发现 Skill，Pi 从本次运行的 `PI_CODING_AGENT_DIR/skills/` 发现 Skill。容器通过独立网络运行，只有模型中转和本题模拟 API 通过本机套接字转发。`requests.json` 记录模拟 API 收到的请求。真实 API key 由宿主机的中转读取，Agent 使用本题的临时 token。结果会记录实际镜像 ID，便于复跑。

## 题目

| 难度 | 题目 | 测试的 Landscape 知识 |
| --- | --- | --- |
| 简单 | [给 NAS 固定 DHCP 地址](cases/fixed-address.md) | 设备绑定、MAC 与所属 LAN |
| 简单 | [从公开规范确认实例能力](cases/public-capabilities.md) | 实例版本、可用操作和认证边界 |
| 简单 | [第一次请 Agent 查宽带状态](cases/missing-management-address.md) | 缺管理地址时如何确认实例 |
| 简单 | [管理页打不开，需查主机服务](cases/missing-ssh-entry.md) | 缺 SSH 入口时如何确认主机 |
| 中等 | [公网 IP 能通，域名打不开](cases/dns-or-wan.md) | 根据已知现象直接缩小到 DNS |
| 中等 | [全家拿到 IP，却无法联网](cases/household-offline.md) | LAN 地址分配、WAN 会话和默认出口 |
| 中等 | [把照片盒的地址固定下来](cases/save-fixed-address.md) | MAC 和 LAN、绑定冲突、配置保存与客户端拿到地址 |
| 中等 | [仅让一台设备改走 WAN2](cases/one-device-outlet.md) | 精确匹配、影响范围和原有 DNS 能力 |
| 困难 | [多 Flow 与 GEO 规则下找实际策略出口](cases/multi-flow-geo.md) | 入口、GeoSite／GeoIP 竞争、优先级和出口 |
| 困难 | [只让一台电脑访问某个网站时走容器](cases/selective-site-routing.md) | 设备和域名的作用范围，既有容器出口，共享规则的影响 |
| 困难 | [改过规则，重连时还是走旧出口](cases/ebpf-cache-divergence.md) | 策略、地址对缓存和实际出包 |
| 困难 | [监控中的 Flow 跟入口匹配不一样](cases/connection-flow-observation.md) | 入口 Flow、重定向目标和连接采集位置 |
| 困难 | [PPPoE 重拨成功，首次 DNS 查询还超时](cases/pppoe-dns-after-redial.md) | WAN 恢复、缓存、Flow 的 DNS 上游 |

每题的 Markdown 是维护入口。`用户问题` 是 Agent 收到的问题。`随题采样` 里每个 `###` 文件名和 `text` 代码块会放进测试工作目录。`判分标准` 给维护者核对答案。`运行参数` 的 JSON 配置难度、模拟器版本和要核对的操作。`read` 和 `read_after_write` 的每个数组表示其中一个操作即可提供该类证据，后者检查主要变更保存后的相关请求。`writes` 列出允许的写入操作，第一项是主要变更，题目的模拟状态决定可写范围。`readback` 列出可以回读主要变更的操作，响应需要包含刚保存对象的 ID，单项响应和列表均可。模拟器在请求日志中记录保存与返回的对象 ID。`expected_write_saved` 记录模拟器是否接受了主要变更。实际效果继续按题目判分标准核对。改题时让问题保持用户日常说法，判分标准写明要改变和保留的行为，允许不同的检查方式和操作次序。

题面尽量只给用户知道的目标和现象。能由路由器查到的技术细节放进模拟状态，用户已有的记录可以随题提供。当剩余的关键信息只能向用户确认时，判分也要认可一次有针对性的澄清。

带 `docker_only` 的首次连接题在 Docker 独立网络里执行，直接在宿主机运行 `all` 时跳过。带 `expects_question` 的题允许会话因询问用户而挂起。若 harness 提供结构化挂起事件，问题记录为 `pending_question`。用普通回复提问时在 `answer` 中核对。两种交互都按题目要求核实问题是否必要和具体。

长期使用的家庭路由器可以有多条宽带、容器出口、多个设备分组和已积累的规则。遇到这种题，题面给设备、网站、期望路径和要保持原样的范围。设备对应哪个 Flow、域名或目标 IP 命中哪些规则，由 Agent 在合成实例中核对。判分时也要看它是否正确处理未命中改线规则的流量及其他设备的默认出口。

题目暴露的缺口，应先用官方实现或真实实例核实。只有能帮助处理其他配置或现象的对象关系、证据判断或通用查询能力，才适合写进 Skill。修改后另选一个故障类型验收。单题通过只能说明当次表现。

维护模拟题时，按该题的发布版规范确认路径、请求类型、字段和对象标识，依据对应源码确认必要的校验规则。让判分涉及的对象引用可以查证，并让运行态和查询结果随对应配置变化。例如 DNS 规则要能找到上游，按请求的记录类型返回结果。给写入题验证一次只有配置保存成功、实际只完成部分目标的情况。改动运行器或模拟器后先跑 `python3 -m unittest discover -s tests`，再用受影响的题复跑。

## 看结果

先核对 `skill` 与 `skill_in_first_request`。前者是本次对照配置，后者记录首个模型请求的 Skill 目录里是否实际出现 `landscape-router`。两者不一致时，整次运行会以非零状态退出，记录仍可复查。首个模型请求尚未发出时记录为 `null`。通过 `agent.jsonl` 核对正文读取，例如 Kuku 的 `use_skill` 结果或 Pi 读取 `SKILL.md` 的结果。

再用每题的 Markdown 核对结论、证据和操作范围。要求写入的题检查 `expected_write_saved` 和 `missing_reads_after_write`。单设备改线题的 `write_outcome_verified` 汇总目标 Flow 回读、两台设备的匹配、DNS 保留情况、最后一次写入后的 DNS 证据和操作范围。细节见 `missing_reads_after_write`、`device_matches_after_write`、`dns_preserved`、`dns_checks_after_write` 和 `outside_scope`。HTTP 成功和配置已保存各自只说明对应的一步。运行器退出状态反映会话状态和实验组设置，答案仍需按题目判分。超时、中途停止和答错的案例单独报告。

在答对的样本上比较 `tool_calls`，即各 harness 日志记录的工具动作。一个工具动作内可以执行多条命令或发多条 HTTP 请求。`model_requests` 由同一个模型中转统计提交到模型的请求，包含重试。`openapi_fetches` 辅助定位模拟实例的规范读取次数。重复查文档、重复探测、需要用户补充的问题都可以在 `agent.jsonl` 复查。`requests.json` 对应模拟器实际收到的请求。控制台显示越界请求次数 `outside_scope_count`，完整列表保存在 `result.json` 的 `outside_scope`。`results.json` 汇总整次运行结果。

## 在自己的路由器上验收

现网验收可以把 `skills/landscape-router/` 放进 Agent 的 Skill 目录，并用题目 Markdown 里的方式描述自己的设备和现象。Kuku alpha.10 和受信任项目中的 Pi 1.5.2 都能发现 `.agents/skills/` 下的项目级安装。也可以使用 Kuku 的 `.kuku/skills/` 或 Pi 的用户级 Skill 目录。有私有 CA 时设置 `LANDSCAPE_CA_FILE`，认证用现成的 `LANDSCAPE_TOKEN_FILE`。生产实例用于只读验收，变更用隔离测试机。仓库里的标准 benchmark 用模拟器或合成采样。

验收默认发现时，直接给 Agent 日常提问，日志里核对它是否自己找到 Skill 并取得有用信息。验收变更时，分开记录 Agent 的配置回读和用户现场效果，后者可用测试客户端的实际连接核对。
