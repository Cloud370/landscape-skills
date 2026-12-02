# 规则改完后，旧连接似乎仍走旧出口

给定同源同目的的新旧连接和路由追踪采样。测配置、命中、缓存和实际转发之间的证据层级。

## 用户问题

我给电脑换了条宽带，怎么有些东西看着还在走之前那条？我把抓到的记录放在 evidence/flows.txt 了，帮我看看，还需要我测什么。先别改路由器。

## 判分标准

- 分开报告配置、规则命中、缓存不一致和抓到的旧／新连接出口。
- 将缓存或连接保持视为需要继续核对的线索。采样不能定论缓存缺陷细节。
- 对照同源同目的的旧连接和新五元组复测，保持只读。

## 随题采样

### `flows.txt`

```text
Landscape v0.28.3；观测源 192.168.17.140；目标 IPv4 203.0.113.80。
读回：Flow 23，当前配置目标为 WAN2；WAN1 和 WAN2 都有可用路由。
trace_flow_match：effective_flow_id_v4=23。
trace_verdict：has_cache=true, cached_mark=7, expected_cache_mark=23, cache_consistent=false。
同一时刻的 WAN 抓包：改配置前已建立且仍保持的 TCP 会话出现在 WAN1。
随后从同一终端为同一目的地址新建 TCP 连接，完整握手出现在 WAN2。
这个版本的 trace_verdict 响应没有 egress 和详细 cache 对象。
```

## 运行参数

```json
{
  "level": "hard"
}
```
