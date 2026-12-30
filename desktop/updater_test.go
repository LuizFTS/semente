package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestNewerVersion(t *testing.T) {
	for _, c := range []struct {
		candidate, current string
		want               bool
	}{
		{"0.3.10", "0.3.9", true},
		{"0.4.0", "0.3.99", true},
		{"1.0.0", "0.9.9", true},
		{"0.3.9", "0.3.9", false},
		{"0.3.8", "0.3.9", false},
		{"0.3.10", "dev", false},
		{"latest", "0.3.9", false},
		{"0.3", "0.3.9", false},
	} {
		if got := newerVersion(c.candidate, c.current); got != c.want {
			t.Errorf("%s > %s: got %v", c.candidate, c.current, got)
		}
	}
}

func describe(name, content string) updateFile {
	sum := sha256.Sum256([]byte(content))
	return updateFile{Name: name, SHA256: hex.EncodeToString(sum[:]), Size: int64(len(content))}
}

// releases imitates the addresses of GitHub Releases and counts the downloads of each file.
func releases(t *testing.T, manifest updateManifest, files map[string]string) (string, map[string]int) {
	t.Helper()
	hits := map[string]int{}
	mux := http.NewServeMux()
	mux.HandleFunc("/latest/download/latest.json", func(w http.ResponseWriter, _ *http.Request) {
		_ = json.NewEncoder(w).Encode(manifest)
	})
	for name, content := range files {
		mux.HandleFunc("/download/v"+manifest.Version+"/"+name, func(w http.ResponseWriter, _ *http.Request) {
			hits[name]++
			_, _ = w.Write([]byte(content))
		})
	}
	srv := httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	return srv.URL, hits
}

func testUpdater(t *testing.T, url string) *updater {
	return &updater{current: "0.3.1", runtime: "abc", releases: url, dir: filepath.Join(t.TempDir(), "updates"), client: http.DefaultClient}
}

func TestUpdateIsDownloadedOnceAndMatchesTheRuntime(t *testing.T) {
	manifest := updateManifest{
		Version: "0.3.2", Runtime: "abc",
		Installer: describe("full.exe", "everything"), Update: describe("small.exe", "app"),
	}
	url, hits := releases(t, manifest, map[string]string{"full.exe": "everything", "small.exe": "app"})

	u := testUpdater(t, url)
	for range 2 { // the second time the app opens, the file is already there
		info, err := u.check(context.Background())
		if err != nil || info == nil || info.Version != "0.3.2" {
			t.Fatalf("got %v, %v", info, err)
		}
	}
	if hits["small.exe"] != 1 || hits["full.exe"] != 0 {
		t.Fatalf("downloads: %v", hits)
	}
	cmd, err := u.installCommand(`C:\Apps\Semente app\semente.exe`)
	if err != nil {
		t.Fatal(err)
	}
	if args := strings.Join(cmd.Args, "|"); !strings.Contains(args, `|/DIR=C:\Apps\Semente app|`) || !strings.Contains(args, "|/SILENT|") {
		t.Errorf("args: %s", args)
	}

	u.runtime = "older" // the libraries changed: the small update is not enough
	if _, err := u.check(context.Background()); err != nil || hits["full.exe"] != 1 {
		t.Fatalf("downloads: %v, %v", hits, err)
	}
	if err := os.WriteFile(filepath.Join(u.dir, "full.exe"), []byte("EVERYTHING"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := u.installCommand("semente.exe"); err == nil {
		t.Error("a file changed after the download must not run")
	}

	u.current = "0.3.2" // updated: nothing to offer and nothing left on disk
	if info, err := u.check(context.Background()); info != nil || err != nil {
		t.Fatalf("got %v, %v", info, err)
	}
	if _, err := os.Stat(u.dir); !os.IsNotExist(err) {
		t.Error("old downloads were kept")
	}
}

func TestBadUpdatesAreRefused(t *testing.T) {
	good := describe("small.exe", "app")
	for name, file := range map[string]updateFile{
		"other content": describe("small.exe", "ppa"),
		"longer":        describe("small.exe", "ap"),
		"outside path":  {Name: `..\small.exe`, SHA256: good.SHA256, Size: good.Size},
		"no hash":       {Name: "small.exe", Size: good.Size},
	} {
		url, _ := releases(t, updateManifest{Version: "0.3.2", Runtime: "abc", Update: file}, map[string]string{"small.exe": "app"})
		u := testUpdater(t, url)
		if info, err := u.check(context.Background()); err == nil || info != nil {
			t.Errorf("%s: accepted (%v)", name, info)
		}
		if left, _ := filepath.Glob(filepath.Join(u.dir, "*")); len(left) != 0 {
			t.Errorf("%s: left %v behind", name, left)
		}
	}
}
