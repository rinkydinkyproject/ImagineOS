pragma Singleton
import QtQuick

QtObject {
    readonly property color bgBase: "#0E1015"
    readonly property color bgPanel: "#161922"
    readonly property color bgCard: "#1D222D"
    readonly property color bgElevated: "#262C3B"
    readonly property color borderSubtle: "#2D3446"
    readonly property color borderBright: "#3E4861"

    readonly property color textPrimary: "#F3F5F9"
    readonly property color textSecondary: "#A0AABB"
    readonly property color textMuted: "#6B7689"

    readonly property color accentLibrary: "#6366F1"
    readonly property color accentRawLab: "#06B6D4"
    readonly property color accentDevelop: "#F59E0B"
    readonly property color accentAnalog: "#EC4899"
    readonly property color accentGeometry: "#10B981"
    readonly property color accentFxStudio: "#A855F7"
    readonly property color accentArtsyIntel: "#2DD4BF"
    readonly property color accentExport: "#3B82F6"

    function personaColor(idx) {
        switch (idx) {
            case 0: return accentLibrary
            case 1: return accentRawLab
            case 2: return accentDevelop
            case 3: return accentAnalog
            case 4: return accentGeometry
            case 5: return accentFxStudio
            case 6: return accentArtsyIntel
            case 7: return accentExport
            default: return accentDevelop
        }
    }

    function personaName(idx) {
        switch (idx) {
            case 0: return "Library"
            case 1: return "RawLab"
            case 2: return "Develop"
            case 3: return "Analog"
            case 4: return "Geometry"
            case 5: return "FX Studio"
            case 6: return "ArtsyIntel"
            case 7: return "Export"
            default: return "Develop"
        }
    }

    function personaTagline(idx) {
        switch (idx) {
            case 0: return "DAM Catalog • Ratings • Projects"
            case 1: return "Deep Hybrid Denoise • Lensfun Optics • Deconvolution"
            case 2: return "Wide-Gamut RAW • Adaptive Lighting • ChromaPoint Masks"
            case 3: return "Film Emulations • Silver Grain • Darkroom Frames"
            case 4: return "Keystone • Edge Projection Fix • FlexGrid • Tilt-Shift"
            case 5: return "FilterRack • MonoLab • RetroLab • PointGrade • NoiseLab • HDR"
            case 6: return "ChatGPT • Gemini • Claude • Local LLMs • Web Drop-In • Cost Meter"
            case 7: return "Linear DNG • TIFF16 • JXL • AVIF • WebP • Watermark"
            default: return ""
        }
    }
}
