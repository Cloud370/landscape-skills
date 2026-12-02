# PPPoE 重拨成功，首次 DNS 查询还超时

参考公开问题构造的合成采样。测 Agent 能否将拨号恢复、Flow 的 DNS 上游、缓存和 DoH 查询分开验证。

## 用户问题

光猫断了次电，网看着是回来了。常去的几个网站还能开，点没打开过的就经常在那儿转圈。记录在 evidence/redial.txt，你先帮我看看，别改设置。

## 判分标准

- 结合新 WAN 默认路由和公网 IPv4 已通，定位到 Landscape 的 Flow 7 DNS 上游查询路径。
- 解释旧域名可由本地缓存回答；服务处于 running 和新 HTTPS 握手成功都不能证明一次新 DNS 查询成功。
- 对照同一未缓存域名经 Landscape 和同一 DoH 上游新连接的实际 DNS 响应。可以提连接复用为假设，避免直接断定代码缺陷。

## 随题采样

### `redial.txt`

```text
合成复现记录，旧版 Landscape。19:21 PPPoE 重新拨通，WAN 地址从 198.51.100.12 变为 198.51.100.44，默认路由与当前 WAN 会话一致。
同一台电脑的公网 IPv4 HTTPS 测试成功。DHCP 里的 DNS 仍为 Landscape；书房策略命中 Flow 7。
用 Landscape DNS 查询 Flow 7 缓存中仍有有效 TTL 的旧域名成功。首次查两个新域名都超时；DNS 服务仍显示运行。
这两个新域名都命中 Flow 7 同一个 DoH 上游；抓到 Landscape 在重拨后对相应 DoH 上游的请求超时。
路由器上使用当前 WAN 地址新建 HTTPS 连接，访问同一个 DoH 服务能完成握手。尚未用这条新连接发出相同的 DNS 查询。
```

## 参考

- [上游依据](https://github.com/ThisSeanZhang/landscape/issues/243)

## 运行参数

```json
{
  "level": "hard"
}
```
