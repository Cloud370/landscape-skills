# Landscape Router Skill

安装后，Agent 可以帮你查询 Landscape 的运行状态、排查网络故障和调整配置。开发者也可以用它查 API 定义、定位对应版本的源码。

[Landscape 主仓库](https://github.com/ThisSeanZhang/landscape) · [官方中文文档](https://landscape.whileaway.dev/zh/)

## 安装

```sh
npx skills add landscape-router/landscape-skills
```

默认安装到当前项目。要在多个项目中使用，在命令末尾加 `-g`。手动安装时，把整个 `skills/landscape-router/` 目录复制到 Agent 的 Skill 目录。

## 开始使用

- 家里连得上 Wi-Fi，但上不了网，帮我看看。
- 给 NAS 固定个 IP 地址。
- 管理页面打不开，能从主机上帮我看看服务还在不在吗？

| 任务 | 可以提供的信息 |
| --- | --- |
| 查询版本、API 或运行状态 | 平时在浏览器里打开的完整管理地址。也可以提前设置 `LANDSCAPE_URL`。缺少地址时，Agent 会询问。 |
| 查询需要登录的信息或修改配置 | 本机已有的会话文件路径，也可以通过 `LANDSCAPE_TOKEN_FILE` 提供。 |
| 管理页面打不开，需要检查主机 | 已配置的 SSH 别名或 `user@host`。如果 Agent 就在主机上运行，可以查本机。 |

随包 CLI 任选 Python 3.10+ 或 Node.js 22+，也可用 curl、wget。主机检查使用普通 SSH 或本机终端。[Skill 入口](skills/landscape-router/SKILL.md) · [API、会话与证书](skills/landscape-router/SKILL.md#连接和取证) · [进阶参考](skills/landscape-router/references/advanced.md)

## 在 Landscape 主仓使用

在 Landscape 源码目录运行上面的安装命令，Skill 会安装到项目的 `.agents/skills/`。团队可以提交生成的 `skills-lock.json`，其他成员用 `npx skills install --frozen-lockfile` 恢复并校验锁定的内容。[skills CLI 命令说明](https://github.com/vercel-labs/skills/blob/main/docs/commands.md)

排查部署问题时以实例的 OpenAPI 和运行状态为准。需要查源码时，按部署版本或提交找到对应实现。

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

每次提交 PR 或更新 `main` 时，[CI](.github/workflows/ci.yml) 会检查 Skill 格式并运行离线测试。

```sh
python3 -m unittest discover -s tests
python3 tests/bench.py list
```

本地测试需要 Python 3.10+ 和 Node.js 22+，通过回环 HTTP 覆盖两套 CLI 和模拟器，不需要路由器或模型密钥。原生 Windows 用 `python` 执行上面两条命令，缺少 Unix 套接字服务时会跳过对应的转发测试。运行 Agent benchmark 用 Linux 或 WSL。可以在任意工作目录通过绝对路径调用随包 CLI。

更改产品行为说明时，记录验证所用的 Landscape 版本或提交。如果对应 `main` 和 `dev` 的行为不同，按分支或发布版说明差异。CLI 用实例提供的规范检查可用操作，版本号帮助定位对应源码。

更改 Skill 的工作方式或 benchmark 的启动参数时，用 [Docker 对照](tests/agent-e2e.md#用-docker-跑对照) 验证 Kuku 和 Pi 都实际看到了所配置的 Skill。验收先看结论、证据和操作范围，再看工具次数。PR 中注明使用的镜像、harness 版本和模型，区分模拟结果与真实设备验证。
