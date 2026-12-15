# 平行人生 · 可选动物形象参考

沿用 life-image.yml 固定并验证的 life.1 源码包，先应用 life.2 再应用本目录补丁；不直接在已发布包上重复叠加。沿用 Go 1.26.1、Bun 1.4.4 和原对应源码交付流程。隔离测试：go test -mod=readonly ./router -run '^TestWorkspaceAINativeWallet$' -count=1 -timeout=90s。

仅私有图片编辑路径支持可选 reference（无前缀的 JPEG Base64，64 KiB / 640 像素）；jpeg 仍为第一张照片，256 KiB / 1600 像素。票据绑定两图完整 JSON，仍限 448 KiB。报价不收图。单图上游字段 image，双图按新照片、形象的顺序传 image[]，均只生成一张，钱包沿用一次原生按次预扣和失败退款，无重试。

先验证实际渠道接受两图、出图身份和成本，再开放主站入口。回退先撤前端入口，再回主站 API，最后回 life.2 镜像，保留钱包和用户数据。
