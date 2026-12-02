# 进阶参考

## 分流和实际出口排查

用户看到的出口和预期不一致时，围绕同一次访问关联设备、目的地址和连接。根据现场支持的接口取当前缺的证据。

1. **找到来源和实际目的地。** 用设备当时的 IP、MAC 和地址族核对入口匹配。可用 `trace_flow_match` 检查命中的 Flow。浏览器可能用多个 A 或 AAAA 地址。优先取客户端或连接记录的目的地址。用 `check_domain` 在对应 Flow 解析时，把结果当作候选地址。
2. **核对这个地址的选路。** 有 GEO 时，检查实际域名落入哪组 GeoSite、地址落入哪组 GeoIP。用 `trace_verdict` 核对 DNS 和目的 IP 规则哪些参与判定，哪个动作和优先级生效。DNS 规则命中域名后，仍要看它是否写入选路标记。例如 v0.26.3 和 v0.28.3 的 `keep_going` 在未启用端口复用时不写标记，目的 IP 规则仍可生效。
3. **对应到可用出口。** 用配置里的 WAN Link ID 或容器名称，把目标与该地址族的实时路由或网络命名空间对上。WAN 会话和可用路由、容器存活和流量可经它转发，要各取对应证据。规则改变后，比较新建连接和仍在使用的连接。实例支持时，对照 `trace_verdict` 的预期标记和缓存标记。实际出包结论要有对应连接的出口观察。

旧版缺少 Flow DNS 状态时，可结合本版支持的 DNS 规则、域名检查和客户端解析结果。规则追踪的界面入口见 [分流配置](https://landscape.whileaway.dev/zh/getting-started/flow-setup.html)。

## 部署和主机维护

- 首次部署时，从 [Landscape 官方文档](https://landscape.whileaway.dev/zh/) 核对对应版本的内核、BTF 和权限要求。分清通向上游和内网的接口，记录当前管理路径，按部署说明启动服务。配置 WAN 和 LAN 后，用客户端先验网关、DNS 和外网连通，有 IPv6 需求时再核对前缀和 RA。
- 安装、升级、备份和恢复可以选用 [Landscape Kit](https://github.com/landscape-router/landscape-kit)。核对现场的 `lkit --version` 和子命令帮助。涉及网络接管或可能切断管理连接时，先确认管理入口和恢复路径。

## 定位源码

使用已核实的源码标签或提交，按 `operationId`、路由路径或类型名查找。`landscape-webserver` 连接 HTTP 路由与 handler，`landscape-common` 定义共享类型和请求形状。按 handler 继续查对应服务，例如 `landscape-core`、`landscape-dns` 或 `landscape-ebpf`。TypeScript 集成使用项目的 [@landscape-router/types](https://github.com/ThisSeanZhang/landscape/tree/main/landscape-types)，改接口后按目标分支的构建指南生成客户端和验证。
