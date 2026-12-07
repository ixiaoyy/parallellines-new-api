# New API 控制台统一登录：401 后留在原页恢复

在保留 `session-recovery` 的 `v0.13.2-pkce.16-loginfix.7-models62.2` 或其 `-reasoning` 对应源码上应用 `console-recovery.patch`。仅改变已启用统一登录的控制台和 `/chat2link`，保留原路径、查询和片段；不改变账号、配置、会话时长、模型或计费。

- 业务请求收到 `401` 后，由当前统一登录边界请求主站新状态，再查本地会话。已更新的会话不因旧请求迟到而清理；确实失效时显示「恢复登录」，仍由用户点击，不重放失败请求。
- 授权回调重建请求实例后也接入同一复核。未启用统一登录、普通公开页、恢复管理员入口和显式跳过全局错误处理的请求，保留原处理。
- 发布验收需从带路径参数的控制台页面观察过期及恢复，并确认成功后回到原页。回退仅恢复上一版前端，不需要迁移、恢复数据或修改会话配置。

For the production release, apply `release-source-link.patch` after `console-recovery.patch` and publish the matching complete source archive under the linked release tag.
