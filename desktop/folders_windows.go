package main

import "golang.org/x/sys/windows"

// videosFolder is the user's Videos folder, wherever they moved it to.
func videosFolder() string {
	path, err := windows.KnownFolderPath(windows.FOLDERID_Videos, 0)
	if err != nil {
		return ""
	}
	return path
}
