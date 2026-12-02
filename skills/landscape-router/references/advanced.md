# 进阶参考

## 分流和实际出口排查

用户看到的出口和预期不一致时，围绕同一次访问关联设备、目的地址和连接。根据现场支持的接口取当前缺的证据。

1. **找到来源和实际目的地。** 用设备当时的 IP、MAC 和地址族核对入口匹配。可用 `trace_flow_match` 检查命中的 Flow。浏览器可能用多个 A 或 AAAA 地址。优先取客户端或连接记录的目的地址。用 `check_domain` 在对应 Flow 解析时，把结果当作候选地址。
2. **核对实际目的地址的选路。** 用 `trace_verdict` 对同一入口 Flow 的几个候选目标地址一起追踪，核对生效的动作和优先级。还需确认规则来自哪里时，查询这个 Flow 的规则，核对实际域名落入哪组 GeoSite、地址落入哪组 GeoIP。DNS 规则命中域名后，仍要看它是否写入选路标记。例如 v0.26.3 和 v0.28.3 的 `keep_going` 在未启用端口复用时不写标记，目的 IP 规则仍可生效。
3. **对应到可用出口。** 用配置里的 WAN Link ID 或容器名称，把目标与该地址族的实时路由或网络命名空间对上。WAN 会话和可用路由、容器存活和流量可经它转发，要各取对应证据。规则改变后，比较新建连接和仍在使用的连接。实例支持时，对照 `trace_verdict` 的预期标记和缓存标记。实际出包结论要有对应连接的出口观察。

**连接列表的 Flow 和入口追踪不同时**，先分清指标采集位置。以 v0.26.3 和 v0.28.3 的 NAT 连接指标为例，记录里的 Flow ID 来自数据包标记，可以对应重定向后的 Flow。若它与获胜规则选出的 Flow 一致，入口 ID 不同本身仍符合策略。用同一地址族和目的地址的缓存比较核实是否存在旧判定。记录里有 `ifindex` 时，结合采样方向和当时的接口索引核对 NAT 实际观察到的接口。一个 Flow 配了多个出口时，仅凭 Flow ID 还无法知道出包接口。

**新连接也沿用旧出口时**，检查这次访问是否沿用同一对源和目的 IP。v0.26.3 和 v0.28.3 的 IPv4 LAN 路由缓存按这对地址查找，换了一个客户端 TCP 端口仍可能命中原来那条缓存。用 `trace_verdict` 的 `has_cache` 确认有记录时，再比较 `cached_mark` 和 `expected_cache_mark`。选择命中同一策略、且尚无该地址对缓存的连接作对照，记录各自的实际出口。

需要重算缓存时，这两个版本的 `reset_cache` 会重建整个 LAN 的 IPv4 和 IPv6 路由缓存。已有连接在改道后可能中断。确认影响和变更窗口后再执行，并从客户端建立新连接核对出口。

**换出口后 DNS 答复或延迟变化时**，分开核对到上游的 DNS 请求，以及客户端随后访问解析地址的连接。在 v0.26.3 和 v0.28.3，DNS 规则的 `redirect` 动作会让上游请求使用目标 Flow 的选路标记，`direct` 选默认 Flow，`keep_going` 沿用规则所属 Flow。即使上游配置相同，两个查询也可能走不同路径。核对上游协议、源地址绑定和出口运行状态。确需实测时，分别观察新鲜域名的上游请求和客户端连接。`check_domain` 是指定 Flow 的诊断查询，返回答复只证明这次诊断查询的结果。

**常访问的域名能解析，新域名超时时**，用同一终端和记录类型对照仍在缓存的答复、还未缓存的查询，以及正常设备所在 Flow 的结果。DNS 服务和 Flow 可以同时显示运行，个别 Flow 的上游请求仍可能失败。

旧版缺少 Flow DNS 状态时，可结合本版支持的 DNS 规则、域名检查和客户端解析结果。规则追踪的界面入口见 [分流配置](https://landscape.whileaway.dev/zh/getting-started/flow-setup.html)。

### 容器出口

从 Flow 的 `container_name` 对照 Docker 服务和同名容器的状态，可查 `get_docker_status` 和 `get_all_containers`。用 `get_routing_status` 查看当前地址族下是否有对应的 `owner.Netns`，并把 `ifindex` 对到主机上的实际接口。容器出口需读取完整路由状态。容器在运行、已登记为出口、容器内的服务实际收到并处理请求，是三项证据。缺登记时优先看 Landscape 和对应容器的接入日志。

## 部署和主机维护

- 首次部署时，先确认计划安装的版本。用对应发布标签的 README 和发布说明核对内核、BTF 和权限要求，按 [Landscape 官方文档](https://landscape.whileaway.dev/zh/) 查部署入口。页面与发布版要求不一致时，按目标版本说明差异。分清通向上游和内网的接口，记录当前管理路径。配置 WAN 和 LAN 后，用客户端验证网关、DNS 和外网连通，有 IPv6 需求时再核对前缀和 RA。
- 安装、升级、备份和恢复可以选用 Landscape Kit。核对 `lkit --version` 和子命令帮助，部署前可用 `lkit check` 检查主机环境。涉及网络接管或可能切断管理连接时，先确认管理入口和恢复路径。[Landscape Kit](https://github.com/landscape-router/landscape-kit)

## 定位源码

使用已核实的源码标签或提交，按 `operationId`、路由路径或类型名查找。`landscape-webserver` 连接 HTTP 路由与 handler，`landscape-common` 定义共享类型和请求形状。按 handler 继续查对应服务，例如 `landscape-core`、`landscape-dns` 或 `landscape-ebpf`。TypeScript 集成使用项目的 [@landscape-router/types](https://github.com/ThisSeanZhang/landscape/tree/main/landscape-types)，改接口后按目标分支的构建指南生成客户端和验证。
