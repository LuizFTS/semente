package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestMediaServerOnlyServesPreviewFiles(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "preview")
	if err := os.Mkdir(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	for path, content := range map[string]string{
		filepath.Join(dir, "view-1.png"):  "ok",
		filepath.Join(dir, ".hidden"):     "no",
		filepath.Join(root, "secret.txt"): "no",
	} {
		if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	a := &App{previewDir: dir, previewFiles: map[string]string{}}
	h := a.mediaHandler("tok")
	for path, want := range map[string]int{
		"/tok/cache/view-1.png":      http.StatusOK,
		"/tok/cache/nope.png":        http.StatusNotFound,
		"/tok/cache/.hidden":         http.StatusNotFound,
		"/tok/cache/../secret.txt":   http.StatusNotFound,
		"/tok/cache/..%2fsecret.txt": http.StatusNotFound,
		"/tok/cache/..%5csecret.txt": http.StatusNotFound,
		"/tok/cache/":                http.StatusNotFound,
		"/wrong/cache/view-1.png":    http.StatusNotFound,
		"/tok/source":                http.StatusNotFound,
	} {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
		if rec.Code != want {
			t.Errorf("%s: got %d, want %d", path, rec.Code, want)
		}
	}
}

func TestExportedProjectsAlwaysHaveTheExtension(t *testing.T) {
	for path, want := range map[string]string{"": "", "a": "a.semente", "a.b": "a.b.semente", "a.SEMENTE": "a.SEMENTE"} {
		if got := withProjectExtension(path); got != want {
			t.Errorf("%q: got %q, want %q", path, got, want)
		}
	}
}
