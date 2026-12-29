# Super Dream Wallpaper Studio

**Turn any video or GIF into a living Windows wallpaper — while your desktop icons stay exactly where they are.**

Runs locally. Never moves or deletes your original files. One click restores your original wallpaper.

**[Download for Windows](https://github.com/mujeremy252-hub/super-dream-wallpaper-studio/releases/latest)** · [All releases](https://github.com/mujeremy252-hub/super-dream-wallpaper-studio/releases)

![Super Dream Wallpaper Studio console](docs/images/hero-console-en.png)

---

## Why it feels native

On Windows 10/11, desktop icons live in a layer above the wallpaper. Super Dream Wallpaper Studio plays your media in a Chromium window that is embedded **behind** that icon layer — so the wallpaper moves, but your icons, clicks, and desktop workflow remain in front and fully interactive.

When you release the wallpaper, the playback layer is hidden and the desktop is repainted so your original wallpaper reappears. The app does not replace your static system wallpaper setting.

## Features

- **Video & GIF support** — MP4, WebM, MOV, MKV, AVI, and animated GIF.
- **Drag, drop, or pick** — drag files straight into the window or use the built-in file picker; add several at once and browse them in the Library.
- **Single view or media library** — work with one clip, or collect multiple items and switch between them.
- **Live playback controls**
  - Loop on/off
  - Optional audio (muted by default)
  - Fade when switching media
  - Fit modes: **Crop fill**, **Fit inside**, and **Stretch**
- **Apply / Reapply / Release & restore** — switch clips immediately and restore the desktop without touching your original media files.
- **Start with Windows** — an optional background watcher restores the active wallpaper after login.
- **Closing the console does not stop playback** — the wallpaper keeps running; reopen the studio to change or release it.
- **English and Simplified Chinese UI** — switch languages from the console.
- **Local-first** — media is served only through a loopback (`127.0.0.1`) service. Your original files are never moved or deleted. Files imported from the picker or drag-and-drop are copied into a local in-app library; items registered by absolute path are read in place.

## How media is stored

Settings and the media index (name, type, size, and location) are kept in:

```
%LOCALAPPDATA%\DreamCubeStudio\config.json
```

Files added with the built-in picker or by drag-and-drop are copied into:

```
%LOCALAPPDATA%\DreamCubeStudio\library
```

Your original files stay exactly where they are and are never moved or deleted. Removing an imported item from the library also removes its copy inside the app library; an item registered from an external path only removes that registration and never deletes the source file. Releasing the wallpaper stops playback and restores the desktop — it does **not** uninstall the app.

## Download for Windows

Get the latest build from the [Releases page](https://github.com/mujeremy252-hub/super-dream-wallpaper-studio/releases/latest).

1. Download the latest `SuperDreamWallpaperStudio-<version>.exe` asset (for example `SuperDreamWallpaperStudio-1.0.1.exe`).
2. Double-click it to run — no Python installation is required.
3. If Windows shows a SmartScreen prompt (the executable is not code-signed yet), click **More info** and then **Run anyway**.
4. Click **Add media**, or simply drag a video/GIF into the window, then click **Apply as wallpaper**. Use **Release & restore** to bring your original wallpaper back.

Windows 10 or Windows 11 and Microsoft Edge (Chromium) are required.

The SHA256 checksum of each build is listed in its [release notes](https://github.com/mujeremy252-hub/super-dream-wallpaper-studio/releases).

## Run from source

If you prefer to run the source directly:

- Windows 10/11 with Microsoft Edge (Chromium)
- Python 3.10+ (the core uses the Python standard library; no third-party packages are required)

```powershell
python studio.py
```

The console opens in its own Edge app window.

## Current status

**v1.0.1**

- Fixed adding media from the packaged build: drag-and-drop and the in-app file picker now import files reliably into a local library instead of depending on the native dialog.
- Removing an imported item also cleans up its copy in the app library; external source files are still never deleted.

**Included in v1.0.0**

- Desktop-layer embedding and one-click release/restore
- Video/GIF playback with loop, audio, fade, and fit controls
- Single-media workflow and a multi-item library
- Optional sign-in start and background watcher
- Bilingual English / Simplified Chinese interface
- Portable Windows executable

**On the roadmap**

- Code signing, an optional installer/uninstaller, and auto-update
- Seamless crossfade between clips
- Playlist / multi-item rotation
- Per-monitor and scheduling options

## Privacy

All processing happens on your machine. Imported media is copied into the local app library and exposed only to the local console/player over loopback; path-registered items are read in place. Nothing is uploaded to any server.
