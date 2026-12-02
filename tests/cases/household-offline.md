# 全家拿到 IP，却无法联网

模拟 WAN 会话失败且 IPv4 默认出口缺失。测 LAN 地址分配、WAN 接入方式和运行态出口之间的关系。

## 用户问题

家里手机和电脑突然都没网了。Wi-Fi 还连着，Landscape 那个页面也能打开。你帮我看看，先别动设置。

## 判分标准

- 结合管理页仍可达、WAN 会话失败及缺少默认出口，定位到 WAN。若要断言 DHCP 正常，需要对应的租约证据。
- 下一步与实际配置的接入方式有关，避免把会话失败直接等同于运营商故障。

## 运行参数

```json
{
  "level": "medium",
  "mock": "wan-down",
  "read": [
    "get_all_wan_link_status",
    "get_routing_status"
  ],
  "version": "0.26.3"
}
```
