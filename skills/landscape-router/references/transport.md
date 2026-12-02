# API 连接与特殊请求

## 私有证书与前置网关

使用自签证书时，从已确认身份的管理界面进入证书详情，选「下载证书」取得公开 PEM 文件。管理员也可以通过已认证的管理渠道提供自签证书或私有 CA。以 v0.28.3 的默认自签证书为例，它覆盖 `landscape.local` 及其一级子域名。浏览器或 CLI 使用证书覆盖的实际管理地址。

在启动终端设置 `LANDSCAPE_CA_FILE`，或者给随包 CLI 传 `--ca`。curl、wget 各用自己的证书选项。

```sh
curl -fsS --cacert "$LANDSCAPE_CA_FILE" "${LANDSCAPE_URL%/}/api/docs" -o landscape-api-docs.html
wget -qO landscape-api-docs.html --ca-certificate="$LANDSCAPE_CA_FILE" "${LANDSCAPE_URL%/}/api/docs"
```

如果前置网关保护了 `/api/docs`，用 `--spec` 给 CLI 提供已经取得的匹配版本规范。近期页面将 OpenAPI JSON 嵌入 `id="api-reference"` 的 script 标签，随包 CLI 可以直接读取保存下来的 HTML。

只有 SSH 入口时，在已授权的路由主机查管理进程、实际监听端口和安装配置，确认本机管理地址。可以在该主机用 curl 或 wget 读取规范。HTTPS 连本机地址时，可以用 curl 的 `--resolve` 将证书覆盖的管理名解析到本机，再用该证书或 CA 验证。需要认证的查询可从主机复用已有会话文件，凭据内容留在原主机。

## 会话文件与配置写入

- 复用用户授权的会话。把 `LANDSCAPE_TOKEN` 或 `LANDSCAPE_TOKEN_FILE` 和对应的 `LANDSCAPE_URL` 一起设置。只通过 `--url` 指定地址时，用 `--token-file` 选择该实例的凭据。文件可以包含原始 Bearer token 或登录返回的 JSON。在路由主机上也可以用用户授权读取的 `landscape_api_token` 文件。
- CLI 匿名读取公开的 `/api/docs`。切换到和 `LANDSCAPE_URL` 不同的管理地址或路径前缀时，用 `--token-file` 指定该实例的凭据，或者在同一次调用中设置配套的地址和凭据。前置网关要求登录才能访问文档时，可用 `--spec` 读取已取得的该版规范。
- 用管理账号登录时，先定位该实例的登录操作。近期版本是 `login_handler`，请求含 `username` 和 `password`。从已保护的文件或管道传入 JSON，用 `--output` 保存响应。把 `LANDSCAPE_TOKEN_FILE` 设为该文件的路径一次，此后两套 CLI 都会自动读取同一个 token 并放进 `Authorization: Bearer ...`。遇到 `401` 先确认凭据和目标，令牌过期时重新登录并更新会话文件。可授权读取的主机侧系统 token 也能通过同一个选项使用。
- 更新前查请求体要求和操作效果。完整配置可能含宽带或 Wi-Fi 口令、私钥或服务商凭据。用 `--output` 把响应保存在本机保护文件里，用本地脚本提取所需字段，工具日志和回答中只呈现诊断结果。使用其他 HTTP 工具时也可把完整响应直接保存到本机保护文件。更新需要完整对象时，在本地文件中保留无关字段和更新标识，按规范提取响应体中的配置对象，再通过 `--body` 提交。对旧版只用核实过的操作和字段。

## 手工请求和附件

已知方法、路径、参数时可以直接用 curl。下例先把 URL 路径替换成该实例规范查到的值，再执行一条 GET。带认证的 HTTPS 请求使用用户已设置的 token。使用自签证书或私有 CA 时加上前面对应的证书选项。wget 同样可做简单 HTTP 查询，使用该环境已有的凭据传递方式。

```sh
printf 'header = "Authorization: Bearer %s"\n' "$LANDSCAPE_TOKEN" |
  curl -fsS --config - "${LANDSCAPE_URL%/}/api/v1/services/lan_devices"
```

CLI 的 `--raw FILE --content-type TYPE` 发送已编码的请求体，`--raw -` 从标准输入取数据。上传 multipart 文件时也可以按规范用 curl `-F`，由 curl 生成边界。登录、导出配置以及部分完整配置响应需要用 `--output FILE` 写入新的本机文件。HTTP 非 2xx 时 CLI 以非零状态退出，提示状态码和可用的 `error_id`。写入结果要结合响应和回读判断。

批量 `describe` 在 `results` 中按输入顺序返回操作，并把用到的本地 schema 放在共同的 `references` 中。`operation.security` 包含实例规范中实际适用的声明，操作自己的声明优先于顶层默认值。单个操作直接返回 `method`、`path`、`operation` 和 `references`。`inspect` 查多类状态时在 `results` 中返回各自的 `topic` 和 `checks`，查一类时直接返回 `checks`。
