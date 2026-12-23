# New API 网页独立发布（本地候选，尚未切换生产）

分拆基线为 v0.13.2-pkce.16-chat-astra63 的完整对应源码，摘要在 scripts/prepare-external-web.py。不要修改旧版本归档、.build 或旧 Dockerfile 来发布新版本。新配方从受校验归档生成源码，浏览器增量按文件名顺序放 patches/gateway/web/*.patch（只改 web/），服务端增量放 patches/gateway/server/*.patch（不改 web/）。用普通 git diff 路径，不使用重命名或跨组件补丁。历史 release 分支的补丁不再次应用。

## 首次挂载

1. 主站先接收 gateway-web.yml；网关 main 手动运行 Gateway components，默认只生成候选。获准公开交付时选 publish_candidate，发布 gateway-<完整提交>；保留 source.tar.gz、web.tar.gz、gateway.oci.tar、build.json 与 SHA256SUMS。不在生产机编译。浏览器页脚对应源码链接指向本批 Release。
2. 获准切换后，先在主机准备 root 管理的 /data/services/parallellines-new-api/web（0755，非链接，不能位于数据库卷），将同次审核过的 deploy/release-web.py 安装到同级 ops/。用 Python 3.11+ 执行 python3 -B release-web.py bootstrap <完整提交> --archive <静态包路径> --sha256 <静态包摘要>。仅无入口时可初始化。解压前后各最多 128 MiB、2048 个文件；只接受根级公开文件和 assets/ 下单层资源，不传 source map。实测旧包样本 200 文件，不代表线上容量验证。
3. 在现有完整 Compose 链上追加 deploy/external-web.overlay.yaml，目标 /srv/newapi-web 只读；保留原服务名、端口、数据库及工作台覆盖；必须先单独退役旧统计覆盖并核对新基线。首次变更同时涉及镜像和挂载，不能用只允许镜像差异的 release-image.py 强行通过。切换前核当前镜像与可用回退镜像、数据库一致性备份、旧 Compose 链、注册程序依赖；比较有效配置，除目标镜像和这一处挂载外不能有其他变化。只替换 newapi。首次失败按核准的原镜像和旧链恢复，不回灌数据库。
4. 验收首页、登录回跳、控制台深链接、旧统计脚本不再加载、JS/CSS、缺失资源 404、/api/status 和已有接口，检查容器挂载。未完成首发不要开自动发布。

## 日常切换与恢复

网页统计单独读取仓库变量 `VITE_UMAMI_ANALYTICS_ENABLED`，默认关闭。启用前先确认主站报表识别 `model-api` 且共用适配器已更新。只统计模型站网页和控制台，不接入模型调用、登录回调、令牌或计费数据；与退役的旧统计覆盖无关。

网关仓库设置 NEWAPI_WORKFLOW_DISPATCH_TOKEN（只用于触发主站工作流，不能复用生产 SSH 私钥），确认主站接收入口和只读挂载后启用 NEWAPI_WEB_AUTO_DEPLOY=true。只改 Web 补丁时用 Bun 构建一次，经 GitHub Release 交付；主站校验来源、提交及摘要，生产只下载 web.tar.gz。先核对入口引用的脚本、预加载模块和样式，再原子替换 index.html。检查入口版本、服务状态与容器 ID；失败自动恢复前像。手动回退用 python3 -B release-web.py rollback <已保留的前端提交>。旧版本和不可变资源继续保留，未自动清理，需监控磁盘；停用自动切换只需关闭变量。

只改服务端不安装 Bun、不生成前端产物。混合推送同一流程各构建一次，主站 gateway-web.yml 按实际产物清单先切服务再切网页。沿用运维提交 05fca593 的 image-only 操作，要求当前版本目录内的 active.json、plan.json、image.yaml 和已核准的运行文件链一致。首次挂载必须在该链上最后一层 image.yaml 之前，首次签收须包含新挂载、对应镜像和可用的恢复版本。该操作校验源码、OCI 镜像、二进制、原计费探针与开户保护，不接受配置变更。仅对可安全回退、与当前数据库兼容的镜像启用；涉及不兼容迁移的提交不得使用此入口。网页切换失败保留已成功的后端并恢复网页。若要停止自动派发，关闭 NEWAPI_WEB_AUTO_DEPLOY；该开关同时控制两种组件。
