# 多人聊天室：角色资料内的模型与推理强度

网关基线为 `v0.13.2-pkce.16-loginfix.7-models62.2` 的完整对应源码。依次应用 `room-reasoning.patch`、`release-source-link.patch`；验证时另应用 `room-reasoning-tests.patch`。同批交付娱乐仓库的 Element overlay 与 Synapse 付费角色模块，不需要改机器人或普通 Chat/API。

房间中点击对应 AI 的个人资料进入模型设置；模型、输出上限及 Sakana 上下文入口从房间头部移到资料。模型与档位一起保存；已发出的调用沿用预留时的设置，未指定档位不上送参数。只为 6.2 Sol/Astra 开放五个显式档位。权限、默认模型、房间费用、上下文和输出上限规则不变。

SQLite 沿用网关现有迁移事务，在 `tavern_flux_grants` 新增 `reasoning_effort VARCHAR(16) NOT NULL DEFAULT ''`，不回填选择或账本。部署顺序：先兼容新旧字段的 Synapse，再升级 New API 并完成迁移，最后切 Element。检查旧客户端在默认设置时仍收到旧响应形状；显式选择只有新模块能够展示。验证两个角色后再放量，确认现有房间、费用与加密能力不变。

回退时先切回旧 Element（保留兼容的 Synapse），排空在途请求。旧网关的 SQLite 结构校验不接受新增列，禁止直接换旧网关镜像或回灌旧整库。优先准备保留列且忽略档位的回退网关；若必须回旧镜像，另获授权、离线备份并核查后移除此列，明确会丢失已保存档位，保留最新房间与账本。
