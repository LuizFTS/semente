package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	goruntime "runtime"
	"strings"
	"sync"
	"syscall"

	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type AppInfo struct {
	Version     string `json:"version"`
	ProjectRoot string `json:"projectRoot"`
	PythonPath  string `json:"pythonPath"`
	Encoder     string `json:"encoder"`
	FFmpeg      bool   `json:"ffmpeg"`
	Ready       bool   `json:"ready"`
	// Optional engines found by the bridge; the installer leaves some out.
	Optional map[string]any `json:"optional"`
}

type TranscriptEdit struct {
	Index int    `json:"index"`
	Text  string `json:"text"`
}

type App struct {
	ctx          context.Context
	bridge       *pythonBridge
	infoMu       sync.RWMutex
	info         AppInfo
	mediaMu      sync.RWMutex
	sourcePath   string
	previewDir   string
	previewFiles map[string]string
	previewOrder []string
	mediaServer  *http.Server
	mediaBaseURL string
	mediaToken   string
	installed    bool     // running from the installer, not from the project folder
	updater      *updater // nil when this copy does not update itself
}

func NewApp() *App {
	a := &App{
		info:         AppInfo{Version: version},
		previewFiles: make(map[string]string),
	}
	// Python writes captions fonts, exact frames and proofs here; the media server reads them.
	if dir, err := os.MkdirTemp("", "semente-preview-*"); err == nil {
		a.previewDir = dir
	}
	a.bridge = newPythonBridge(a.handleBridgeEvent, a.previewDir)
	if root, err := findProjectRoot(); err == nil && bundledPython(root) != "" {
		a.installed = true
		useBundledPrograms(root)
		if version != "dev" {
			a.updater = newUpdater(root)
		}
	}
	return a
}

func (a *App) startMediaServer() error {
	a.mediaMu.Lock()
	defer a.mediaMu.Unlock()
	if a.mediaServer != nil {
		return nil
	}
	var buf [16]byte
	if _, err := rand.Read(buf[:]); err != nil {
		return err
	}
	token := hex.EncodeToString(buf[:])
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return fmt.Errorf("falha ao iniciar servidor de preview local: %w", err)
	}
	srv := &http.Server{Handler: a.mediaHandler(token)}
	a.mediaToken = token
	a.mediaServer = srv
	a.mediaBaseURL = "http://" + ln.Addr().String() + "/" + token
	go func() {
		_ = srv.Serve(ln)
	}()
	return nil
}

func (a *App) GetMediaBaseURL() string {
	_ = a.startMediaServer()
	a.mediaMu.RLock()
	defer a.mediaMu.RUnlock()
	return a.mediaBaseURL
}

func (a *App) startup(ctx context.Context) {
	a.ctx = ctx
	_ = a.startMediaServer()
	go a.checkForUpdate()
	go func() {
		if err := a.bridge.start(); err != nil {
			runtime.EventsEmit(a.ctx, "bridge:error", map[string]any{"message": err.Error()})
			return
		}
		a.infoMu.Lock()
		a.info.ProjectRoot = a.bridge.projectRoot
		a.info.PythonPath = a.bridge.pythonPath
		a.infoMu.Unlock()
	}()
}

func (a *App) showWindow(options.SecondInstanceData) {
	runtime.WindowUnminimise(a.ctx)
	runtime.WindowShow(a.ctx)
}

func (a *App) shutdown(_ context.Context) {
	a.bridge.stop()
	a.mediaMu.Lock()
	srv := a.mediaServer
	a.mediaServer = nil
	a.mediaBaseURL = ""
	a.mediaToken = ""
	dir := a.previewDir
	a.previewDir = ""
	a.previewFiles = make(map[string]string)
	a.previewOrder = nil
	a.mediaMu.Unlock()
	if srv != nil {
		_ = srv.Close()
	}
	if dir != "" {
		_ = os.RemoveAll(dir)
	}
}

func (a *App) handleBridgeEvent(evt map[string]any) {
	evType, _ := evt["type"].(string)
	if evType == "ready" {
		a.infoMu.Lock()
		a.info.Ready = true
		if version != "dev" {
			evt["version"] = version // the engine only knows the version it was written for
		}
		if v, ok := evt["version"].(string); ok {
			a.info.Version = v
		}
		if e, ok := evt["encoder"].(string); ok {
			a.info.Encoder = e
		}
		if ff, ok := evt["ffmpeg"].(bool); ok {
			a.info.FFmpeg = ff
		}
		if optional, ok := evt["optional"].(map[string]any); ok {
			a.info.Optional = optional
		}
		a.infoMu.Unlock()
	} else if evType == "analyzed" {
		if data, ok := evt["data"].(map[string]any); ok {
			if src, ok := data["source"].(map[string]any); ok {
				if p, ok := src["path"].(string); ok && p != "" {
					a.mediaMu.Lock()
					a.sourcePath = p
					a.mediaMu.Unlock()
				}
			}
		}
	}
	if a.ctx != nil && evType != "" {
		runtime.EventsEmit(a.ctx, "bridge:"+evType, evt)
	}
}

func contentType(path string) string {
	switch strings.ToLower(filepath.Ext(path)) {
	case ".mp4", ".m4v":
		return "video/mp4"
	case ".webm":
		return "video/webm"
	case ".mov":
		return "video/quicktime"
	case ".mkv":
		return "video/x-matroska"
	case ".avi":
		return "video/x-msvideo"
	case ".png":
		return "image/png"
	case ".wav":
		return "audio/wav"
	case ".ttf", ".otf", ".ttc":
		return "font/ttf"
	default:
		return "application/octet-stream"
	}
}

func serveLocalFile(w http.ResponseWriter, r *http.Request, path string) {
	if path == "" {
		http.NotFound(w, r)
		return
	}
	f, err := os.Open(path)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer f.Close()
	stat, err := f.Stat()
	if err != nil || stat.IsDir() {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", contentType(path))
	w.Header().Set("Accept-Ranges", "bytes")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Access-Control-Allow-Origin", "*")
	http.ServeContent(w, r, filepath.Base(path), stat.ModTime(), f)
}

func (a *App) mediaHandler(token string) http.Handler {
	prefix := "/" + token
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodOptions {
			w.Header().Set("Access-Control-Allow-Origin", "*")
			w.Header().Set("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "Range")
			w.WriteHeader(http.StatusNoContent)
			return
		}
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		switch r.URL.Path {
		case prefix + "/source":
			a.mediaMu.RLock()
			p := a.sourcePath
			a.mediaMu.RUnlock()
			serveLocalFile(w, r, p)
		case prefix + "/preview":
			id := r.URL.Query().Get("id")
			a.mediaMu.RLock()
			p := a.previewFiles[id]
			a.mediaMu.RUnlock()
			serveLocalFile(w, r, p)
		default:
			// Files generated by the engine: only plain names inside the preview folder.
			name, ok := strings.CutPrefix(r.URL.Path, prefix+"/cache/")
			a.mediaMu.RLock()
			dir := a.previewDir
			a.mediaMu.RUnlock()
			if !ok || dir == "" || name != filepath.Base(name) || strings.HasPrefix(name, ".") {
				http.NotFound(w, r)
				return
			}
			serveLocalFile(w, r, filepath.Join(dir, name))
		}
	})
}

func (a *App) GeneratePreview(start, end float64) (string, error) {
	if err := a.startMediaServer(); err != nil {
		return "", err
	}
	a.mediaMu.RLock()
	src := a.sourcePath
	baseURL := a.mediaBaseURL
	a.mediaMu.RUnlock()
	if src == "" {
		return "", errors.New("nenhum vídeo carregado para preview")
	}
	if start < 0 {
		start = 0
	}
	dur := end - start
	if dur <= 0.1 {
		return "", errors.New("intervalo inválido para preview")
	}
	if dur > 660 {
		dur = 660
	}

	a.mediaMu.RLock()
	dir := a.previewDir
	a.mediaMu.RUnlock()
	if dir == "" {
		return "", errors.New("falha ao criar pasta de preview")
	}

	var buf [8]byte
	if _, err := rand.Read(buf[:]); err != nil {
		return "", err
	}
	token := hex.EncodeToString(buf[:])
	outPath := filepath.Join(dir, token+".mp4")

	cmd := exec.Command(
		"ffmpeg",
		"-nostdin",
		"-y",
		"-v", "error",
		"-ss", fmt.Sprintf("%.3f", start),
		"-t", fmt.Sprintf("%.3f", dur),
		"-i", src,
		"-map", "0:v:0",
		"-map", "0:a:0?",
		"-vf", "scale='min(1280,iw)':-2",
		"-c:v", "libx264",
		"-preset", "ultrafast",
		"-crf", "26",
		"-g", "30", // seeking has to be immediate
		"-pix_fmt", "yuv420p",
		"-c:a", "aac",
		"-b:a", "96k",
		"-movflags", "+faststart",
		outPath,
	)
	if goruntime.GOOS == "windows" {
		cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	}
	if out, err := cmd.CombinedOutput(); err != nil {
		_ = os.Remove(outPath)
		msg := strings.TrimSpace(string(out))
		if msg == "" {
			msg = err.Error()
		}
		return "", fmt.Errorf("falha ao gerar preview: %s", msg)
	}

	a.mediaMu.Lock()
	a.previewFiles[token] = outPath
	a.previewOrder = append(a.previewOrder, token)
	// Keep at most 3 temporary preview clips on disk.
	for len(a.previewOrder) > 3 {
		old := a.previewOrder[0]
		a.previewOrder = a.previewOrder[1:]
		if oldPath, ok := a.previewFiles[old]; ok {
			_ = os.Remove(oldPath)
			delete(a.previewFiles, old)
		}
	}
	a.mediaMu.Unlock()

	return baseURL + "/preview?id=" + token, nil
}

func (a *App) GetAppInfo() AppInfo {
	a.infoMu.RLock()
	defer a.infoMu.RUnlock()
	return a.info
}

// Invoke sends a quick request to the engine and waits for its answer. It never waits for a
// running analysis or render.
func (a *App) Invoke(cmd string, payload map[string]any) (map[string]any, error) {
	req := map[string]any{}
	for k, v := range payload {
		req[k] = v
	}
	req["cmd"] = cmd
	resp, err := a.bridge.call(req)
	if err != nil {
		return nil, err
	}
	if data, ok := resp["data"].(map[string]any); ok {
		return data, nil
	}
	return map[string]any{}, nil
}

func (a *App) DefaultOutputDir() string {
	if a.installed {
		if videos := videosFolder(); videos != "" {
			return filepath.Join(videos, "Semente")
		}
	}
	a.infoMu.RLock()
	root := a.info.ProjectRoot
	a.infoMu.RUnlock()
	if root == "" {
		if r, err := findProjectRoot(); err == nil {
			root = r
		}
	}
	return filepath.Join(root, "output")
}

func (a *App) Render(req map[string]any) error {
	return a.startJob("render", req)
}

func (a *App) Translate(req map[string]any) error {
	return a.startJob("translate", req)
}

func (a *App) startJob(cmd string, req map[string]any) error {
	payload := map[string]any{}
	for k, v := range req {
		payload[k] = v
	}
	payload["cmd"] = cmd
	_, err := a.bridge.send(payload)
	return err
}

func (a *App) Cancel() error {
	_, err := a.bridge.send(map[string]any{"cmd": "cancel"})
	return err
}

func (a *App) UpdateTranscript(edits []TranscriptEdit) error {
	_, err := a.bridge.send(map[string]any{
		"cmd":   "update_transcript",
		"edits": edits,
	})
	return err
}

func (a *App) PickVideoFile() (string, error) {
	return runtime.OpenFileDialog(a.ctx, runtime.OpenDialogOptions{
		Title: "Escolher vídeo",
		Filters: []runtime.FileFilter{
			{DisplayName: "Vídeos (*.mp4, *.mkv, *.mov, *.avi, *.webm)", Pattern: "*.mp4;*.mkv;*.mov;*.avi;*.webm;*.m4v"},
			{DisplayName: "Todos os arquivos (*.*)", Pattern: "*.*"},
		},
	})
}

// ExportProject saves a whole project, video included, to a single file.
func (a *App) ExportProject(project, path string) error {
	return a.startJob("export_project", map[string]any{"project": project, "path": path})
}

func (a *App) ImportProject(path string) error {
	return a.startJob("import_project", map[string]any{"path": path})
}

var projectFilter = []runtime.FileFilter{{DisplayName: "Projeto do Semente (*.semente)", Pattern: "*.semente"}}

func (a *App) PickExportFile(name string) (string, error) {
	path, err := runtime.SaveFileDialog(a.ctx, runtime.SaveDialogOptions{
		Title:           "Exportar projeto",
		DefaultFilename: name,
		Filters:         projectFilter,
	})
	return withProjectExtension(path), err
}

func (a *App) PickProjectFile() (string, error) {
	return runtime.OpenFileDialog(a.ctx, runtime.OpenDialogOptions{Title: "Importar projeto", Filters: projectFilter})
}

func withProjectExtension(path string) string {
	if path != "" && !strings.EqualFold(filepath.Ext(path), ".semente") {
		path += ".semente"
	}
	return path
}

func (a *App) PickFolder(current string) (string, error) {
	if st, err := os.Stat(current); err != nil || !st.IsDir() {
		current = ""
	}
	return runtime.OpenDirectoryDialog(a.ctx, runtime.OpenDialogOptions{
		Title:            "Escolher pasta",
		DefaultDirectory: current,
	})
}

// PickClientFile asks for the OAuth client downloaded from Google Cloud.
func (a *App) PickClientFile() (string, error) {
	return runtime.OpenFileDialog(a.ctx, runtime.OpenDialogOptions{
		Title:   "Escolher o arquivo de acesso do Google",
		Filters: []runtime.FileFilter{{DisplayName: "Arquivo JSON (*.json)", Pattern: "*.json"}},
	})
}

func (a *App) PickFontFile() (string, error) {
	return runtime.OpenFileDialog(a.ctx, runtime.OpenDialogOptions{
		Title: "Escolher fonte",
		Filters: []runtime.FileFilter{
			{DisplayName: "Fontes (*.ttf, *.otf, *.ttc)", Pattern: "*.ttf;*.otf;*.ttc"},
			{DisplayName: "Todos os arquivos (*.*)", Pattern: "*.*"},
		},
	})
}

func (a *App) OpenFolder(path string) error {
	if path == "" {
		path = a.DefaultOutputDir()
	}
	target := path
	info, err := os.Stat(path)
	isFile := err == nil && !info.IsDir()
	if isFile {
		target = filepath.Dir(path)
	}
	_ = os.MkdirAll(target, 0o755)
	switch goruntime.GOOS {
	case "windows":
		if isFile {
			// Open the folder with the file already selected.
			return exec.Command("explorer", "/select,", filepath.Clean(path)).Start()
		}
		return exec.Command("explorer", target).Start()
	case "darwin":
		return exec.Command("open", target).Start()
	default:
		return exec.Command("xdg-open", target).Start()
	}
}
