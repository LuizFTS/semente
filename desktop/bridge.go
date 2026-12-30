package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"syscall"
)

type pythonBridge struct {
	mu          sync.Mutex
	cmd         *exec.Cmd
	stdin       io.WriteCloser
	projectRoot string
	pythonPath  string
	onEvent     func(map[string]any)
	pendingMu   sync.Mutex
	pending     map[string]chan map[string]any
	nextID      int
	running     bool
	previewDir  string
}

func newPythonBridge(onEvent func(map[string]any), previewDir string) *pythonBridge {
	return &pythonBridge{
		onEvent:    onEvent,
		previewDir: previewDir,
		pending:    make(map[string]chan map[string]any),
	}
}

func findProjectRoot() (string, error) {
	// The executable's own folder first: an installed copy opened from inside the project
	// folder must still use its own engine.
	candidates := []string{}
	if exe, err := os.Executable(); err == nil {
		candidates = append(candidates, filepath.Dir(exe))
	}
	if wd, err := os.Getwd(); err == nil {
		candidates = append(candidates, wd)
	}
	for _, start := range candidates {
		dir := start
		for i := 0; i < 6; i++ {
			marker := filepath.Join(dir, "engine", "interfaces", "bridge.py")
			if st, err := os.Stat(marker); err == nil && !st.IsDir() {
				return dir, nil
			}
			parent := filepath.Dir(dir)
			if parent == dir {
				break
			}
			dir = parent
		}
	}
	return "", errors.New("não foi possível localizar engine/interfaces/bridge.py na árvore de diretórios")
}

// bundledPython is the Python that the installer puts next to the app ("" when running from the
// project folder).
func bundledPython(root string) string {
	py := filepath.Join(root, "runtime", "python", "python.exe")
	if st, err := os.Stat(py); err != nil || st.IsDir() {
		return ""
	}
	return py
}

// useBundledPrograms makes FFmpeg and Deno from the installer visible to the app and the engine.
func useBundledPrograms(root string) {
	bin := filepath.Join(root, "runtime", "bin")
	if st, err := os.Stat(bin); err == nil && st.IsDir() {
		_ = os.Setenv("PATH", bin+string(os.PathListSeparator)+os.Getenv("PATH"))
	}
}

func findPython(projectRoot string) string {
	if py := bundledPython(projectRoot); py != "" {
		return py
	}
	if runtime.GOOS == "windows" {
		venv := filepath.Join(projectRoot, ".venv", "Scripts", "python.exe")
		if _, err := os.Stat(venv); err == nil {
			return venv
		}
		if p, err := exec.LookPath("python"); err == nil {
			return p
		}
		return "python"
	}
	venv := filepath.Join(projectRoot, ".venv", "bin", "python")
	if _, err := os.Stat(venv); err == nil {
		return venv
	}
	if p, err := exec.LookPath("python3"); err == nil {
		return p
	}
	return "python3"
}

func (b *pythonBridge) start() error {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.running {
		return nil
	}

	root, err := findProjectRoot()
	if err != nil {
		return err
	}
	py := findPython(root)

	// UTF-8 as an option because the bundled Python ignores PYTHON* variables.
	cmd := exec.Command(py, "-X", "utf8", "-u", "-m", "engine.interfaces.bridge")
	cmd.Dir = root
	cmd.Env = os.Environ()
	if b.previewDir != "" {
		cmd.Env = append(cmd.Env, "SEMENTE_PREVIEW_DIR="+b.previewDir)
	}
	if runtime.GOOS == "windows" {
		cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	}

	stdin, err := cmd.StdinPipe()
	if err != nil {
		return fmt.Errorf("stdin pipe: %w", err)
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return fmt.Errorf("stdout pipe: %w", err)
	}
	stderr, err := cmd.StderrPipe()
	if err != nil {
		return fmt.Errorf("stderr pipe: %w", err)
	}

	if err := cmd.Start(); err != nil {
		return fmt.Errorf("falha ao iniciar bridge Python (%s): %w", py, err)
	}

	b.cmd = cmd
	b.stdin = stdin
	b.projectRoot = root
	b.pythonPath = py
	b.running = true

	go b.readStdout(stdout)
	go b.readStderr(stderr)
	go func() {
		_ = cmd.Wait()
		b.mu.Lock()
		b.running = false
		b.mu.Unlock()
		b.failAllPending("bridge Python encerrada")
		if b.onEvent != nil {
			b.onEvent(map[string]any{
				"type":    "log",
				"level":   "warn",
				"message": "Bridge Python finalizada.",
			})
		}
	}()

	return nil
}

func (b *pythonBridge) readStdout(r io.Reader) {
	scanner := bufio.NewScanner(r)
	// Allow large transcripts in a single JSON event line (up to 16 MB).
	scanner.Buffer(make([]byte, 64*1024), 16*1024*1024)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" {
			continue
		}
		var evt map[string]any
		if err := json.Unmarshal([]byte(line), &evt); err != nil {
			if b.onEvent != nil {
				b.onEvent(map[string]any{
					"type":    "log",
					"level":   "warn",
					"message": line,
				})
			}
			continue
		}

		if id, ok := evt["id"].(string); ok && id != "" {
			evType, _ := evt["type"].(string)
			if evType == "pong" || evType == "result" || evType == "probe" || evType == "error" {
				b.pendingMu.Lock()
				ch, exists := b.pending[id]
				if exists {
					delete(b.pending, id)
				}
				b.pendingMu.Unlock()
				if exists {
					ch <- evt
					close(ch)
					if evType != "error" {
						continue
					}
				}
			}
		}

		if b.onEvent != nil {
			b.onEvent(evt)
		}
	}
}

func (b *pythonBridge) readStderr(r io.Reader) {
	scanner := bufio.NewScanner(r)
	scanner.Buffer(make([]byte, 32*1024), 2*1024*1024)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" {
			continue
		}
		if b.onEvent != nil {
			b.onEvent(map[string]any{
				"type":    "log",
				"level":   "info",
				"message": line,
			})
		}
	}
}

func (b *pythonBridge) failAllPending(msg string) {
	b.pendingMu.Lock()
	defer b.pendingMu.Unlock()
	for id, ch := range b.pending {
		ch <- map[string]any{"type": "error", "id": id, "message": msg}
		close(ch)
		delete(b.pending, id)
	}
}

func (b *pythonBridge) send(payload map[string]any) (string, error) {
	if err := b.start(); err != nil {
		return "", err
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.stdin == nil || !b.running {
		return "", errors.New("bridge Python não está em execução")
	}

	b.nextID++
	id := fmt.Sprintf("req-%d", b.nextID)
	payload["id"] = id
	data, err := json.Marshal(payload)
	if err != nil {
		return "", err
	}
	if _, err := b.stdin.Write(append(data, '\n')); err != nil {
		return "", fmt.Errorf("erro ao enviar comando para bridge: %w", err)
	}
	return id, nil
}

func (b *pythonBridge) call(payload map[string]any) (map[string]any, error) {
	if err := b.start(); err != nil {
		return nil, err
	}
	b.mu.Lock()
	if b.stdin == nil || !b.running {
		b.mu.Unlock()
		return nil, errors.New("bridge Python não está em execução")
	}
	b.nextID++
	id := fmt.Sprintf("req-%d", b.nextID)
	payload["id"] = id
	ch := make(chan map[string]any, 1)
	b.pendingMu.Lock()
	b.pending[id] = ch
	b.pendingMu.Unlock()

	data, err := json.Marshal(payload)
	if err != nil {
		b.mu.Unlock()
		b.pendingMu.Lock()
		delete(b.pending, id)
		b.pendingMu.Unlock()
		return nil, err
	}
	_, err = b.stdin.Write(append(data, '\n'))
	b.mu.Unlock()
	if err != nil {
		b.pendingMu.Lock()
		delete(b.pending, id)
		b.pendingMu.Unlock()
		return nil, err
	}

	resp := <-ch
	if msg, failed := resp["error"].(string); failed {
		return nil, errors.New(msg)
	}
	if evType, _ := resp["type"].(string); evType == "error" {
		msg, _ := resp["message"].(string)
		return nil, errors.New(msg)
	}
	return resp, nil
}

func (b *pythonBridge) stop() {
	b.mu.Lock()
	if !b.running {
		b.mu.Unlock()
		return
	}
	stdin := b.stdin
	cmd := b.cmd
	b.mu.Unlock()

	if stdin != nil {
		_, _ = stdin.Write([]byte(`{"id":"shutdown","cmd":"quit"}` + "\n"))
		_ = stdin.Close()
	}
	if cmd != nil && cmd.Process != nil {
		_ = cmd.Process.Kill()
	}
}
