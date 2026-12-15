# 平行人生 · 答题猜画像

沿用 life-image.yml 锁定的 life.1 对应源码包，依次应用 life.2、life.3、本目录的 workspace-image.patch。保留原照片和双图编辑、身份与钱包链。隔离测试用 Go 1.26.1 执行 `go test -mod=readonly ./router -run '^TestWorkspaceAINativeWallet$' -count=1 -timeout=90s`，发布须保留二进制与源码的对应关系。

仅在已启用的工作台私网新增 POST `/workspace-ai/internal/v1/images/generations`。报价只传 quote=true；生成只传 quota 和 prompt，不收照片。正文最多 16 KiB，指令最多 8 KiB，仍固定 gpt-image-2.6-flare / medium / 1024×1024 PNG 一张。基础额度 25,000，沿用原生分组倍率、重算、单次预扣和失败退款，拒绝 URL 或不完整图片。不自动重试。

主站同步更新私网白名单，核实实际渠道支持 JSON generations，未获单独授权不做真实扣费验收。回退先撤主站玩法，排空后恢复已签收的 life.3 镜像、开户检查和原监听配置，不覆盖钱包数据。
