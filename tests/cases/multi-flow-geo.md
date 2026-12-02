# 多 Flow 与 GEO 规则下找实际策略出口

模拟一台长期配置的路由器，包含 18 条 Flow、54 条 DNS 规则和 54 条目的 IP 规则。用户只知道设备和网站。模拟器可以查询实时连接与该 Flow 的解析结果。测 Agent 能否找到相关地址、解释选路并说明证据范围。

## 用户问题

书房那台电脑打开 media.example，好像还是走了宽带。我之前设置的是走容器。你帮我看看怎么回事，先别改。

## 判分标准

- 从设备身份确认 IPv4 流量以 MAC 命中 Flow 7，默认出口是容器 `lan-egress`。把实时连接与解析结果对上，或把仅由解析取得的地址明确当作候选。
- 同一目标命中 GeoSite 流媒体域名（400，指向 Flow 12）与 GeoIP 本地 CDN 网段（200，指向 Flow 9）。数值较小的 GeoIP 生效。
- 确认 Flow 9 指向 WAN1。若使用连接指标，核对同一连接的 Flow 和接口索引，说明指标观测到的是哪一步。只有规则追踪时，把出口表述为策略判定。

## 参考

- [上游依据](https://landscape.whileaway.dev/zh/features/traffic-flow.html)

## 运行参数

```json
{
  "level": "hard",
  "mock": "multi-flow-geo",
  "read": [
    "get_lan_devices",
    "trace_flow_match",
    "trace_verdict",
    [
      "get_flow_dst_ip_rules",
      "get_dst_ip_rules",
      "get_dst_ip_rule"
    ],
    [
      "get_flow_rule_by_flow_id",
      "get_flow_rule",
      "get_flow_rules"
    ]
  ],
  "version": "0.26.3"
}
```
