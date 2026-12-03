# Tavern 角色单次输出上限（未发布）

只对 Tavern 付费角色生效。以 `384` 为基准：`x1 = 384`、`x5 = 1920`、`x20 = 7680` 个输出 token，包含推理与可见正文。旧授权的空值继续沿用 Bot 的原请求上限（最多 `384`）。网关使用当前房间角色授权的非默认档位覆盖出站请求，并用同一数值核算预留；不更换付款人、重置房间金额上限、延长授权或修改结算方式。已预留请求继续按原报价结算。回复正文 `16 KiB` 上限、响应体大小限制和超时均不变；提高档位不保证供应商支持该值，也不保证生成正文。

固定基线：`095236001ab07d41024e1a81aaba938d76d3be3f` 的 `v0.13.2-pkce.16-loginfix.3` 完整展开源码。先核对基线并保留同一套已构建前端，再应用 `tavern-output-limit.patch`。验证时另应用 `tavern-output-limit-tests.patch`，用 Go `1.26.1` 执行：

```sh
go test -mod=readonly ./controller ./model ./router -run '^TestTavernFlux(NativeSettlementBeforeReply|ReplyTextNormalization|DiagnosticUsage|OutputLimitRejectsStaleReservation|RoleMigrationPreservesOriginalGrantAndWallet|RoleFreshSchemaIsRepeatable|RoomModelRejectsStaleReservation|WalletRoomsReplayAndRevoke)$' -count=1
```

Synapse 只通过现有发行方凭据调用 `POST /api/tavern-flux/intents/output-limit`。当前仍在房内的创建者可降低档位，只有当前授权绑定的原付款人可提高。房主不是付款人时，由付款人打开同一入口执行提高，不另建审批数据。新旧值比较与角色授权、付款人、模型一起用于防止并发覆盖。

首次启用会在现有 Tavern SQLite 迁移事务内给 `tavern_flux_grants` 增加可空的 `max_output_tokens`，无旧记录回填。上线前需用实际镜像预检对外入口和共享账号识别版本，验证新档位对应的供应商用量与真实钱包结算；先发布 New API，再发布 Synapse 模块与 Element 界面，不更换 Bot 镜像。旧网关严格校验表结构，**不能在新增列后直接切回旧镜像**。准备回退时先关闭前端入口并停止新请求，保留最新数据库和档位值，确认无在途预留后，在获准的 SQLite 维护窗口仅移除该可空列、验明原表与账本，再切回旧镜像；不得用旧快照覆盖新账本。生产发布前须在与生产结构匹配的副本演练。
