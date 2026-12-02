# Landscape Router Skill

给用 Agent 管理 Landscape 的用户。用平时说话的方式描述现象或目标，Agent 根据设备、地址、DNS 和出口的关系缩小范围，向当前实例查证。首版优先覆盖已部署实例的配置和排障，兼顾首次联网、查 API 和定位源码。

## 第一次使用

1. 发布后可用 `npx skills add landscape-router/landscape-skills --skill landscape-router -g` 安装。手动安装时复制整个 `skills/landscape-router/` 目录。Kuku 项目放到 `.kuku/skills/`，Pi 放到默认用户目录 `~/.pi/agent/skills/`，也可放到受信任项目的 `.agents/skills/`。
2. 在启动 Agent 的终端设置 `LANDSCAPE_URL`，填 HTTPS 证书覆盖的管理地址，例如 `https://landscape.local:6443`。使用自签证书或私有 CA 时，按说明取得证书并设置 `LANDSCAPE_CA_FILE`。可以先问「帮我看看这台 Landscape 是哪一版，能查哪些信息」，它可以匿名读取实例的公开规范。[连接与证书](skills/landscape-router/api/api.md#连接目标实例)
3. 要查现网状态，把已有会话文件的路径设为 `LANDSCAPE_TOKEN_FILE`，再问「家里连了哪些设备，宽带现在通不通？」需要建立会话时，可按 API 说明登录一次并保存会话，后续查询沿用同一文件。[API 使用说明](skills/landscape-router/api/api.md#认证和写入)

随包 CLI 任选 Python 3.10+ 或 Node.js 22+，在安装后的 Skill 目录运行。Agent 可按同样的方法查当前实例。[Skill 入口](skills/landscape-router/SKILL.md) · [CLI 示例](skills/landscape-router/api/api.md#查看状态或找接口)

## 维护和验收

- 从用户的说法出发写示例，比如「连上 Wi-Fi 但没网」「给 NAS 固定地址」「从外网访问家里」。解释各功能怎么配合，再引到界面和 API 的实际名称。
- 已部署实例以自己的 OpenAPI 和运行状态为准。维护时用当前正式版规范验证 CLI，按 Landscape 远端 `main` 和 `dev` 的实际提交核对示例。旧实例按操作验证能力。`lkit` 按自己的版本核对，供安装和主机维护时选用。
- 两个运行时对同一组请求与错误样例返回一致的结果。现网路由器用于只读验收，配置写入与首次部署使用隔离环境。
- 独立仓维护并发布 skill。Landscape 主仓可在验证重写版后提交 `skills-lock.json`，用 `npx skills install --frozen-lockfile` 恢复项目选定的一版。

### 从哪里开始

| 改动 | 入口 | 验证重点 |
| --- | --- | --- |
| 补充给 Agent 的产品知识 | [SKILL.md](skills/landscape-router/SKILL.md)、[功能关系](skills/landscape-router/concepts/network.md)、[操作指南](skills/landscape-router/guides/configure.md) | `SKILL.md` 负责发现和判断下一步。可跨场景复用的功能关系和操作细节放到对应文档。从实际界面、实例 API 或匹配源码确认，再用不同类型的问题验证。 |
| 修改 CLI | [Python](skills/landscape-router/scripts/landscape-api.py)、[Node.js](skills/landscape-router/scripts/landscape-api.mjs)、[API 说明](skills/landscape-router/api/api.md) | 两个入口独立运行。一起核对请求、响应、退出状态、错误和凭据行为。只用各自的标准库。 |
| 新增或维护 benchmark | [题目与运行说明](tests/agent-e2e.md)、[运行器](tests/bench.py)、[模拟路由器](tests/mock_router.py) | Markdown 保存用户问题和判分依据。模拟响应以题目对应的发布版接口为准。用同一 harness 的两组评估 Skill，再用两个 harness 对照。 |

### 提交前怎么验证

```sh
python3 -m unittest discover -s tests
python3 tests/bench.py list
```

本地测试需要 Python 3.10+ 和 Node.js 22+，通过回环 HTTP 覆盖两套 CLI 和模拟器，不需要路由器或模型密钥。确认各脚本可直接从安装后的 Skill 目录运行，文档中的相对链接也随包可用。

更改产品行为说明时，记录验证所用的 Landscape 版本或提交。如果对应 `main` 和 `dev` 的行为不同，按分支或发布版说明差异。CLI 用实例提供的规范检查可用操作，版本号帮助定位对应源码。

更改 Skill 的工作方式或 benchmark 的启动参数时，用 [Docker 对照](tests/agent-e2e.md#用-docker-跑对照) 验证 Kuku 和 Pi 都实际看到了所配置的 Skill。验收先看结论、证据和操作范围，再看工具次数。PR 中注明使用的镜像、harness 版本和模型，区分模拟结果与真实设备验证。
