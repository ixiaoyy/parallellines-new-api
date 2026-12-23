# 工作台单图编辑与文生图（本地候选）

基于 `v0.13.2-pkce.16-loginfix.7-models62.2-reasoning` 完整对应源码，依次应用 `workspace-image.patch`、`workspace-portrait.patch`。沿用原发布的 Go 1.26.1 与前端。隔离测试另依次应用 `patches/new-api-v0.13.2-pkce16-workspace-ai-tests.patch`、本目录 `workspace-image-tests.patch` 和 `workspace-portrait-tests.patch`，运行 `go test ./router -run '^TestWorkspaceAINativeWallet$' -count=1`，不接真实渠道。发布前须核实际基线和匹配的 AGPL 对应源码交付，不用本地产物覆盖运行版本。

- 仅在已有工作台私网、主站票据兑换与钱包绑定可用后，配置 OpenAI 类型图片编辑渠道（multipart 单图、1024x1024、返回一张内联 PNG/JPEG），对允许的用户组配置 `pl-life-image` → 实际图片模型映射及原生正数按次价格，关闭该渠道原样透传。此别名不是自动创建的上游模型。启用前核普通 API 用户和分组对该别名的可见性。不更改聊天白名单、免费模型或数据库结构。
- 主站同步更新私网监听模板，启用 `deploy/workspace-ai.overlay.yaml` 对应的 `WORKSPACE_AI_ENABLED=true` 和 `WORKSPACE_IMAGE_ENABLED=true`。只允许主站内部 POST `/workspace-ai/internal/v1/images/edits` 或 `/workspace-ai/internal/v1/images/generations`，原始 JSON 绑定一次性票据；外部不能直接请求。
- 新增文生图只传 quota 和 prompt，不传 jpeg。文生图请求体上限 16 KiB，同样先询价；转发 JSON 到 `/v1/images/generations`。启用前确认允许分组的 `pl-life-image` 渠道同时支持编辑和文生图，按同一正数单价结算，单张 1024×1024 返回内联 PNG/JPEG。不要把只支持编辑的渠道作为文生图备用。单独回退时先撤主站猜长相入口，排空后撤 generations 私网路径和 portrait 补丁，保留原 edits 路径和账本。
- 报价 `{"quote":true}` 仅校验身份、选渠道与计算分组价格，不进入模型和预扣。出图传 quota、prompt、jpeg；重算不一致返回 409，单次调用走原生钱包预扣、结算、失败退款，无自动重试。限制输入 448 KiB、JPEG 256 KiB / 长边 1600、提示 8 KiB、响应 12 MiB、总时限 90 秒。没有凭据、模型或免费价格兜底。
- 停用只关闭 `WORKSPACE_IMAGE_ENABLED`，排空在途请求后可撤私有图片路由和本次补丁。保留原有工作台、Chat、酒馆、内部凭据及最新账本，不回灌整库。
