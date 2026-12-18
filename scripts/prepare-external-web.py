"""Prepare only a fresh checkout of the pinned, published Chat Astra gateway."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import re
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
BASE = "v0.13.2-pkce.16-chat-astra63"
SOURCE_SHA = "c557acec7af83947f2c2365471fcefeb0f766fcaedeaeb8ddace1d64e9ca1e17"


def edit(path, changes):
    """只修改已识别的上游片段；配方漂移时在构建之前失败。"""
    data = path.read_text(encoding="utf8")
    for old, new in changes:
        if data.count(old) != 1:
            raise ValueError(f"unexpected source: {path.name}: {old[:40]}")
        data = data.replace(old, new)
    path.write_bytes(data.encode())


def separate(source):
    """移除生产入口的编译期 Web 依赖，保留原生路由顺序、统计和独立前端重定向。"""
    edit(source / "main.go", [
        ('\t"embed"\n', ''),
        ('//go:embed all:web/dist\nvar buildFS embed.FS\n\n//go:embed web/dist/index.html\nvar indexPage []byte\n\n', ''),
        ('\tInjectUmamiAnalytics()\n\tInjectGoogleAnalytics()\n\n\t// 设置路由\n\trouter.SetRouter(server, buildFS, indexPage)',
         '\t// 统计仍由服务端注入，入口文件随前端版本切换。\n'
         '\trouter.SetRouter(server, func(page []byte) []byte {\n'
         '\t\treturn InjectGoogleAnalytics(InjectUmamiAnalytics(page))\n\t})'),
        *[(f'func Inject{name}Analytics() {{', f'func Inject{name}Analytics(indexPage []byte) []byte {{')
          for name in ('Umami', 'Google')],
        *[(f'indexPage = bytes.ReplaceAll(indexPage, []byte("<!--{key}',
           f'return bytes.ReplaceAll(indexPage, []byte("<!--{key}') for key in ('umami', 'Google Analytics')],
    ])
    edit(source / "router/main.go", [
        ('\t"embed"\n', ''),
        ('buildFS embed.FS, indexPage []byte', 'renderIndex func([]byte) []byte'),
        ('SetWebRouter(router, buildFS, indexPage)', 'SetWebRouter(router, "/srv/newapi-web", renderIndex)'),
    ])
    edit(source / "router/web-router.go", [
        ('\t"embed"\n\t"net/http"\n', ''),
        ('\t"github.com/QuantumNous/new-api/common"\n', ''),
        ('\t"github.com/gin-contrib/static"\n', ''),
        ('\t"github.com/QuantumNous/new-api/middleware"',
         '\t"github.com/QuantumNous/new-api/externalweb"\n\t"github.com/QuantumNous/new-api/middleware"'),
        ('buildFS embed.FS, indexPage []byte', 'directory string, renderIndex func([]byte) []byte'),
        ('\trouter.Use(static.Serve("/", common.EmbedFolder(buildFS, "web/dist")))',
         '\tsite, err := externalweb.Open(directory, renderIndex)\n\tif err != nil {\n\t\tpanic(err)\n\t}'),
        (' || strings.HasPrefix(c.Request.RequestURI, "/assets")', ''),
        ('\t\tc.Header("Cache-Control", "no-cache")\n\t\tc.Data(http.StatusOK, "text/html; charset=utf-8", indexPage)',
         '\t\tsite.ServeHTTP(c.Writer, c.Request)'),
    ])
    # 旧清单仍可检查构建目录；真实 HTTP 测试改走与部署一致的外置根目录。
    test = source / "main_release_assets_test.go"
    if test.exists():
        edit(test, [
            ('func TestPkce10PublicEmbeddedAssetClosure(t *testing.T) {',
             'func TestExternalAssetClosure(t *testing.T) {\n'
             '\tif os.Getenv("PKCE9_FRONTEND_MANIFEST") == "" {\n\t\tt.Skip("requires frontend manifest")\n\t}\n'
             '\tbuildFS := os.DirFS(".")'),
            ('buildFS.ReadFile(name)', 'fs.ReadFile(buildFS, name)'),
            ('router.SetWebRouter(engine, buildFS, indexPage)',
             'router.SetWebRouter(engine, os.Getenv("NEWAPI_TEST_WEB_ROOT"), func(page []byte) []byte { return page })'),
            ('real embed.FS:', 'external web:'),
        ])
    shutil.copytree(ROOT / "patches/externalweb", source / "externalweb")
    # 打包源码中不继承旧版本的已编译网页。正式编译不再消费 web/dist。
    if (source / "web/dist").exists():
        raise ValueError("unexpected prebuilt dist in source")


def prepare(archive, dest, revision):
    """只展开按摘要锁定的官方对应源码，不在旧工作副本或生产目录上打补丁。"""
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SOURCE_SHA:
            raise ValueError("gateway source digest mismatch")
    dest.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(dest, filter="data")
    source = dest / f"new-api-{BASE}-corresponding-source"
    source.rename(dest / "source")
    source = dest / "source"
    separate(source)
    # 在已核对的基线上按文件名顺序应用增量；不同组件禁止越界改动。
    for component in ('web', 'server'):
        for patch in sorted((ROOT / 'patches/gateway' / component).glob('*.patch')):
            paths = subprocess.check_output(['git', 'apply', '--numstat', '-z', str(patch)], cwd=source, timeout=15)
            names = [line.split(b'\t', 2)[-1] for line in paths.split(b'\0') if line]
            if not names or any(not name or name.startswith(b'web/') != (component == 'web') for name in names):
                raise ValueError('patch crosses release boundary')
            subprocess.run(['git', 'apply', '--no-index', str(patch)], cwd=source, timeout=30, check=True)
    if not re.fullmatch('[a-f0-9]{40}', revision):
        raise ValueError('exact source revision required')
    prefix = 'parallellines-new-api/releases/tag/'
    edit(source / 'web/src/components/layout/Footer.jsx', [(prefix + BASE, prefix + 'gateway-' + revision)])


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
