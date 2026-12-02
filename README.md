# Landscape Router Skill

**用日常说法，让 Agent 帮你查询、配置和排查 Landscape。**

[Landscape 主仓库](https://github.com/ThisSeanZhang/landscape) · [官方中文文档](https://landscape.whileaway.dev/zh/) · [Agent Bench](tests/agent-e2e.md)

这个 Skill 面向已经部署 Landscape 的用户，也供开发者查 API 和定位源码。它让 Agent 沿设备、地址、DNS 和出口之间的关系找到当前缺的证据。

## 第一次使用

发布后可安装到当前用户的 Skill 目录。

```sh
npx skills add landscape-router/landscape-skills --skill landscape-router -g
```

手动安装时，把整个 `skills/landscape-router/` 目录复制到所用 Agent 的 Skill 目录。

安装后可以直接问「家里连上 Wi-Fi 但上不了网，帮我看看」「给 NAS 固定个地址」或「管理页面打不开，能从主机上帮我看一下吗？」

| 用到哪里 | 可以提供什么 |
| --- | --- |
| 查询实例版本、接口和现网状态 | 平时在浏览器里打开的完整管理地址。缺少时 Agent 会问。也可以在启动 Agent 前设置 `LANDSCAPE_URL`。 |
| 查询需要登录的信息或修改配置 | 对应实例已有的会话。可以把本机会话文件的路径告诉 Agent，或设置 `LANDSCAPE_TOKEN_FILE`。 |
| 管理页不可用，需要查主机服务 | 已经配置好的 SSH 别名或 `user@host`。如果从主机的本机终端操作，可以直接查。 |

随包 CLI 任选 Python 3.8+ 或 Node.js 18.3+，也可用 curl、wget。主机检查使用普通 SSH 或本机终端。[Skill 入口](skills/landscape-router/SKILL.md) · [API、会话与证书](skills/landscape-router/SKILL.md#连接和取证) · [进阶参考](skills/landscape-router/references/advanced.md)

## 在 Landscape 主仓使用

在 Landscape 源码目录执行项目级安装，便可让处理该代码库的 Agent 使用同一个 Skill。

```sh
npx skills add landscape-router/landscape-skills --skill landscape-router
```

项目级安装将 Skill 放到 `.agents/skills/`。如果 Agent 要求确认项目可信，按提示确认后使用。主仓维护者可以提交 `skills-lock.json`，让团队用 `npx skills install --frozen-lockfile` 恢复选定版本。排查已部署实例时以实例的 OpenAPI 和运行状态为准。定位源码时按版本或提交对照 Landscape 主仓。[Landscape 主仓库](https://github.com/ThisSeanZhang/landscape) · [项目级安装说明](https://github.com/vercel-labs/skills/blob/main/docs/commands.md)

## 维护和验收

- 从用户的说法出发写示例，比如「连上 Wi-Fi 但没网」「给 NAS 固定地址」「从外网访问家里」。解释各功能怎么配合，再引到界面和 API 的实际名称。
- 已部署实例以自己的 OpenAPI 和运行状态为准。维护时用当前正式版规范验证 CLI，按 Landscape 远端 `main` 和 `dev` 的实际提交核对示例。旧实例按操作验证能力。`lkit` 按自己的版本核对，供安装和主机维护时选用。
- 两个运行时对同一组请求与错误样例返回一致的结果。现网路由器用于只读验收，配置写入与首次部署使用隔离环境。

### 从哪里开始

| 改动 | 入口 | 验证重点 |
| --- | --- | --- |
| 补充产品知识 | [SKILL.md](skills/landscape-router/SKILL.md) | 经常一起用的内容放在入口，范围独立的低频内容按需引用。用实际界面、实例 API 或匹配源码确认，再用不同类型的问题验证。 |
| 修改 CLI | [Python](skills/landscape-router/scripts/landscape-api.py)、[Node.js](skills/landscape-router/scripts/landscape-api.mjs)、[API 说明](skills/landscape-router/SKILL.md#连接和取证) | 两个入口独立运行。一起核对请求、响应、退出状态、错误和凭据行为。只用各自的标准库。 |
| 新增或维护 benchmark | [题目与运行说明](tests/agent-e2e.md)、[运行器](tests/bench.py)、[模拟路由器](tests/mock_router.py) | Markdown 保存用户问题和判分依据。模拟响应以题目对应的发布版接口为准。用同一 harness 的两组评估 Skill，再用两个 harness 对照。 |

### 提交前怎么验证

```sh
python3 -m unittest discover -s tests
python3 tests/bench.py list
```

本地测试需要 Python 3.10+ 和 Node.js 22+，通过回环 HTTP 覆盖两套 CLI 和模拟器，不需要路由器或模型密钥。原生 Windows 用 `python` 执行上面两条命令，缺少 Unix 套接字服务时会跳过对应的转发测试。运行 Agent benchmark 用 Linux 或 WSL。可以在任意工作目录通过绝对路径调用随包 CLI。

更改产品行为说明时，记录验证所用的 Landscape 版本或提交。如果对应 `main` 和 `dev` 的行为不同，按分支或发布版说明差异。CLI 用实例提供的规范检查可用操作，版本号帮助定位对应源码。

更改 Skill 的工作方式或 benchmark 的启动参数时，用 [Docker 对照](tests/agent-e2e.md#用-docker-跑对照) 验证 Kuku 和 Pi 都实际看到了所配置的 Skill。验收先看结论、证据和操作范围，再看工具次数。PR 中注明使用的镜像、harness 版本和模型，区分模拟结果与真实设备验证。
