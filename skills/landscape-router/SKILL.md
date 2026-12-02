---
name: landscape-router
description: 管理和排查 Landscape Router。用户提到 Landscape 或正在操作 Landscape 实例，想让设备上网、固定 IP、配置 DNS 或分流、设置端口转发，或需要查 API、安装和定位源码时使用。
---

# Landscape Router

- **问怎么做**，用用户习惯的说法解释设置入口、前提和怎么检查生效。首次部署看 [部署和主机维护](references/advanced.md#部署和主机维护)。
- **请你看看**，先用已给的现场证据定位范围，只读查询能区分剩余原因的状态。考虑症状影响一台设备、一个网段，还是全家。已有证据能回答时直接作答。如果还有关键前提，只追会改变结论的一项。
- **请你改好**，先确认要改变和保留的行为。查目标对象、直接依赖和共享范围，在授权内做最小变更。以本次写入后的证据验收目标和受影响的对照。结果里交代验证到配置保存、运行态命中或实际客户端可用的哪一步。

## 连接和取证

- **管理 API**使用用户给的完整管理 URL，通过 `LANDSCAPE_URL` 或 `--url` 指定，包含协议、端口和可选路径前缀。用户已提供可用的 SSH 入口时，可以从该主机核对实际管理监听并查询。还缺入口时问「你平时在浏览器用什么地址打开 Landscape？」等用户确认再连接。
- **认证**在查询需要登录时复用 `LANDSCAPE_TOKEN_FILE` 或 `--token-file` 指定的会话。确认入口后，缺会话再问用户已有会话文件的路径。私有 CA 或自签证书可用 `LANDSCAPE_CA_FILE` 或 `--ca`，使用证书覆盖的管理地址。凭据留在原主机。[登录、证书和手工调用](references/transport.md)
- **主机排查**使用已授权的本机终端或普通 SSH。还缺主机入口时问 SSH 别名或 `user@host`，自定义端口按需给出。从主机用 `ss -ltn`、`ps -eo pid,comm` 查监听和进程，再按实际安装方式查服务和近期日志。从当前环境无法连接时给用户可执行的只读检查。

随包 CLI 支持 Python 3.8+ 或 Node.js 18.3+，也可用 curl 或 wget。把示例中的 `<Skill 目录>` 换成已加载的 `SKILL.md` 所在目录的绝对路径。Windows 上可用 `python`。用户只想确认版本和功能时，用 `info` 和 `search` 匿名读取实例的 `/api/docs`。用 `describe --request-only` 看操作声明和继承的认证要求。用户要看现网状态时再查实际数据。版本号用于对照发布版和源码。

```sh
python3 "<Skill 目录>/scripts/landscape-api.py" inspect dns wan
node "<Skill 目录>/scripts/landscape-api.mjs" search 'LAN Devices' 'DNS Service' 'WAN Link'
python3 "<Skill 目录>/scripts/landscape-api.py" describe trace_flow_match trace_verdict --request-only
```

- `inspect lan --match TEXT` 筛选设备并显示绑定 ID。`inspect dns` 汇总服务、上游和可用的 Flow 状态。`inspect wan` 显示会话和默认路由，可用 WAN Link ID 对照。需要多类状态时，在同一次 `inspect` 传入对应主题。`--match` 只筛选 LAN 设备。
- `search` 一次传入几类相关关键词。路径和操作名足够使用时直接用。有字段问题时用同一次 `describe OPERATION_ID ... --request-only` 查相关请求。多步查询同一实例时，把 `spec` 的 UTF-8 输出保存到本机文件，后面的命令用 `--spec FILE`。
- `call OPERATION_ID` 支持 `--path KEY=VALUE`、`--query KEY=VALUE`，可重复。JSON 用 `--json` 或 `--body FILE`。含凭据的响应保存在本机新文件，用 `--output FILE`。也可从实例或该版本的 [Landscape Release](https://github.com/ThisSeanZhang/landscape/releases) 取得规范。特殊请求见 [API 连接与特殊请求](references/transport.md)。[定位源码](references/advanced.md#定位源码)

## 用户的说法和产品功能

| 用户怎么说 | 先看什么 |
| --- | --- |
| 网口、内网口、外网口 | 网卡（Interface）和 LAN／WAN 区域。LAN 可以用网桥聚合多个口，WAN Link 描述线路和接入方式，可能用 VLAN 或 PPPoE。 |
| 连上 Wi-Fi 但没网，电脑拿不到地址 | Wi-Fi 连通后才有 DHCP 地址、网关和 DNS。核对客户端 IP 和租约。终端能到管理页且全网外网不通时，查 WAN 会话和默认出口。只有一台设备出问题时对照正常设备。 |
| 给 NAS 固定 IP | 「设备管理」的设备绑定（Enrolled Devices）把网口 MAC 和固定地址关联到所属 LAN/DHCP。设备列表（LAN Devices）记录观察到的情况，`entry_id` 标识观察记录，`device_id` 引用设备绑定。现用地址以客户端为准。 |
| 续约、拨号、第二条宽带 | 看 WAN Link 的接入方式、会话、获得的地址、默认路由和健康状态。具体连接经过哪条线路，要有该连接的出口证据。 |
| 目标 IP 能访问，域名打不开 | 先核对客户端实际用的 DNS 和这个域名的答复。终端使用 Landscape DNS 时，再看所在 Flow 的规则、选中的上游和运行态。已有解析结果时继续查该目标地址的路由、过滤和服务。 |
| 流、分流、让设备走容器或某条宽带 | Flow 由 `flow_id` 关联入口匹配、DNS/目的 IP 规则与出口。一条连接可以经过这些判定。Docker 容器存活、登记为出口、收到实际请求各需要证据。[容器出口](references/advanced.md#容器出口) |
| 家里服务从外网打不开 | 静态 NAT 映射、WAN 入站、防火墙和服务监听。用独立外网从实际地址和协议测试，分别检查公网到 WAN、WAN 到 LAN 和回程。通过域名或路径访问 Web 服务时看 [域名、Gateway 和证书](references/gateway.md)。 |
| IPv4 正常，IPv6 不通 | 分开查 WAN 前缀委派（PD）、LAN 的 RA／DHCPv6 和客户端实际地址及默认路由。[IPv6 前缀与地址分配](references/ipv6.md) |

## 一次访问的判定

1. 终端的源地址、MAC 或设备绑定决定入口 Flow，IPv4 和 IPv6 可各自匹配。近期版本默认 Flow ID 为 `0`，API 的不同参数可能要求配置 UUID 或数字 `flow_id`。
2. 域名访问先解析。DNS 规则选上游，也可能给解析出的地址写入选路标记。客户端可能绕过 Landscape DNS，也可能从 A、AAAA 中选一个地址。诊断解析提供候选值，用实际连接确定本次目的地址。
3. DNS 或目标 IP 规则能把连接交给另一个 Flow，普通流量沿用当前 Flow 的出口。标记按 Flow 和目标地址参与判定。同一 Flow 内几处服务共用地址时，检查改动有没有影响它们。复杂分流、GEO、路由缓存和连接指标见 [分流和实际出口排查](references/advanced.md#分流和实际出口排查)。
4. 出口运行中还需要验证防火墙、NAT、远端服务和回程。WAN 地址与外部观察到的地址不同时，检查上游地址转换和外部请求实际有没有到 WAN。用同一终端、目标、地址族和连接串起证据。

## 日常配置和验收

DHCP 网段、DNS 上游和 Flow 可以给多台设备共用。确认共享范围和直接依赖，再更新当前实例规范要求的对象。提交完整配置时保留无关字段和更新标识。结果未知时先回读再决定是否重试。目标有歧义、需扩大范围或可能切断管理连接时，先确认范围。

| 目标 | 变更前后要核对什么 |
| --- | --- |
| 固定设备地址 | 核对网段、动态池和占用。近期版本的 IP 校验核对网段，已有绑定和租约提供占用信息。改地址时检查分流或端口映射是否还引用旧地址。回读绑定，续租后看终端实得地址。用名字访问时也核对 LAN DNS。 |
| 调整 DNS | 客户端 DNS 来自 DHCPv4、RA 或 DHCPv6，使用 Landscape DNS 时查 Flow 规则和上游。改后从实际客户端查询相应域名，若结果参与选路，再查解析地址的路径。 |
| 只给指定设备换出口 | 核对设备身份和重叠匹配，查看新旧 Flow 的 DNS、目标 IP 规则和出口。在 v0.28.3，新 Flow 需单独配置 DNS，可在绑定设备前铺好直接依赖。改后分别看目标与对照设备的命中与 DNS，能从终端测试时再用新连接确认出口。 |
| 只让一台设备的某个网站走容器 | 核对域名实际解析地址，以及其他服务是否共用。优先调整这台设备自己的策略。用新连接对照相同设备的其他网站和另一台设备。 |
| 从外网访问家里的服务 | 将外部协议、端口和地址族对应到内部服务，检查改动作用的 WAN、防火墙及上游 NAT。回读规则和服务监听，从独立外网验证连接。 |

缺接口或无权限时，说明当前证据支持的范围，为剩余结论找替代证据。使用当前版本的界面和 OpenAPI。[Landscape 中文文档](https://landscape.whileaway.dev/zh/)
