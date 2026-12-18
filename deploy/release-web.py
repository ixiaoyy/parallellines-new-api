"""Stage and switch New API static cohorts; never writes the gateway image or data."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
from html.parser import HTMLParser

ROOT = Path('/data/services/parallellines-new-api/web')
MOUNT = '/srv/newapi-web'
MAX_BYTES = 128 * 1024 * 1024
REV = re.compile(r'[0-9a-f]{40}')
FILE = re.compile(r'(?:assets/)?[A-Za-z0-9_~-][A-Za-z0-9_.@~-]*\.(?:html|js|css|png|webp|ico|txt|svg|woff2?|ttf)')


def require(ok, reason):
    """只报告固定错误原因，不把源站内容输出到 CI 日志。"""
    if not ok:
        raise ValueError(reason)


def digest(file):
    """核对公开文件的原始字节；不按文件名推断内容。"""
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class Entry(HTMLParser):
    """提取 Vite 首屏脚本和样式，供实际 HTTP 校验。"""
    def __init__(self):
        super().__init__()
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == 'script' and fields.get('src'):
            url = fields['src']
        elif tag == 'link' and fields.get('rel') in ('stylesheet', 'modulepreload'):
            url = fields['href']
        else:
            return
        require(url.startswith('/assets/') and FILE.fullmatch(url[1:]), 'unexpected entry asset')
        self.paths.add(url[1:])


def validate(directory, revision):
    """校验候选入口、版本、最小完整资源集与统计注入槽。"""
    raw = (directory / 'index.html').read_text(encoding='utf8')
    require(re.findall(r'<!--gateway-ui:([a-f0-9]{40})-->', raw) == [revision] and '<!--umami-->' in raw and
            '<!--Google Analytics-->' in raw, 'invalid UI identity or analytics markers')
    entry = Entry()
    entry.feed(raw)
    require(any(p.endswith('.js') for p in entry.paths) and any(p.endswith('.css') for p in entry.paths),
            'missing entry JS or CSS')
    return entry.paths


def stage(root, archive, expected, revision):
    """只接收普通静态文件，先放入独立版本目录；同名资源不得改变内容。"""
    require(REV.fullmatch(revision) and archive.is_file() and not archive.is_symlink() and
            0 < archive.stat().st_size <= MAX_BYTES and digest(archive) == expected, 'invalid web package')
    target = root / 'releases' / revision
    assets = root / 'assets'
    for d in (assets, target.parent):
        d.mkdir(exist_ok=True, mode=0o755)
        require(d.is_dir() and not d.is_symlink(), 'invalid web root')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        candidate = Path(tmp) / 'site'
        candidate.mkdir(mode=0o755)
        inventory = {}
        total = 0
        with tarfile.open(archive, 'r:gz') as tar:
            for member in tar:
                name = member.name
                total += member.size
                require(member.isfile() and FILE.fullmatch(name) and name not in inventory and
                        0 < member.size and total <= MAX_BYTES and len(inventory) < 2048, 'invalid asset')
                data = tar.extractfile(member).read()
                file = candidate / name
                file.parent.mkdir(exist_ok=True, mode=0o755)
                require(len(data) == member.size, 'truncated asset')
                file.write_bytes(data)
                file.chmod(0o644)
                inventory[name] = hashlib.sha256(data).hexdigest()
        require(validate(candidate, revision) <= inventory.keys(), 'incomplete entry')
        # 所有版本共享不可变资源，旧标签页不会因切换入口而丢失分块。
        for name, checksum in inventory.items():
            if not name.startswith('assets/'):
                continue
            dest = root / name
            if dest.exists():
                require(not dest.is_symlink() and digest(dest) == checksum, 'asset name collision')
            else:
                os.link(candidate / name, dest)
        if target.exists():
            require(read_inventory(target) == inventory, 'existing revision changed')
        else:
            (candidate / '.files.json').write_text(json.dumps(inventory, sort_keys=True))
            candidate.rename(target)
    return target


def read_inventory(target):
    """恢复时重验登记文件和浏览器实际读取的共享分块。"""
    require(target.is_dir() and not target.is_symlink(), 'release missing')
    files = json.loads((target / '.files.json').read_bytes())
    require(validate(target, target.name) <= files.keys(), 'incomplete registered release')
    for name, checksum in files.items():
        require(FILE.fullmatch(name), 'invalid inventory')
        path = (target.parent.parent if name.startswith('assets/') else target) / name
        require(not path.is_symlink() and digest(path) == checksum, 'registered asset changed')
    return files


def change(root, target):
    """只切换入口文件；新旧页面共用不可变分块，容器始终挂载同一父目录。"""
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        entry = Path(tmp) / 'index.html'
        entry.write_bytes((target / 'index.html').read_bytes())
        entry.chmod(0o644)
        os.replace(entry, root / 'index.html')


def container():
    """按唯一服务、回环端口与只读挂载确认目标；不读取容器环境。"""
    cid = subprocess.check_output(['docker', 'ps', '-q', '--no-trunc', '--filter',
                                   'label=com.docker.compose.service=newapi'], timeout=10, text=True).strip()
    require(re.fullmatch('[a-f0-9]{64}', cid), 'expected one running gateway')
    fmt = '[{{json .Mounts}},{{json .HostConfig.PortBindings}}]'
    mounts, ports = json.loads(subprocess.check_output(['docker', 'inspect', '-f', fmt, cid], timeout=10))
    require(any(m['Destination'] == MOUNT and m['Source'] == str(ROOT) and not m['RW'] for m in mounts)
            and ports.get('3000/tcp') == [{'HostIp': '127.0.0.1', 'HostPort': '13000'}], 'wrong gateway mount or port')
    return cid


def fetch(path):
    """经实际应用端口验证当前容器，无重定向、外网代理或凭据。"""
    return subprocess.check_output(['curl', '-fsS', '--noproxy', '*', '--connect-timeout', '3',
                                    '--max-time', '10', '-H', 'Host: api.pingxingxian.space',
                                    'http://127.0.0.1:13000/' + path], timeout=12)


def activate(root, target):
    """先验新分块和旧端点，再切入口；失败恢复上一批，禁止自动重启或更换镜像。"""
    page = (root / 'index.html').read_bytes()
    markers = re.findall(rb'<!--gateway-ui:([a-f0-9]{40})-->', page)
    require(len(markers) == 1, 'invalid prior release')
    current = root / 'releases' / markers[0].decode()
    require(page == (current / 'index.html').read_bytes(), 'prior entry drift')
    cid = container()
    read_inventory(current)
    files = read_inventory(target)
    require(f'<!--gateway-ui:{current.name}-->'.encode() in fetch(''), 'live identity mismatch')
    for name in validate(target, target.name):
        require(hashlib.sha256(fetch(name)).hexdigest() == files[name], 'gateway asset HTTP mismatch')
    require(container() == cid, 'gateway changed while staging')
    if target != current:
        change(root, target)
    try:
        require(f'<!--gateway-ui:{target.name}-->'.encode() in fetch('') and
                json.loads(fetch('api/status')).get('success') is True and container() == cid, 'gateway health failed')
    except Exception:
        change(root, current)
        require(f'<!--gateway-ui:{current.name}-->'.encode() in fetch(''), 'rollback unverified')
        raise
    print(json.dumps(dict(active=target.name, previous=current.name, restarted=False)))


def main():
    """首次仅准备挂载；之后发布和回退复用同一个校验与切换入口。"""
    import fcntl
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=('bootstrap', 'publish', 'rollback'))
    parser.add_argument('revision')
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--sha256')
    args = parser.parse_args()
    require(REV.fullmatch(args.revision) and ROOT.resolve(strict=True) == ROOT, 'invalid release root or revision')
    os.umask(0o022)
    with (ROOT / '.publish.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.operation == 'rollback':
            require(not args.archive and not args.sha256, 'rollback takes only the previous revision')
            activate(ROOT, ROOT / 'releases' / args.revision)
            return
        require(args.archive and args.sha256, 'archive and trusted digest required')
        if args.operation == 'bootstrap':
            require(not os.path.lexists(ROOT / 'index.html'), 'already initialized')
        target = stage(ROOT, args.archive, args.sha256, args.revision)
        if args.operation == 'bootstrap':
            change(ROOT, target)
            print('prepared only:', args.revision)
        else:
            activate(ROOT, target)


if __name__ == '__main__':
    main()
