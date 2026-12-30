package main

import (
	"embed"
	"log"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	"github.com/wailsapp/wails/v2/pkg/options/windows"
)

//go:embed all:frontend/dist/frontend/browser
var assets embed.FS

func main() {
	app := NewApp()
	instance := "semente-82015bbe"
	if !app.installed {
		instance += "-dev" // the project folder can be used while the installed copy is open
	}

	err := wails.Run(&options.App{
		Title:           "Semente",
		Width:           1240,
		Height:          800,
		MinWidth:        980,
		MinHeight:       660,
		Frameless:       true,
		CSSDragProperty: "--wails-draggable",
		CSSDragValue:    "drag",
		AssetServer: &assetserver.Options{
			Assets: assets,
		},
		BackgroundColour: &options.RGBA{R: 12, G: 12, B: 14, A: 1},
		// Two copies would write to the same projects, and an update needs the files free.
		SingleInstanceLock: &options.SingleInstanceLock{
			UniqueId:               instance,
			OnSecondInstanceLaunch: app.showWindow,
		},
		OnStartup:  app.startup,
		OnShutdown: app.shutdown,
		Bind: []interface{}{
			app,
		},
		Windows: &windows.Options{
			WebviewIsTransparent: false,
			WindowIsTranslucent:  false,
			Theme:                windows.Dark,
		},
	})
	if err != nil {
		log.Fatal(err)
	}
}
