---
name: landscape-router
description: 管理和排查 Landscape Router。用户提到 Landscape 或正在操作 Landscape 实例，需要查询功能和运行状态、排查故障、调整网络或服务配置，或需要部署、查 API 和定位源码时使用。
---

# Landscape Router

设备从 LAN 接入并取得网络参数，WAN Link 提供对外线路。LAN 发起的访问按来源匹配 Flow，再由 DNS 和目的地址规则参与选路，出口可以是 WAN 线路或登记的容器。外部访问内网服务时，从 WAN 入站查防火墙、静态映射或服务网关。配置描述预期行为，服务状态、监控和客户端实测帮助确认实际发生了什么。

- **问怎么做**，先按产品关系解释设置入口、前提和验收方法。结论依赖当前配置或运行状态时，再查已确认的实例。首次部署看 [部署和主机维护](references/advanced.md#部署和主机维护)。
- **请你看看**，先用已给的现场证据定位对象和影响范围，只读查询能区分剩余原因的状态。已有证据能回答时直接作答。如果还有关键前提，只追会改变结论的一项。
- **请你改好**，先确认要改变和保留的行为。查目标对象、直接依赖和共享范围，在授权内做最小变更。以本次写入后的证据验收目标和受影响的对照。结果里交代验证到配置保存、运行态命中或实际客户端可用的哪一步。

## 功能索引

按用户要查清或调整的对象找相关模块，再用当前实例的界面或 API 核对。

| 模块 | 配置归属和关键关系 | 界面和 API 标签 |
| --- | --- | --- |
| 接口与接入 | LAN 和 WAN 是接口的网络角色。网桥、VLAN 决定二层网络怎么连接和划分，Wi-Fi、DHCP 等接入服务按接口配置。 | 「系统概览」的接口拓扑，Wi-Fi 查看对应接口的「无线服务」。API 标签为 `Interfaces`、`WiFi` |
| 设备与地址 | DHCPv4 的网段和地址池配在 LAN 接口上。设备绑定可把固定 IPv4 地址和 MAC 关联到指定接口，实际地址查分配记录和客户端。IPv6 查 LAN 的前缀、RA／DHCPv6，使用委派前缀时再核对上游 PD。[IPv6 前缀与地址分配](references/ipv6.md) | 接口上的 DHCP 和 IPv6 服务、「设备管理」「IP 分配情况」「上游 PD 前缀」，`DHCPv4`、`LAN IPv6`、`IPv6 PD`、`Enrolled Devices`、`LAN Devices` |
| WAN 与路由 | WAN Link 关联底层接口与 PPPoE、DHCP 等接入方式。分开查会话、运行地址、健康状态和实际路由。判断某个连接走哪条线路时，把实际出接口与 WAN Link 对上。 | 「系统概览」的 WAN 接口、「网络状态」的路由表，`WAN Link`、`Route` |
| DNS | 先确认客户端实际用的 DNS 和解析结果。Landscape DNS 的规则按 Flow 配置，上游可以被多条规则引用。核对服务状态、命中的上游或重定向。解析结果也可能参与选路。 | 「分流策略」里的 DNS 规则、DNS 菜单里的上游与重定向，`DNS Service`、`DNS Rules`、`DNS Upstreams`、`DNS Redirects` |
| 分流与出口 | 流（Flow）用 `flow_id` 关联入口匹配、DNS／目的 IP 规则和出口。设备绑定可以被入口规则引用，实际命中取决于配置的匹配条件。GeoSite、GeoIP 是规则用到的数据。Docker 容器登记后可作为出口，核对容器运行、出口登记和实际流量。[分流和实际出口排查](references/advanced.md#分流和实际出口排查) | 「分流策略」「Geo 数据库」「Docker 管理」，`Flow Rules`、`Destination IP Rules`、`Geo Sites`、`Geo IPs`、`Docker` |
| 防火墙与 NAT | WAN 接口上的服务配合全局黑名单和静态映射。黑名单可引用 GeoIP。静态映射可绑定 WAN，按协议和端口关联本机、地址或设备绑定。核对地址族、服务监听和回程。 | WAN 接口上的服务、「防火墙与 NAT」，`Firewall Blacklists`、`Static NAT Mappings` |
| 域名、网关与证书 | DDNS 更新外部 DNS 记录。DDNS 和 ACME 的 DNS 验证可共用 DNS 服务商配置。证书可用于管理页或 Gateway，Gateway 按域名或路径选择后端。[Gateway 和证书](references/gateway.md) | 「域名与证书」「服务网关」，`DNS Provider Profiles`、`DDNS`、`Certificates`、`Gateway` |
| 监控分析 | 活跃连接、历史统计、网卡流量和 DNS 指标反映网络运行，自监控记录路由器自身的状态。按时间、终端和采集位置把记录与配置对应起来。 | 「监控分析」，`Metric`、`Self-Monitor` |
| 系统与部署 | 管理页、DNS、网关、时间和监控有全局设置。用系统信息、服务状态或主机日志核对运行情况。迁移时核对配置导出范围和目标机的网口。[部署和主机维护](references/advanced.md#部署和主机维护) | 「系统概览」「系统设置」，`System Info`、`System Config` |

功能没列在表里或名称对不上时，看实例当前的管理菜单。通过 API 探索时，用 `spec` 保存实例规范，从 `paths` 下的操作标签 `tags` 和路径前缀找到相关分组，再用同一次 `search --spec FILE` 查相关词。如果拿不到实例规范，可用对应发布版的文档、OpenAPI 或源码核对功能和配置结构。实例的运行情况用当前界面、API 或已授权主机上的服务状态和日志确认。

## 连接和取证

- **管理 API**用 `LANDSCAPE_URL` 或 `--url` 指定已确认的管理站点基址，包含协议、主机、所用端口和实际部署前缀。例如站点部署在 `https://router.example/manage` 时，即使浏览器在分流页 `https://router.example/manage/flow`，基址也是 `https://router.example/manage`。已提供 SSH 入口时，可以从该主机核对实际管理监听。需要查实例且入口不明时，问「你平时用什么地址打开 Landscape 首页？」等用户确认再连接。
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

## LAN 发起的访问如何选路

1. Flow 的入口规则可以匹配源 IP 或网段、MAC，也可以引用设备绑定 ID。IPv4 和 IPv6 可各自匹配。近期版本默认 Flow ID 为 `0`，API 的不同参数可能要求配置 UUID 或数字 `flow_id`。
2. 域名访问先解析。DNS 规则选上游，也可能给解析出的地址写入选路标记。客户端可能绕过 Landscape DNS，也可能从 A、AAAA 中选一个地址。诊断解析提供候选值，用实际连接确定本次目的地址。
3. DNS 或目标 IP 规则能把连接交给另一个 Flow，普通流量沿用当前 Flow 的出口。标记按 Flow 和目标地址参与判定。同一 Flow 内几处服务共用地址时，检查改动有没有影响它们。复杂分流、GEO、路由缓存和连接指标见 [分流和实际出口排查](references/advanced.md#分流和实际出口排查)。
4. 出口运行中还需要验证防火墙、NAT、远端服务和回程。WAN 地址与外部观察到的地址不同时，检查上游地址转换和外部请求实际有没有到 WAN。用同一终端、目标、地址族和连接串起证据。

## 日常配置和验收

DHCP 网段、DNS 上游和 Flow 可以给多台设备共用。确认共享范围和直接依赖，再更新当前实例规范要求的对象。提交完整配置时保留无关字段和更新标识。结果未知时先回读再决定是否重试。目标有歧义、需扩大范围或可能切断管理连接时，先确认范围。

| 目标 | 变更前后要核对什么 |
| --- | --- |
| 固定设备地址 | 核对网段、动态池、已有绑定和租约。设备观察记录用 `entry_id` 标识，`device_id` 引用设备绑定。改地址时检查分流或端口映射是否还引用旧地址。回读绑定，续租后看终端实得地址。用名字访问时也核对 LAN DNS。 |
| 调整 DNS | 客户端 DNS 来自 DHCPv4、RA 或 DHCPv6，使用 Landscape DNS 时查 Flow 规则和上游。改后从实际客户端查询相应域名，若结果参与选路，再查解析地址的路径。 |
| 调整分流 | 核对设备、目标和重叠匹配。切换设备前，核对目标 Flow 的 DNS、目标 IP 规则和出口，补齐切换后所需的配置。涉及域名时，看实际解析地址是否被其他服务共用。改后用新连接验证目标的命中、DNS 和出口，并抽查应保持原样的设备或目的地。 |
| 从外网访问家里的服务 | 将外部协议、端口和地址族对应到内部服务，检查改动作用的 WAN、防火墙及上游 NAT。回读规则和服务监听，从独立外网验证连接。 |

缺接口或无权限时，说明当前证据支持的范围，为剩余结论找替代证据。使用当前版本的界面和 OpenAPI。[Landscape 中文文档](https://landscape.whileaway.dev/zh/)
