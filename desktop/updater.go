package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

// Set by installer/build.py. A "dev" build never updates itself.
var (
	version     = "dev"
	releasesURL = "https://github.com/LuizFTS/semente/releases"
)

var (
	versionPattern = regexp.MustCompile(`^\d{1,6}\.\d{1,6}\.\d{1,6}$`)
	filePattern    = regexp.MustCompile(`^[\w.-]+\.exe$`)
)

type updateFile struct {
	Name   string `json:"name"`
	SHA256 string `json:"sha256"`
	Size   int64  `json:"size"`
}

// latest.json, published with every release.
type updateManifest struct {
	Version   string     `json:"version"`
	Runtime   string     `json:"runtime"`
	Installer updateFile `json:"installer"`
	Update    updateFile `json:"update"`
}

type UpdateInfo struct {
	Version string `json:"version"`
	Notes   string `json:"notes"`
}

// updater downloads new versions in the background. They are only installed when the user asks.
type updater struct {
	current  string // running version
	runtime  string // id of the installed runtime
	releases string
	dir      string
	client   *http.Client

	mu    sync.Mutex
	ready *UpdateInfo
	file  updateFile
}

func newUpdater(root string) *updater {
	cache, err := os.UserCacheDir()
	if err != nil {
		cache = os.TempDir()
	}
	id, _ := os.ReadFile(filepath.Join(root, "runtime", "id.txt"))
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.ResponseHeaderTimeout = 30 * time.Second
	return &updater{
		current:  version,
		runtime:  strings.TrimSpace(string(id)),
		releases: releasesURL,
		dir:      filepath.Join(cache, "Semente", "updates"),
		client:   &http.Client{Transport: transport},
	}
}

func newerVersion(candidate, current string) bool {
	if !versionPattern.MatchString(candidate) || !versionPattern.MatchString(current) {
		return false
	}
	a, b := strings.Split(candidate, "."), strings.Split(current, ".")
	for i := range a {
		x, _ := strconv.Atoi(a[i])
		y, _ := strconv.Atoi(b[i])
		if x != y {
			return x > y
		}
	}
	return false
}

// check leaves a newer version, if there is one, downloaded and verified. Returns nil otherwise.
func (u *updater) check(ctx context.Context) (*UpdateInfo, error) {
	manifest, err := u.manifest(ctx)
	if err != nil {
		return nil, err
	}
	if !newerVersion(manifest.Version, u.current) {
		_ = os.RemoveAll(u.dir) // whatever was downloaded is already installed
		return nil, nil
	}
	file := manifest.Installer
	if manifest.Runtime != "" && manifest.Runtime == u.runtime {
		file = manifest.Update
	}
	if !filePattern.MatchString(file.Name) || len(file.SHA256) != 64 || file.Size <= 0 {
		return nil, errors.New("latest.json inválido")
	}
	if err := u.download(ctx, manifest.Version, file); err != nil {
		return nil, err
	}
	info := &UpdateInfo{Version: manifest.Version, Notes: u.releases + "/tag/v" + manifest.Version}
	u.mu.Lock()
	u.ready, u.file = info, file
	u.mu.Unlock()
	return info, nil
}

func (u *updater) get(ctx context.Context, url string) (*http.Response, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	res, err := u.client.Do(req)
	if err != nil {
		return nil, err
	}
	if res.StatusCode != http.StatusOK {
		res.Body.Close()
		return nil, fmt.Errorf("%s: %s", url, res.Status)
	}
	return res, nil
}

func (u *updater) manifest(ctx context.Context) (*updateManifest, error) {
	ctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	res, err := u.get(ctx, u.releases+"/latest/download/latest.json")
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	var m updateManifest
	if err := json.NewDecoder(io.LimitReader(res.Body, 64*1024)).Decode(&m); err != nil {
		return nil, err
	}
	return &m, nil
}

func (u *updater) download(ctx context.Context, version string, file updateFile) error {
	path := filepath.Join(u.dir, file.Name)
	if verifyFile(path, file) == nil {
		return nil // downloaded the last time the app was open
	}
	if err := os.RemoveAll(u.dir); err != nil {
		return err
	}
	if err := os.MkdirAll(u.dir, 0o755); err != nil {
		return err
	}
	res, err := u.get(ctx, u.releases+"/download/v"+version+"/"+file.Name)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	partial := path + ".partial"
	out, err := os.Create(partial)
	if err != nil {
		return err
	}
	_, err = io.Copy(out, io.LimitReader(res.Body, file.Size+1))
	if closeErr := out.Close(); err == nil {
		err = closeErr
	}
	if err == nil {
		err = verifyFile(partial, file)
	}
	if err != nil {
		_ = os.Remove(partial)
		return err
	}
	return os.Rename(partial, path)
}

func verifyFile(path string, want updateFile) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	hash := sha256.New()
	size, err := io.Copy(hash, f)
	if err != nil {
		return err
	}
	if size != want.Size || !strings.EqualFold(hex.EncodeToString(hash.Sum(nil)), want.SHA256) {
		return errors.New("a atualização baixada está incompleta ou foi alterada")
	}
	return nil
}

// installCommand runs the downloaded installer: it waits for this process to end, replaces the
// files and opens the app again.
func (u *updater) installCommand(exe string) (*exec.Cmd, error) {
	u.mu.Lock()
	ready, file := u.ready, u.file
	u.mu.Unlock()
	if ready == nil {
		return nil, errors.New("nenhuma atualização pronta")
	}
	path := filepath.Join(u.dir, file.Name)
	if err := verifyFile(path, file); err != nil {
		return nil, err
	}
	return exec.Command(
		path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
		"/DIR="+filepath.Dir(exe),
		"/WAITPID="+strconv.Itoa(os.Getpid()),
		"/RELAUNCH="+exe,
		"/LOG="+filepath.Join(u.dir, "install.log"),
	), nil
}

func (a *App) checkForUpdate() {
	if a.updater == nil {
		return
	}
	info, err := a.updater.check(a.ctx)
	if err != nil {
		// Offline or GitHub down: try again the next time the app opens.
		runtime.LogWarningf(a.ctx, "atualização: %v", err)
		return
	}
	if info != nil {
		runtime.EventsEmit(a.ctx, "update:ready", info)
	}
}

// GetUpdate returns the version waiting for a restart, if any.
func (a *App) GetUpdate() *UpdateInfo {
	if a.updater == nil {
		return nil
	}
	a.updater.mu.Lock()
	defer a.updater.mu.Unlock()
	return a.updater.ready
}

// RestartToUpdate closes the app, installs the new version and opens it again.
func (a *App) RestartToUpdate() error {
	if a.updater == nil {
		return errors.New("esta cópia não se atualiza sozinha")
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	cmd, err := a.updater.installCommand(exe)
	if err != nil {
		return err
	}
	if err := cmd.Start(); err != nil {
		return fmt.Errorf("não foi possível iniciar a atualização: %w", err)
	}
	runtime.Quit(a.ctx)
	return nil
}
