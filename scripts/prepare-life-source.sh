#!/usr/bin/env bash
# 仅还原 life.2 对应源码供编译或手动开发测试；不接收外部下载地址，不发布制品。
set -euo pipefail
BASE=v0.13.2-pkce.16-life.1
VERSION=v0.13.2-pkce.16-life.2
mkdir source
curl -fsSL --connect-timeout 12 --max-time 120 --retry 2 "https://github.com/ixiaoyy/parallellines-new-api/releases/download/$BASE/new-api-$BASE-corresponding-source.tar.gz" -o base.tar.gz
echo "0c984a6da7537e653b732851dcd22cf63134f64c4ccf9524849c5e406954ae51  base.tar.gz" | sha256sum -c -
tar xzf base.tar.gz --strip-components=1 -C source
git apply --directory=source "releases/$VERSION/workspace-image.patch"
