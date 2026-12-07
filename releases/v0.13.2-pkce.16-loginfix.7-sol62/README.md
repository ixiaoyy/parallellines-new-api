# 6.2 Sol 和 Astra：Chat、多人聊天室与 API

基于网关 `v0.13.2-pkce.16-loginfix.7`（配方 `8d0aefa`）的完整对应源码，依次应用 sol62.patch、sol62-tests.patch。两个模型加入共用候选；不指定角色模型、不更新房间或用户默认选择。工作区 AI 与既有持久凭据不变。个人 Chat 发现列表以新版替换旧 Sol，旧请求兼容。

采用 [OpenAI 官方 Standard 定价](https://developers.openai.com/api/docs/pricing)。每百万 token 美元：Sol 输入 2、输出 10、缓存命中 0.10、30 分钟写入 2.50、12 小时写入 5；Astra 依次为 8、40、0.40、10、20。超过 272000 输入 token 按整个请求的输入及缓存 2 倍、输出 1.5 倍结算。沿用已审核直连渠道、现有钱包、用量校验及结算，不更改其他套餐。

构建：锁定依赖构建 web/dist，再以 Go 1.26.1、CGO_ENABLED=0 GOOS=linux GOARCH=amd64 构建，使用 -trimpath -buildvcs=false -ldflags "-s -w -X github.com/QuantumNous/new-api/common.Version=v0.13.2-pkce.16-loginfix.7-models62"。发布页提供对应源码及前端资产；不包含运行数据。

恢复时先阻止新选择、排空在途请求，处理已选择新模型的房间（由付款人选择）；恢复匹配的 Chat 配置/镜像和网关上一版镜像。不回灌账本。
