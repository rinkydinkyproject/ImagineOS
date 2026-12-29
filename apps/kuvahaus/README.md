# KuvaHaus

**KuvaHaus** is a clean-room, open-source, unified photography workstation engineered around a **32-bit floating-point linear Rec.2020** non-destructive imaging pipeline and an **adaptive Qt 6 Quick (QML)** interface for Linux desktop, tablets, Android, and iOS/iPadOS.

## Unified Seven-Studio Architecture

Every persona edits the **same live non-destructive document** (`EditDocument`) with a shared Undo/Redo history stack, `.khsidecar` JSON recipes, and live RGB/Luminance histogram without flattening or exporting intermediate files:

1. **Library Studio (DAM)** — SQLite3 catalog indexing, folder scanning, star ratings (0–5), pick/reject flags, color labels, projects, EXIF/camera/lens search, and live filmstrip.
2. **RawLab Studio** — LibRaw Bayer/X-Trans linear decoding (AHD/DCB/DHT/AAHD), dead/hot pixel removal, clean-room multi-scale à-trous Wavelet + Non-Local Means hybrid denoising (+ optional ONNX Runtime neural denoiser plugin hook), Lensfun open optical distortion/TCA/vignetting correction, purple-fringe suppression, radial Richardson-Lucy optical sharpness deconvolution, and 16-bit Linear DNG export.
3. **Develop Studio** — White balance (Planckian Kelvin + Tint), Exposure EV, Adaptive Lighting (He et al. guided-filter dynamic range optimizer), Atmospheric Dehaze (Dark Channel Prior + Guided Filter), Selective Tone (Highlights/Midtones/Shadows/Whites/Blacks), Contrast/Microcontrast/Fine Contrast, 8-band HSL Color Wheel with Hue Uniformity, interactive Fritsch-Carlson monotone Tone Curves (Master + R/G/B), 3D `.cube` LUT loader, frequency-separated Heal/Clone Retouch stamps, LittleCMS2 ICC Soft Proofing, and **ChromaPoint** local adjustments (CIELAB-selective radial control points, negative protection points, control lines, radial/luminosity/hue/brush masks).
4. **Analog Studio** — 19 clean-room mathematically modeled film emulsions (Color Negative, Color Slide, Instant, Panchromatic/Orthochromatic/Infrared B&W), physically-inspired luminance-modulated multi-scale silver grain, spectral B&W lens filters, chemical & split toning, creative & blur vignettes, light leaks, and 6 darkroom/sprocket film frames.
5. **Geometry Studio** — Sobel Auto-Horizon leveler, 90° rotation & flips, Vertical/Horizontal Keystone Homography + 4-point projective DLT solver, Smart Auto-Crop, Cylindrical/Panini & Spherical **Edge Projection Fix** wide-angle correction, 5×5 **FlexGrid** warp grid, and variable-axis **Miniature Tilt-Shift** bokeh plane.
6. **FX Studio** — Seven modular creative engines unified non-destructively:
   - **FilterRack** (16 stackable creative filters with per-node opacity & parameters)
   - **MonoLab** (Dedicated B&W darkroom with interactive Zone System 0–X live canvas overlay)
   - **RetroLab** (Classic/Toy/Wet-Plate cameras, Petzval bokeh, motion blur, chromatic edge shift, dirt & scratches)
   - **PointGrade** (Direct on-canvas CIELAB-selective control points)
   - **NoiseLab** (Automatic flat-patch Laplacian noise profiling + dual luma/chroma bilateral reduction)
   - **FocusLab** (RAW Pre-Sharpener + Display/Inkjet/Continuous-Tone/Halftone/Hybrid Output Sharpener)
   - **HDRLab** (Single-image bilateral tone mapping + CLI multi-exposure Debevec/Ward-MTB HDR bracket merge)
7. **Export Studio** — Multi-format export (JPEG, 8/16-bit PNG, 8/16-bit TIFF, 16-bit Linear DNG, WebP, JPEG XL, AVIF, HEIF), ICC color profile conversion (sRGB, Display P3, Wide Print RGB (D65), Rec.2020), Lanczos3 resizing, and non-destructive watermarking.

## Building & Packaging

### Native Linux Build & Test
```bash
cmake --preset linux-release
cmake --build --preset linux-release -j
ctest --test-dir build/linux-release --output-on-failure
```

### Multi-Distro & Universal Linux Packaging
- **Debian / Ubuntu (`.deb`)**: `cd build/linux-release && cpack -G DEB` (or `dpkg-buildpackage` with `packaging/debian/`)
- **Arch / CachyOS (`.pkg.tar.zst`)**: `cd packaging/arch && makepkg -f`
- **Fedora / RHEL / openSUSE (`.rpm`)**: `rpmbuild -ba packaging/rpm/kuvahaus.spec` or `cpack -G RPM`
- **Flatpak**: `flatpak-builder --user --install --force-clean build-flatpak packaging/flatpak/org.kuvahaus.KuvaHaus.yml`
- **AppImage**: `./packaging/appimage/build-appimage.sh build/linux-release`
- **Nix Flake**: `nix build` / `nix run` / `nix develop` (from `flake.nix`)

### Android & iOS / iPadOS
- **Android (ARM64 Phone & Tablet)**: `cmake --preset android-arm64 && cmake --build --preset android-arm64` (uses `platforms/android/AndroidManifest.xml`)
- **iOS / iPadOS Universal**: `cmake --preset ios-arm64 && cmake --build --preset ios-arm64` (uses `platforms/ios/Info.plist`)
- Use the top bar layout selector (`Auto UI / Desktop / Tablet / Mobile`) or `--layout tablet|mobile` to test adaptive touch layouts directly on Linux.
