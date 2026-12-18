// Package externalweb serves the mounted UI without embedding a release in Go.
package externalweb

import (
	"bytes"
	"errors"
	"io/fs"
	"net/http"
	"os"
	"path"
	"regexp"
	"strings"
	"time"
)

// Site 持有路由生命周期内的只读目录句柄。
type Site struct {
	http.Handler
	root *os.Root
}

// Close 在路由停止服务后释放目录句柄。
func (s *Site) Close() error { return s.root.Close() }

var revision = regexp.MustCompile("<!--gateway-ui:([a-f0-9]{40})-->")

// Open 固定父目录；入口缺失时拒绝启动，避免误报可用。
func Open(directory string, render func([]byte) []byte) (*Site, error) {
	root, err := os.OpenRoot(directory)
	if err != nil {
		return nil, err
	}
	if page, err := root.ReadFile("index.html"); err != nil || !revision.Match(page) {
		root.Close()
		return nil, errors.New("external web index unavailable")
	}
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		name := strings.TrimPrefix(r.URL.Path, "/")
		if (r.Method != http.MethodGet && r.Method != http.MethodHead) ||
			(name != "" && (!fs.ValidPath(strings.TrimSuffix(name, "/")) || strings.ContainsAny(name, "\\\x00"))) {
			http.NotFound(w, r)
			return
		}
		for _, part := range strings.Split(name, "/") {
			if strings.HasPrefix(part, ".") {
				http.NotFound(w, r)
				return
			}
		}
		// 带指纹的资源按原 URL 共享，旧标签页仍能请求上一版懒加载分块。
		asset := strings.HasPrefix(name, "assets/")
		var page []byte
		var marker [][]byte
		var readErr error
		if !asset {
			// 非指纹文件与入口取自同一版本。只允许根级公开文件，不对外暴露版本库。
			page, readErr = root.ReadFile("index.html")
			marker = revision.FindSubmatch(page)
			if readErr != nil || marker == nil {
				http.Error(w, "UI unavailable", http.StatusServiceUnavailable)
				return
			}
		}
		if name != "" && name != "index.html" && !strings.HasSuffix(name, "/") && (asset || !strings.Contains(name, "/")) {
			file := name
			if !asset {
				file = "releases/" + string(marker[1]) + "/" + name
			}
			f, openErr := root.Open(file)
			if openErr == nil {
				defer f.Close()
				info, statErr := f.Stat()
				if statErr != nil || !info.Mode().IsRegular() {
					http.NotFound(w, r)
					return
				}
				if asset {
					w.Header().Set("Cache-Control", "public, max-age=604800")
				}
				http.ServeContent(w, r, name, info.ModTime(), f)
				return
			}
			if !errors.Is(openErr, fs.ErrNotExist) {
				http.Error(w, "UI unavailable", http.StatusServiceUnavailable)
				return
			}
		}
		// 缺资源和保留的接口路径不能伪装成成功的 SPA 页面。
		switch strings.ToLower(path.Ext(name)) {
		case ".js", ".css", ".map", ".png", ".webp", ".woff", ".woff2", ".svg", ".ico", ".mjs":
			http.NotFound(w, r)
			return
		}
		if asset || name == "assets" {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		http.ServeContent(w, r, "index.html", time.Time{}, bytes.NewReader(render(page)))
	})
	return &Site{Handler: handler, root: root}, nil
}
