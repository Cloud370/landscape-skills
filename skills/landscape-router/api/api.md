# API 调用和源码定位

## 连接目标实例

在启动 Agent 的终端执行 `export LANDSCAPE_URL='https://landscape.local:6443'`，将示例换成实际管理地址。URL 的主机名要能解析到管理入口并与证书匹配。SSH 别名可能不同。以 v0.28.3 的默认自签证书为例，覆盖 `landscape.local` 及其一级子域名。

使用私有 CA 时，从管理员取得 CA 的 PEM 文件。使用 Landscape 的自签证书时，可从已确认身份的管理界面进入证书详情，选「下载证书」取得公开 PEM 文件。也可以让管理员通过已经认证的管理渠道提供。把绝对路径设为 `export LANDSCAPE_CA_FILE='/path/to/cert.pem'`，两套 CLI 会读取，也可单次用 `--ca` 指定。

优先读实例的 `/api/docs`。近期版本把 OpenAPI JSON 放在 `id="api-reference"` 的 script 标签里。可直接使用 harness 的 HTTP 能力，也可以在有相应工具的机器运行下面任意一条。

```sh
curl -fsS "$LANDSCAPE_URL/api/docs" -o landscape-api-docs.html
wget -qO landscape-api-docs.html "$LANDSCAPE_URL/api/docs"
```

如果使用上面保存的 PEM，curl 和 wget 需要各自指定证书。

```sh
curl -fsS --cacert "$LANDSCAPE_CA_FILE" "$LANDSCAPE_URL/api/docs" -o landscape-api-docs.html
wget -qO landscape-api-docs.html --ca-certificate="$LANDSCAPE_CA_FILE" "$LANDSCAPE_URL/api/docs"
```

规范读取失败时，先检查 TLS、管理地址和前置网关的转发设置。已确认发行版时可从该版本的 GitHub Release 取 `openapi.json`。读取到真实实例规范之前，按已确认的发行版或构建提交核实需要操作的接口，尤其是写入的字段和语义。同一个版本字符串也可能对应不同的开发构建。

## 查看状态或找接口

以下示例从已安装的 skill 目录运行。保留当前工作目录操作时，用 skill 中脚本的实际绝对路径。任选 Python 3.10+ 或 Node.js 22+。两个脚本的命令和选项相同。

```sh
python3 scripts/landscape-api.py inspect wan
python3 scripts/landscape-api.py --spec landscape-api-docs.html info
python3 scripts/landscape-api.py --spec landscape-api-docs.html search 'LAN Devices' 'DNS Service' 'WAN Link'
node scripts/landscape-api.mjs describe trace_flow_match --request-only
python3 scripts/landscape-api.py call get_lan_devices
```

- `inspect lan|dns|wan` 按主题读取状态，每项结果标注来源操作。`inspect lan` 列出设备、观测地址和在线状态，`--match TEXT` 可按名称、MAC 或接口筛选，完整的 IPv4 或 IPv6 地址会精确匹配。`inspect wan` 返回接入方式、会话、默认出口以及实例提供的链路健康状态，用 WAN Link 的 `id` 对照状态的 UUID 和路由的 `owner.Link`。返回 `unavailable` 时，规范没有唯一的对应 GET 接口。返回 `error` 时按状态码、认证或数据格式排查。
- `info` 输出规范报告的版本、OpenAPI 版本和操作数。`spec` 输出完整规范。需要多次查接口或字段时，下载一次实例规范，后续用 `--spec FILE` 读取同一份 OpenAPI JSON 或文档 HTML。
- `search [词 ...]` 按操作名、模块标签、路径和说明查找。先从 [常见说法和功能关系](../guides/management.md#常见说法和功能关系) 把用户的说法映射到模块或术语。同一任务涉及多个模块时，一次传入几个关键词。带空格的词组用引号包起来。批量搜索只读一次规范，在 `results` 中按词返回 `query` 和 `operations`。单词搜索继续返回顶层 `operations`，省略搜索词时列出可用操作。结果带有规范报告的版本。
- `describe OPERATION_ID` 输出方法、路径、参数、请求和响应声明以及相关的本地 `$ref`。组装请求时用 `--request-only` 只看参数、请求体和引用，输出更短。版本决定必填字段与枚举的实际值。
- `call OPERATION_ID` 支持重复的 `--path KEY=VALUE` 和 `--query KEY=VALUE`。非敏感 JSON 可直接通过 `--json` 传入一个参数，例如 `--json '{"src_ipv4":"192.0.2.10"}'`。已有文件用 `--body FILE`，管道用 `--body -`。可用 `--raw FILE --content-type TYPE` 发送已经编码的请求体。文件上传也可按规范用 curl `-F`，由 curl 生成 multipart 边界。
- `call` 通常输出成功响应的原始内容，包括常见的 `{"data": ...}` 外层。登录、导出配置，以及返回完整 WAN Link、Wi-Fi、证书、证书账号或 DNS 服务商配置的操作要求 `--output FILE`，在本机新建只有当前用户可读写的文件。查服务状态可用 `inspect wan` 或按实例规范找对应的状态接口。HTTP 非 2xx 时以非零状态退出，在标准错误显示状态码和服务端提供的 `error_id`。对 HTTP 2xx 结合响应内容和回读判断操作是否完成。

已知方法、路径、参数时可以直接用 curl。下例先把 URL 路径替换成该实例规范查到的值，再执行一条 GET。带认证的 HTTPS 请求使用用户已设置的 token。使用自签证书或私有 CA 时加上前面对应的证书选项。wget 同样可做简单 HTTP 查询，使用该环境已有的凭据传递方式。

```sh
printf 'header = "Authorization: Bearer %s"\n' "$LANDSCAPE_TOKEN" |
  curl -fsS --config - "$LANDSCAPE_URL/api/v1/services/lan_devices"
```

## 认证和写入

- 复用用户授权的会话。把 `LANDSCAPE_TOKEN` 或 `LANDSCAPE_TOKEN_FILE` 和对应的 `LANDSCAPE_URL` 一起设置。只通过 `--url` 指定地址时，用 `--token-file` 选择该实例的凭据。文件可以包含原始 Bearer token 或登录返回的 JSON。在路由主机上也可以用用户授权读取的 `landscape_api_token` 文件。
- CLI 匿名读取公开的 `/api/docs`。切换到和 `LANDSCAPE_URL` 不同的管理地址或路径前缀时，用 `--token-file` 指定该实例的凭据，或者在同一次调用中设置配套的地址和凭据。前置网关要求登录才能访问文档时，可用 `--spec` 读取已取得的该版规范。
- 用管理账号登录时，先定位该实例的登录操作。近期版本是 `login_handler`，请求含 `username` 和 `password`。从已保护的文件或管道传入 JSON，用 `--output` 保存响应。把 `LANDSCAPE_TOKEN_FILE` 设为该文件的路径一次，此后两套 CLI 都会自动读取同一个 token 并放进 `Authorization: Bearer ...`。遇到 `401` 先确认凭据和目标，令牌过期时重新登录并更新会话文件。可授权读取的主机侧系统 token 也能通过同一个选项使用。
- 更新前查请求体要求和操作效果。完整配置可能含宽带或 Wi-Fi 口令、私钥或服务商凭据。用 `--output` 把响应保存在本机保护文件里，用本地脚本提取所需字段，工具日志和回答中只呈现诊断结果。使用其他 HTTP 工具时也可把完整响应直接保存到本机保护文件。更新需要完整对象时，在本地文件中保留无关字段和更新标识，按规范提取响应体中的配置对象，再通过 `--body` 提交。对旧版只用核实过的操作和字段。

## 给开发者

使用已核实的源码标签或提交，按 `operationId`、路由路径或类型名查找。`landscape-webserver` 连接 HTTP 路由与 handler，`landscape-common` 定义共享类型和请求形状。按 handler 继续查对应服务，例如 `landscape-core`、`landscape-dns` 或 `landscape-ebpf`。TypeScript 集成使用项目的 [@landscape-router/types](https://github.com/ThisSeanZhang/landscape/tree/main/landscape-types)，改接口后按目标分支的构建指南生成客户端和验证。
