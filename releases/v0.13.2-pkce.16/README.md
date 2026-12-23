# v0.13.2-pkce.16：工作台 AI 网关本地候选

基于冻结的 [pkce.15](../v0.13.2-pkce.15/README.md)，仅增加 Go 网关能力，复用同一前端产物。没有数据库迁移或前端补丁。

## 接口与计费

- `GET /workspace-ai/v1/policy` 返回三个付费模型：`gpt-6-luna`、`gpt-6.1-terra`、`gpt-6.1-sol`。默认 `gpt-6-luna`；显式的 `PL_PLATFORM_DEFAULT_MODEL` 必须属于该集合。用户仍须在自己的原生分组内有可用渠道。
- `POST /workspace-ai/internal/v1/chat/completions` 仅接受主站服务凭据及一次性票据。网关把原始正文的 SHA-256 与票据发往主站固定的 `/api/v1/workspace/ai/redeem`，由主站消费票据并复核会话。票据、浏览器凭据和服务凭据不转发模型。
- 仅接收流式纯文本，可附上一轮用户和助手文本；不接收工具或系统消息。请求上限 96 KiB，每条问题 8 KiB，上一轮回答 64 KiB，输出上限 2,048 令牌；网关总时限 90 秒，兑换最长 5 秒。
- 只解析已存在的主站 `sub` 绑定（复用现有 `pingxingxian` 提供方记录）。不代开户、不按邮箱合并、不送额度。新用户若未在 New API 建立绑定，须先绑定，随后由管理员给该钱包开通额度。
- 通过专用内部令牌进入原生渠道、价格、预扣、结算和退款。只走用户钱包，不走订阅、不更改用户偏好、不自动重试。误配为免费价格时拒绝。保留原生额度错误 `403 / insufficient_user_quota`，与模型、绑定拒绝区分；内部令牌不能用于通用或 Chat 路由。

## 本地复验

用完整且通过 pkce.15 核验的源码（含冻结的 `web/dist`）：

```sh
python releases/v0.13.2-pkce.16/release.py prepare --base-source <pkce15-source> --destination <new-dir>
python releases/v0.13.2-pkce.16/release.py build --source <new-dir>/source --cache-dir <existing-cache> --output-dir <new-output>
```

使用已有 Go 1.26.1 和缓存（必要时设置 `GOMODCACHE` 和 `GOCACHE`）。构建不联网、不重建前端，并从 Linux amd64 二进制核对嵌入的前端资源。
独立测试补丁 `patches/new-api-v0.13.2-pkce16-workspace-ai-tests.patch` 只应用到单独的测试展开目录，不纳入生产源码配方。

## Tavern 响应排障

Tavern 上游返回有界的 JSON 响应、但网关校验失败时，按请求 ID 查 `tavern_flux_reply_shape`。日志包含上游状态码、响应字节数、候选数量、预定义结束原因、`message.content` 状态、推理/工具/拒答标记和输出 token 数（无法解析时记 `unknown`）。不记录原始 JSON、聊天正文、推理文本、工具参数或凭据；不为成功响应新增日志。未读完的响应和非 JSON 响应仍使用原有错误日志。

在已通过 `release.py prepare` 的测试展开目录应用 `patches/new-api-v0.13.2-pkce16-tavern-reply-diagnostics-tests.patch`，执行 `go test -mod=readonly ./controller -run '^TestTavernFluxNativeReplyDiagnostic$' -count=1`。测试补丁不进入生产源码配方。

镜像使用同目录的 `Dockerfile.runtime`，构建上下文为 `release.py build` 的输出目录。先核对构建回执与二进制，镜像须记录实际发布源码提交和不可变镜像 ID；不要把本地未提交候选标成正式发布。Docker 构建或上传单独按获准环境执行。

## 后续启用与退回

默认关闭。[工作台网络覆盖](../../deploy/workspace-ai.overlay.yaml) 面向使用项目 `default` 网络的官方服务栈，与已有流量统计覆盖叠加使用，不能套到未核对网络的独立 Compose。私网接入完成前保持关闭；另获发布授权后，才在 Compose 插值环境显式设 `WORKSPACE_AI_ENABLED=true`。覆盖文件将 `WORKSPACE_AI_EXCHANGE_URL` 指向共享 Nginx 的私网 HTTPS 入口，主站设置对应私网 `WORKSPACE_AI_GATEWAY_URL`；两端从原私有配置读同一专用 `WORKSPACE_AI_SERVICE_SECRET`。仅隔离本机测试允许回环 HTTP。

启用前把官方栈的实际 Compose 发布入口接到 [compose-new-api.sh](../../deploy/compose-new-api.sh)：从现有官方栈工作目录调用，保留 `COMPOSE_FILE` 与项目参数；工作目录内的 `.deployment/workspace-ai-enabled` 只控制是否附加私网覆盖，开启附加不代表开启收费。验证证书与双向访问，并限制网关的两个工作台路由及主站换票入口的外部访问。生产验收仍须覆盖真实用户绑定、管理员授额、首次流式结算及凭据不透传。

退回时，先关闭工作台 AI 开关，等待在途请求结束后再回退二进制。保留已产生的原生钱包明细和内部令牌记录，不删除业务数据，不改 Chat 配置。此候选未部署。
