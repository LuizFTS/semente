package main

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	goruntime "runtime"
	"sync"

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
	ctx    context.Context
	bridge *pythonBridge
	infoMu sync.RWMutex
	info   AppInfo
}

func NewApp() *App {
	a := &App{
		info: AppInfo{Version: "0.2.0"},
	}
	a.bridge = newPythonBridge(a.handleBridgeEvent)
	return a
}

func (a *App) startup(ctx context.Context) {
	a.ctx = ctx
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
	}
	if a.ctx != nil && evType != "" {
		runtime.EventsEmit(a.ctx, "bridge:"+evType, evt)
	}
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
