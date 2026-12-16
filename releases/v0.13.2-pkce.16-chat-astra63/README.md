# 个人 Chat 旗舰档：GPT-6.3 Astra

在保留 `models62.2-reasoning` 模型与计费链路的网关对应源码上应用 `chat-astra63.patch`。补丁独立于工作台图片版本；发布时取实际运行网关的完整对应源码，不以更旧基线替换现网。沿用该版本的发布入口，构建前将现有页脚的对应源码链接指向本次发布，核对版本、产物、源归档及恢复版本后再切服务。

- `gpt-6.3-astra` 只加入个人 Chat 的 OAuth 模型候选。保留 6.2 Astra 发现和调用，供 Chat 识别历史会话；管理端只隐藏旧的可选项。持久凭据白名单、免费开关、房间模型和工作台策略不变。
- 网关继续按登录用户分组发现模型、校验余额和结算。需单独在已审核的 OpenAI 原生直连渠道和目标分组启用精确 ID；不映射旧 ID。渠道配置仍遵循 New API 原生权限，若配置给已有 API 用户组，对应普通 API 权限亦按原生规则识别新模型。
- [官方标准文本费率](https://developers.openai.com/api/docs/models/gpt-6.3-astra)（美元／百万 token）：输入 8、输出 40、缓存命中 0.40、30 分钟写入 10、12 小时写入 20；输入超过 272,000 token 时整个请求的输入与缓存 2 倍、输出 1.5 倍。沿用现行分组、预扣、用量校验、结算和退款方式。不开放快速档，不做表结构迁移。

本地验证在匹配的准备源码上额外应用 `chat-astra63-tests.patch`，使用 Go 1.26.1：

```sh
go test -mod=readonly ./router ./service -run '^(TestChatOAuthRelayIntegration|TestOpenAIStandardQuotaOfficialFixtures)$' -count=1
```

发布时先确认实际直连渠道具有 6.3 权限，验证网关价格、分组发现和旧 Astra 仍可见，再按 Chat 仓库 `docs/responses-release.md` 完成模型切换。回退前保留旧 Astra 入口、停止新选用 6.3 并排空在途请求；处理已选 6.3 的会话后撤本次渠道差异、恢复网关上一版，不回灌数据。
