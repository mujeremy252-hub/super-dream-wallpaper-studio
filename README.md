# Super Dream Wallpaper Studio

**Turn any video or GIF into a living Windows wallpaper — while your desktop icons stay exactly where they are.**

Runs locally. Never deletes your files. One click restores your original wallpaper.

**[Download for Windows](https://github.com/mujeremy252-hub/super-dream-wallpaper-studio/releases/latest)** · [All releases](https://github.com/mujeremy252-hub/super-dream-wallpaper-studio/releases)

![Super Dream Wallpaper Studio console](docs/images/hero-console-en.png)

---

## Why it feels native

On Windows 10/11, desktop icons live in a layer above the wallpaper. Super Dream Wallpaper Studio plays your media in a Chromium window that is embedded **behind** that icon layer — so the wallpaper moves, but your icons, clicks, and desktop workflow remain in front and fully interactive.

When you release the wallpaper, the playback layer is hidden and the desktop is repainted so your original wallpaper reappears. The app does not replace your static system wallpaper setting.

## Features

- **Video & GIF support** — MP4, WebM, MOV, MKV, and animated GIF.
- **Live playback controls**
  - Loop on/off
  - Optional audio (muted by default)
  - Fade when switching media
  - Fit modes: **Crop fill**, **Fit inside**, and **Stretch**
- **Single picker or media library** — open one file, or add several and browse them in the Library.
- **Apply / Reapply / Release & restore** — switch clips immediately and restore the desktop without touching your media files.
- **Start with Windows** — an optional background watcher restores the active wallpaper after login.
- **Closing the console does not stop playback** — the wallpaper keeps running; reopen the studio to change or release it.
- **English and Simplified Chinese UI** — switch languages from the console.
- **Local-first** — media is served only through a loopback (`127.0.0.1`) service. Original files are never copied, moved, or deleted; the app stores their paths and your settings locally.

## How media is stored

The studio only records each file's location, name, type, and size in:

```
%LOCALAPPDATA%\DreamCubeStudio\config.json
```

Removing an item from the library removes its registration only. Releasing the wallpaper stops playback and restores the desktop — it does **not** delete the source files or uninstall the app.

## Download for Windows

Get the latest build from the [Releases page](https://github.com/mujeremy252-hub/super-dream-wallpaper-studio/releases/latest).

1. Download `SuperDreamWallpaperStudio-1.0.0.exe`.
2. Double-click it to run — no Python installation is required.
3. If Windows shows a SmartScreen prompt (the executable is not code-signed yet), click **More info** and then **Run anyway**.
4. Click **Add media**, choose a clip, and click **Apply as wallpaper**. Use **Release & restore** to bring your original wallpaper back.

Windows 10 or Windows 11 and Microsoft Edge (Chromium) are required.

You can also verify the download with its SHA256 checksum listed in the [release notes](https://github.com/mujeremy252-hub/super-dream-wallpaper-studio/releases).

## Run from source

If you prefer to run the source directly:

- Windows 10/11 with Microsoft Edge (Chromium)
- Python 3.10+ (the core uses the Python standard library; no third-party packages are required)

```powershell
python studio.py
```

The console opens in its own Edge app window.

## Current status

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

All processing happens on your machine. Media is read from local paths and exposed only to the local console/player over loopback. Nothing is uploaded by the wallpaper engine.
