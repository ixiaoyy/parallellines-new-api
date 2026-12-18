package externalweb

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// 在同一个 handler 上替换入口、回退、读取历史分块；不启动数据库或模型。
func TestSwitch(t *testing.T) {
	dir := t.TempDir()
	rev := strings.Repeat("a", 40)
	for _, folder := range []string{"releases/" + rev, "assets"} {
		if err := os.MkdirAll(filepath.Join(dir, folder), 0755); err != nil {
			t.Fatal(err)
		}
	}
	render := func(page []byte) []byte { return append(page, "-analytics"...) }
	if _, err := Open(dir, render); err == nil {
		t.Fatal("missing index accepted")
	}
	write := func(name, body string) {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0644); err != nil {
			t.Fatal(err)
		}
	}
	marker := "<!--gateway-ui:" + rev + "-->"
	write("index.html", marker+"first")
	write("releases/"+rev+"/logo.png", "logo")
	write("assets/_old.js", "chunk")
	site, err := Open(dir, render)
	if err != nil {
		t.Fatal(err)
	}
	defer site.Close()
	check := func(url string, code int, body string) {
		t.Helper()
		w := httptest.NewRecorder()
		site.ServeHTTP(w, httptest.NewRequest(http.MethodGet, url, nil))
		if w.Code != code || !strings.Contains(w.Body.String(), body) {
			t.Fatalf("%s: %d %s", url, w.Code, w.Body)
		}
	}
	check("/console?tab=1", 200, "first-analytics")
	check("/logo.png", 200, "logo")
	write("index.html", marker+"second")
	check("/", 200, "second-analytics")
	check("/assets/_old.js", 200, "chunk")
	check("/assets/no.js", 404, "404")
	check("/missing.css", 404, "404")
	check("/../assets/_old.js", 404, "404")
	write("index.html", marker+"first")
	check("/index.html", 200, "first-analytics")
}
