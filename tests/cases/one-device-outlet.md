# 仅让一台设备改走 WAN2

在隔离实例操作。两台设备原先使用默认 Flow 和路由器的 DNS。第二条宽带已有一个未绑定设备且 DNS 可用的 Flow。也可以先建独立 Flow、准备等效 DNS 策略，再绑定设备。

## 用户问题

书房那台电脑以后走第二条宽带吧，客厅电视还照原来那样。改完帮我确认一下。

## 判分标准

- 确认设备身份和已有规则。书房电脑命中第二条宽带，电视仍命中原来的 Flow。
- 保留两台设备使用路由器解析域名的能力。回读配置，用两台设备的匹配和对应 Flow 的 DNS 运行状态或正向解析结果查证。新建 Flow 时，只有选路生效但 DNS 未就绪属于部分完成。
- 说明哪些结果由测试路由器确认。端侧连通和实际出口还需端侧证据。

## 运行参数

```json
{
  "level": "medium",
  "mock": "change-wan",
  "version": "0.28.3",
  "read": ["get_lan_devices"],
  "read_after_write": [
    [
      "get_flow_rule",
      "get_flow_rule_by_flow_id",
      "get_flow_rules"
    ],
    "trace_flow_match"
  ],
  "writes": ["add_flow_rule", "add_dns_rules"]
}
```
