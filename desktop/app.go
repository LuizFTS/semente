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

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

type AppInfo struct {
	Version     string `json:"version"`
	ProjectRoot string `json:"projectRoot"`
	PythonPath  string `json:"pythonPath"`
	Encoder     string `json:"encoder"`
	FFmpeg      bool   `json:"ffmpeg"`
	Ready       bool   `json:"ready"`
}

type ManualRange struct {
	Start string `json:"start"`
	End   string `json:"end"`
}

type AnalyzeRequest struct {
	Source   string         `json:"source"`
	Output   string         `json:"output"`
	Settings map[string]any `json:"settings"`
	Manual   *ManualRange   `json:"manual"`
	Range    *ManualRange   `json:"range"`
}

type ClipPayload struct {
	Start       float64  `json:"start"`
	End         float64  `json:"end"`
	Title       string   `json:"title"`
	Reason      string   `json:"reason"`
	Score       float64  `json:"score"`
	Description string   `json:"description"`
	Hashtags    []string `json:"hashtags"`
}

type RenderRequest struct {
	Clips    []ClipPayload  `json:"clips"`
	Output   string         `json:"output"`
	Settings map[string]any `json:"settings"`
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
}

func NewApp() *App {
	a := &App{
		info:         AppInfo{Version: "0.2.0"},
		previewFiles: make(map[string]string),
	}
	a.bridge = newPythonBridge(a.handleBridgeEvent)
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
		if v, ok := evt["version"].(string); ok {
			a.info.Version = v
		}
		if e, ok := evt["encoder"].(string); ok {
			a.info.Encoder = e
		}
		if ff, ok := evt["ffmpeg"].(bool); ok {
			a.info.FFmpeg = ff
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

func videoContentType(path string) string {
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
	default:
		return "application/octet-stream"
	}
}

func serveLocalVideo(w http.ResponseWriter, r *http.Request, path string) {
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
	w.Header().Set("Content-Type", videoContentType(path))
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
			serveLocalVideo(w, r, p)
		case prefix + "/preview":
			id := r.URL.Query().Get("id")
			a.mediaMu.RLock()
			p := a.previewFiles[id]
			a.mediaMu.RUnlock()
			serveLocalVideo(w, r, p)
		default:
			http.NotFound(w, r)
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
	if dur > 180 {
		dur = 180
	}

	a.mediaMu.Lock()
	if a.previewDir == "" {
		dir, err := os.MkdirTemp("", "semente-preview-*")
		if err != nil {
			a.mediaMu.Unlock()
			return "", fmt.Errorf("falha ao criar pasta de preview: %w", err)
		}
		a.previewDir = dir
	}
	dir := a.previewDir
	a.mediaMu.Unlock()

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
		"-vf", "scale='min(640,iw)':-2",
		"-c:v", "libx264",
		"-preset", "ultrafast",
		"-crf", "30",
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

func (a *App) GetSettings() (map[string]any, error) {
	resp, err := a.bridge.call(map[string]any{"cmd": "get_settings"})
	if err != nil {
		return nil, err
	}
	if data, ok := resp["data"].(map[string]any); ok {
		return data, nil
	}
	return map[string]any{}, nil
}

func (a *App) DefaultOutputPath() string {
	a.infoMu.RLock()
	root := a.info.ProjectRoot
	a.infoMu.RUnlock()
	if root == "" {
		if r, err := findProjectRoot(); err == nil {
			root = r
		}
	}
	if root == "" {
		return filepath.Join("output", "short_con_subs.mp4")
	}
	return filepath.Join(root, "output", "short_con_subs.mp4")
}

func (a *App) Analyze(req AnalyzeRequest) error {
	payload := map[string]any{
		"cmd":      "analyze",
		"source":   req.Source,
		"output":   req.Output,
		"settings": req.Settings,
	}
	if req.Manual != nil {
		payload["manual"] = req.Manual
	}
	if req.Range != nil {
		payload["range"] = req.Range
	}
	_, err := a.bridge.send(payload)
	return err
}

func (a *App) Render(req RenderRequest) error {
	payload := map[string]any{
		"cmd":      "render",
		"clips":    req.Clips,
		"output":   req.Output,
		"settings": req.Settings,
	}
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

func (a *App) PickSaveFile(defaultName string) (string, error) {
	if defaultName == "" {
		defaultName = filepath.Join("output", "short_con_subs.mp4")
	}
	return runtime.SaveFileDialog(a.ctx, runtime.SaveDialogOptions{
		Title:           "Salvar Short como",
		DefaultFilename: filepath.Base(defaultName),
		Filters: []runtime.FileFilter{
			{DisplayName: "Vídeo MP4 (*.mp4)", Pattern: "*.mp4"},
		},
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
		path = a.DefaultOutputPath()
	}
	target := path
	info, err := os.Stat(path)
	if err != nil || !info.IsDir() {
		target = filepath.Dir(path)
	}
	_ = os.MkdirAll(target, 0o755)
	switch goruntime.GOOS {
	case "windows":
		return exec.Command("explorer", target).Start()
	case "darwin":
		return exec.Command("open", target).Start()
	default:
		return exec.Command("xdg-open", target).Start()
	}
}
