#include "kuvahaus/engines.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <sstream>

namespace fs = std::filesystem;

namespace ph {

static std::string escapeJson(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default: out += c; break;
        }
    }
    return out;
}

std::string serializeEditDocumentJson(const EditDocument& d) {
    std::ostringstream o;
    o << std::fixed << std::setprecision(4);
    o << "{\n";
    o << "  \"schemaVersion\": " << d.schemaVersion << ",\n";
    o << "  \"sourcePath\": \"" << escapeJson(d.sourcePath) << "\",\n";
    o << "  \"virtualCopyName\": \"" << escapeJson(d.virtualCopyName) << "\",\n";

    // RawLab
    o << "  \"rawLab\": {\n";
    o << "    \"enabled\": " << (d.rawLab.enabled ? "true" : "false") << ",\n";
    o << "    \"demosaic\": " << static_cast<int>(d.rawLab.demosaic) << ",\n";
    o << "    \"denoiseMode\": " << static_cast<int>(d.rawLab.denoiseMode) << ",\n";
    o << "    \"adaptiveAutoDenoise\": " << (d.rawLab.adaptiveAutoDenoise ? "true" : "false") << ",\n";
    o << "    \"luminanceDenoise\": " << d.rawLab.luminanceDenoise << ",\n";
    o << "    \"chrominanceDenoise\": " << d.rawLab.chrominanceDenoise << ",\n";
    o << "    \"detailRecovery\": " << d.rawLab.detailRecovery << ",\n";
    o << "    \"deadPixelRemoval\": " << d.rawLab.deadPixelRemoval << ",\n";
    o << "    \"autoLensProfile\": " << (d.rawLab.autoLensProfile ? "true" : "false") << ",\n";
    o << "    \"correctDistortion\": " << (d.rawLab.correctDistortion ? "true" : "false") << ",\n";
    o << "    \"distortionIntensity\": " << d.rawLab.distortionIntensity << ",\n";
    o << "    \"manualDistortionK1\": " << d.rawLab.manualDistortionK1 << ",\n";
    o << "    \"correctCA\": " << (d.rawLab.correctChromaticAberration ? "true" : "false") << ",\n";
    o << "    \"caPurpleFringe\": " << d.rawLab.caPurpleFringe << ",\n";
    o << "    \"correctVignetting\": " << (d.rawLab.correctVignetting ? "true" : "false") << ",\n";
    o << "    \"vignettingIntensity\": " << d.rawLab.vignettingIntensity << ",\n";
    o << "    \"opticalSharpness\": " << (d.rawLab.opticalSharpness ? "true" : "false") << ",\n";
    o << "    \"opticalSharpnessGlobal\": " << d.rawLab.opticalSharpnessGlobal << ",\n";
    o << "    \"opticalSharpnessEdge\": " << d.rawLab.opticalSharpnessEdge << "\n";
    o << "  },\n";

    // Develop
    o << "  \"develop\": {\n";
    o << "    \"exposureEV\": " << d.develop.exposureEV << ",\n";
    o << "    \"adaptiveLighting\": " << d.develop.adaptiveLighting << ",\n";
    o << "    \"highlights\": " << d.develop.highlights << ",\n";
    o << "    \"midtones\": " << d.develop.midtones << ",\n";
    o << "    \"shadows\": " << d.develop.shadows << ",\n";
    o << "    \"blacks\": " << d.develop.blacks << ",\n";
    o << "    \"whites\": " << d.develop.whites << ",\n";
    o << "    \"contrast\": " << d.develop.contrast << ",\n";
    o << "    \"microcontrast\": " << d.develop.microcontrast << ",\n";
    o << "    \"fineContrast\": " << d.develop.fineContrast << ",\n";
    o << "    \"atmosphericDehaze\": " << d.develop.atmosphericDehaze << ",\n";
    o << "    \"temperatureK\": " << d.develop.temperatureK << ",\n";
    o << "    \"tint\": " << d.develop.tint << ",\n";
    o << "    \"vibrancy\": " << d.develop.vibrancy << ",\n";
    o << "    \"saturation\": " << d.develop.saturation << ",\n";
    o << "    \"sharpenAmount\": " << d.develop.sharpenAmount << ",\n";
    o << "    \"sharpenRadius\": " << d.develop.sharpenRadius << ",\n";
    o << "    \"sharpenThreshold\": " << d.develop.sharpenThreshold << ",\n";
    for (int b = 0; b < 8; ++b) {
        o << "    \"hslH" << b << "\": " << d.develop.hslBands[b].hueShift << ",\n";
        o << "    \"hslS" << b << "\": " << d.develop.hslBands[b].saturation << ",\n";
        o << "    \"hslL" << b << "\": " << d.develop.hslBands[b].luminance << ",\n";
        o << "    \"hslU" << b << "\": " << d.develop.hslBands[b].uniformity << ",\n";
    }
    o << "    \"toneCurveEnabled\": " << (d.develop.toneCurve.enabled ? "true" : "false") << "\n";
    o << "  },\n";

    // Analog
    o << "  \"analog\": {\n";
    o << "    \"enabled\": " << (d.analog.enabled ? "true" : "false") << ",\n";
    o << "    \"filmStock\": " << static_cast<int>(d.analog.filmStock) << ",\n";
    o << "    \"filmIntensity\": " << d.analog.filmIntensity << ",\n";
    o << "    \"grainEnabled\": " << (d.analog.grainEnabled ? "true" : "false") << ",\n";
    o << "    \"grainIntensity\": " << d.analog.grainIntensity << ",\n";
    o << "    \"grainSize\": " << d.analog.grainSize << ",\n";
    o << "    \"colorFilter\": " << static_cast<int>(d.analog.colorFilter) << ",\n";
    o << "    \"chemicalTone\": " << static_cast<int>(d.analog.chemicalTone) << ",\n";
    o << "    \"toneIntensity\": " << d.analog.toneIntensity << ",\n";
    o << "    \"vignetteIntensity\": " << d.analog.vignetteIntensity << ",\n";
    o << "    \"lightLeakStyle\": " << d.analog.lightLeakStyle << ",\n";
    o << "    \"lightLeakIntensity\": " << d.analog.lightLeakIntensity << ",\n";
    o << "    \"frameStyle\": " << static_cast<int>(d.analog.frameStyle) << "\n";
    o << "  },\n";

    // Geometry
    o << "  \"geometry\": {\n";
    o << "    \"enabled\": " << (d.geometry.enabled ? "true" : "false") << ",\n";
    o << "    \"horizonAngleDeg\": " << d.geometry.horizonAngleDeg << ",\n";
    o << "    \"rotate90Steps\": " << d.geometry.rotate90Steps << ",\n";
    o << "    \"flipHorizontal\": " << (d.geometry.flipHorizontal ? "true" : "false") << ",\n";
    o << "    \"flipVertical\": " << (d.geometry.flipVertical ? "true" : "false") << ",\n";
    o << "    \"verticalKeystone\": " << d.geometry.verticalKeystone << ",\n";
    o << "    \"horizontalKeystone\": " << d.geometry.horizontalKeystone << ",\n";
    o << "    \"volumeMode\": " << static_cast<int>(d.geometry.volumeMode) << ",\n";
    o << "    \"volumeStrength\": " << d.geometry.volumeStrength << ",\n";
    o << "    \"miniatureEnabled\": " << (d.geometry.miniatureEnabled ? "true" : "false") << ",\n";
    o << "    \"miniatureBlurStrength\": " << d.geometry.miniatureBlurStrength << ",\n";
    o << "    \"autoCropAfterWarp\": " << (d.geometry.autoCropAfterWarp ? "true" : "false") << "\n";
    o << "  },\n";

    // FX Studio
    o << "  \"fxStudio\": {\n";
    o << "    \"monoLabEnabled\": " << (d.fxStudio.monoLab.enabled ? "true" : "false") << ",\n";
    o << "    \"monoLabContrast\": " << d.fxStudio.monoLab.contrast << ",\n";
    o << "    \"monoLabStructure\": " << d.fxStudio.monoLab.structure << ",\n";
    o << "    \"hdrLabEnabled\": " << (d.fxStudio.hdrLab.enabled ? "true" : "false") << ",\n";
    o << "    \"hdrLabToneCompression\": " << d.fxStudio.hdrLab.toneCompression << ",\n";
    o << "    \"retroLabEnabled\": " << (d.fxStudio.retroLab.enabled ? "true" : "false") << ",\n";
    o << "    \"noiseLabEnabled\": " << (d.fxStudio.noiseLab.enabled ? "true" : "false") << ",\n";
    o << "    \"outputSharpenEnabled\": " << (d.fxStudio.focusLab.outputSharpenEnabled ? "true" : "false") << "\n";
    o << "  }\n";
    o << "}\n";
    return o.str();
}

// Lightweight schema-targeted JSON value extractor for sidecar loading
static bool findNumberInSection(const std::string& json, const std::string& section,
                                const std::string& key, float& outVal) {
    size_t secPos = section.empty() ? 0 : json.find("\"" + section + "\"");
    if (secPos == std::string::npos) return false;
    size_t secEnd = section.empty() ? json.size() : json.find("}", secPos);
    if (secEnd == std::string::npos) secEnd = json.size();
    std::string needle = "\"" + key + "\"";
    size_t kPos = json.find(needle, secPos);
    if (kPos == std::string::npos || kPos > secEnd) return false;
    size_t colon = json.find(':', kPos + needle.size());
    if (colon == std::string::npos || colon > secEnd) return false;
    try {
        outVal = std::stof(json.substr(colon + 1));
        return true;
    } catch (...) {
        return false;
    }
}

static bool findBoolInSection(const std::string& json, const std::string& section,
                              const std::string& key, bool& outVal) {
    size_t secPos = section.empty() ? 0 : json.find("\"" + section + "\"");
    if (secPos == std::string::npos) return false;
    size_t secEnd = section.empty() ? json.size() : json.find("}", secPos);
    if (secEnd == std::string::npos) secEnd = json.size();
    std::string needle = "\"" + key + "\"";
    size_t kPos = json.find(needle, secPos);
    if (kPos == std::string::npos || kPos > secEnd) return false;
    size_t colon = json.find(':', kPos + needle.size());
    if (colon == std::string::npos || colon > secEnd) return false;
    size_t tPos = json.find("true", colon);
    size_t fPos = json.find("false", colon);
    if (tPos != std::string::npos && tPos < colon + 10) { outVal = true; return true; }
    if (fPos != std::string::npos && fPos < colon + 10) { outVal = false; return true; }
    return false;
}

bool deserializeEditDocumentJson(const std::string& json, EditDocument& d) {
    if (json.find("schemaVersion") == std::string::npos) return false;
    d = EditDocument{};
    float v = 0.0f;

    // RawLab
    findBoolInSection(json, "rawLab", "enabled", d.rawLab.enabled);
    if (findNumberInSection(json, "rawLab", "demosaic", v)) d.rawLab.demosaic = static_cast<DemosaicAlgorithm>(static_cast<int>(v));
    if (findNumberInSection(json, "rawLab", "denoiseMode", v)) d.rawLab.denoiseMode = static_cast<DenoiseMode>(static_cast<int>(v));
    findBoolInSection(json, "rawLab", "adaptiveAutoDenoise", d.rawLab.adaptiveAutoDenoise);
    findNumberInSection(json, "rawLab", "luminanceDenoise", d.rawLab.luminanceDenoise);
    findNumberInSection(json, "rawLab", "chrominanceDenoise", d.rawLab.chrominanceDenoise);
    findNumberInSection(json, "rawLab", "detailRecovery", d.rawLab.detailRecovery);
    findNumberInSection(json, "rawLab", "deadPixelRemoval", d.rawLab.deadPixelRemoval);
    findBoolInSection(json, "rawLab", "autoLensProfile", d.rawLab.autoLensProfile);
    findBoolInSection(json, "rawLab", "correctDistortion", d.rawLab.correctDistortion);
    findNumberInSection(json, "rawLab", "distortionIntensity", d.rawLab.distortionIntensity);
    findNumberInSection(json, "rawLab", "manualDistortionK1", d.rawLab.manualDistortionK1);
    findBoolInSection(json, "rawLab", "correctCA", d.rawLab.correctChromaticAberration);
    findNumberInSection(json, "rawLab", "caPurpleFringe", d.rawLab.caPurpleFringe);
    findBoolInSection(json, "rawLab", "correctVignetting", d.rawLab.correctVignetting);
    findNumberInSection(json, "rawLab", "vignettingIntensity", d.rawLab.vignettingIntensity);
    findBoolInSection(json, "rawLab", "opticalSharpness", d.rawLab.opticalSharpness);
    findNumberInSection(json, "rawLab", "opticalSharpnessGlobal", d.rawLab.opticalSharpnessGlobal);
    findNumberInSection(json, "rawLab", "opticalSharpnessEdge", d.rawLab.opticalSharpnessEdge);

    // Develop
    findNumberInSection(json, "develop", "exposureEV", d.develop.exposureEV);
    findNumberInSection(json, "develop", "adaptiveLighting", d.develop.adaptiveLighting);
    findNumberInSection(json, "develop", "highlights", d.develop.highlights);
    findNumberInSection(json, "develop", "midtones", d.develop.midtones);
    findNumberInSection(json, "develop", "shadows", d.develop.shadows);
    findNumberInSection(json, "develop", "blacks", d.develop.blacks);
    findNumberInSection(json, "develop", "whites", d.develop.whites);
    findNumberInSection(json, "develop", "contrast", d.develop.contrast);
    findNumberInSection(json, "develop", "microcontrast", d.develop.microcontrast);
    findNumberInSection(json, "develop", "fineContrast", d.develop.fineContrast);
    findNumberInSection(json, "develop", "atmosphericDehaze", d.develop.atmosphericDehaze);
    findNumberInSection(json, "develop", "temperatureK", d.develop.temperatureK);
    findNumberInSection(json, "develop", "tint", d.develop.tint);
    findNumberInSection(json, "develop", "vibrancy", d.develop.vibrancy);
    findNumberInSection(json, "develop", "saturation", d.develop.saturation);
    findNumberInSection(json, "develop", "sharpenAmount", d.develop.sharpenAmount);
    findNumberInSection(json, "develop", "sharpenRadius", d.develop.sharpenRadius);
    findNumberInSection(json, "develop", "sharpenThreshold", d.develop.sharpenThreshold);
    for (int b = 0; b < 8; ++b) {
        std::string idx = std::to_string(b);
        findNumberInSection(json, "develop", "hslH" + idx, d.develop.hslBands[b].hueShift);
        findNumberInSection(json, "develop", "hslS" + idx, d.develop.hslBands[b].saturation);
        findNumberInSection(json, "develop", "hslL" + idx, d.develop.hslBands[b].luminance);
        findNumberInSection(json, "develop", "hslU" + idx, d.develop.hslBands[b].uniformity);
    }
    findBoolInSection(json, "develop", "toneCurveEnabled", d.develop.toneCurve.enabled);

    // Analog
    findBoolInSection(json, "analog", "enabled", d.analog.enabled);
    if (findNumberInSection(json, "analog", "filmStock", v)) d.analog.filmStock = static_cast<FilmStockId>(static_cast<int>(v));
    findNumberInSection(json, "analog", "filmIntensity", d.analog.filmIntensity);
    findBoolInSection(json, "analog", "grainEnabled", d.analog.grainEnabled);
    findNumberInSection(json, "analog", "grainIntensity", d.analog.grainIntensity);
    findNumberInSection(json, "analog", "grainSize", d.analog.grainSize);
    if (findNumberInSection(json, "analog", "colorFilter", v)) d.analog.colorFilter = static_cast<ColorFilterId>(static_cast<int>(v));
    if (findNumberInSection(json, "analog", "chemicalTone", v)) d.analog.chemicalTone = static_cast<ChemicalToneId>(static_cast<int>(v));
    findNumberInSection(json, "analog", "toneIntensity", d.analog.toneIntensity);
    findNumberInSection(json, "analog", "vignetteIntensity", d.analog.vignetteIntensity);
    if (findNumberInSection(json, "analog", "lightLeakStyle", v)) d.analog.lightLeakStyle = static_cast<int>(v);
    findNumberInSection(json, "analog", "lightLeakIntensity", d.analog.lightLeakIntensity);
    if (findNumberInSection(json, "analog", "frameStyle", v)) d.analog.frameStyle = static_cast<FrameStyleId>(static_cast<int>(v));

    // Geometry
    findBoolInSection(json, "geometry", "enabled", d.geometry.enabled);
    findNumberInSection(json, "geometry", "horizonAngleDeg", d.geometry.horizonAngleDeg);
    if (findNumberInSection(json, "geometry", "rotate90Steps", v)) d.geometry.rotate90Steps = static_cast<int>(v);
    findBoolInSection(json, "geometry", "flipHorizontal", d.geometry.flipHorizontal);
    findBoolInSection(json, "geometry", "flipVertical", d.geometry.flipVertical);
    findNumberInSection(json, "geometry", "verticalKeystone", d.geometry.verticalKeystone);
    findNumberInSection(json, "geometry", "horizontalKeystone", d.geometry.horizontalKeystone);
    if (findNumberInSection(json, "geometry", "volumeMode", v)) d.geometry.volumeMode = static_cast<EdgeProjectionMode>(static_cast<int>(v));
    findNumberInSection(json, "geometry", "volumeStrength", d.geometry.volumeStrength);
    findBoolInSection(json, "geometry", "miniatureEnabled", d.geometry.miniatureEnabled);
    findNumberInSection(json, "geometry", "miniatureBlurStrength", d.geometry.miniatureBlurStrength);
    findBoolInSection(json, "geometry", "autoCropAfterWarp", d.geometry.autoCropAfterWarp);

    // FX Studio
    findBoolInSection(json, "fxStudio", "monoLabEnabled", d.fxStudio.monoLab.enabled);
    findNumberInSection(json, "fxStudio", "monoLabContrast", d.fxStudio.monoLab.contrast);
    findNumberInSection(json, "fxStudio", "monoLabStructure", d.fxStudio.monoLab.structure);
    findBoolInSection(json, "fxStudio", "hdrLabEnabled", d.fxStudio.hdrLab.enabled);
    findNumberInSection(json, "fxStudio", "hdrLabToneCompression", d.fxStudio.hdrLab.toneCompression);
    findBoolInSection(json, "fxStudio", "retroLabEnabled", d.fxStudio.retroLab.enabled);
    findBoolInSection(json, "fxStudio", "noiseLabEnabled", d.fxStudio.noiseLab.enabled);
    findBoolInSection(json, "fxStudio", "outputSharpenEnabled", d.fxStudio.focusLab.outputSharpenEnabled);

    return true;
}

bool saveSidecarFile(const std::string& imagePath, const EditDocument& doc) {
    if (imagePath.empty()) return false;
    std::ofstream out(imagePath + ".khsidecar");
    if (!out.is_open()) return false;
    out << serializeEditDocumentJson(doc);
    return out.good();
}

bool loadSidecarFile(const std::string& imagePath, EditDocument& outDoc) {
    std::ifstream in(imagePath + ".khsidecar");
    if (!in.is_open()) return false;
    std::ostringstream ss;
    ss << in.rdbuf();
    return deserializeEditDocumentJson(ss.str(), outDoc);
}

static bool findStringTopLevel(const std::string& json, const std::string& key, std::string& outVal) {
    std::string needle = "\"" + key + "\"";
    size_t pos = json.find(needle);
    if (pos == std::string::npos) return false;
    size_t colon = json.find(':', pos + needle.size());
    if (colon == std::string::npos) return false;
    size_t q1 = json.find('"', colon + 1);
    if (q1 == std::string::npos) return false;
    std::string res;
    for (size_t i = q1 + 1; i < json.size(); ++i) {
        if (json[i] == '\\' && i + 1 < json.size()) {
            char next = json[++i];
            if (next == 'n') res += '\n';
            else if (next == 't') res += '\t';
            else res += next;
        } else if (json[i] == '"') {
            outVal = res;
            return true;
        } else {
            res += json[i];
        }
    }
    return false;
}

static std::string slugifyPresetId(const std::string& name) {
    std::string s;
    for (unsigned char ch : name) {
        if (std::isalnum(ch)) s += static_cast<char>(std::tolower(ch));
        else if ((ch == ' ' || ch == '-' || ch == '_') && !s.empty() && s.back() != '_') s += '_';
    }
    while (!s.empty() && s.back() == '_') s.pop_back();
    if (s.empty()) s = "custom_preset";
    return s;
}

std::string defaultUserPresetsDir() {
    const char* xdg = std::getenv("XDG_CONFIG_HOME");
    fs::path base;
    if (xdg && xdg[0] != '\0') {
        base = fs::path(xdg) / "kuvahaus" / "presets";
    } else {
        const char* home = std::getenv("HOME");
        base = home ? (fs::path(home) / ".config" / "kuvahaus" / "presets")
                    : (fs::temp_directory_path() / "kuvahaus_presets");
    }
    std::error_code ec;
    fs::create_directories(base, ec);
    return base.string();
}

bool saveUserPreset(const UserPreset& preset, const std::string& dirOverride) {
    std::string dir = dirOverride.empty() ? defaultUserPresetsDir() : dirOverride;
    std::error_code ec;
    fs::create_directories(dir, ec);
    std::string id = preset.id.empty() ? slugifyPresetId(preset.name) : slugifyPresetId(preset.id);
    fs::path filePath = fs::path(dir) / (id + ".khpreset");

    std::string docJson = serializeEditDocumentJson(preset.document);
    // Inject preset metadata cleanly right after the opening brace of the document JSON
    size_t brace = docJson.find('{');
    if (brace == std::string::npos) return false;
    std::ostringstream meta;
    meta << "{\n"
         << "  \"presetId\": \"" << escapeJson(id) << "\",\n"
         << "  \"presetName\": \"" << escapeJson(preset.name.empty() ? id : preset.name) << "\",\n"
         << "  \"presetSubtitle\": \"" << escapeJson(preset.subtitle.empty() ? "Custom Workflow" : preset.subtitle) << "\",\n"
         << "  \"presetAccent\": \"" << escapeJson(preset.accentColor.empty() ? "#F59E0B" : preset.accentColor) << "\",";
    std::string combined = meta.str() + docJson.substr(brace + 1);

    std::ofstream out(filePath);
    if (!out.is_open()) return false;
    out << combined;
    return out.good();
}

bool loadUserPreset(const std::string& id, UserPreset& outPreset, const std::string& dirOverride) {
    std::string dir = dirOverride.empty() ? defaultUserPresetsDir() : dirOverride;
    fs::path filePath = fs::path(dir) / (slugifyPresetId(id) + ".khpreset");
    std::ifstream in(filePath);
    if (!in.is_open()) return false;
    std::ostringstream ss;
    ss << in.rdbuf();
    std::string content = ss.str();
    if (!deserializeEditDocumentJson(content, outPreset.document)) return false;
    outPreset.id = filePath.stem().string();
    findStringTopLevel(content, "presetId", outPreset.id);
    outPreset.name = outPreset.id;
    findStringTopLevel(content, "presetName", outPreset.name);
    outPreset.subtitle = "Custom Workflow";
    findStringTopLevel(content, "presetSubtitle", outPreset.subtitle);
    outPreset.accentColor = "#F59E0B";
    findStringTopLevel(content, "presetAccent", outPreset.accentColor);
    return true;
}

std::vector<UserPreset> listUserPresets(const std::string& dirOverride) {
    std::vector<UserPreset> out;
    std::string dir = dirOverride.empty() ? defaultUserPresetsDir() : dirOverride;
    if (!fs::exists(dir) || !fs::is_directory(dir)) return out;
    std::error_code ec;
    for (const auto& entry : fs::directory_iterator(dir, ec)) {
        if (!entry.is_regular_file(ec) || entry.path().extension() != ".khpreset") continue;
        UserPreset p;
        if (loadUserPreset(entry.path().stem().string(), p, dir)) {
            out.push_back(std::move(p));
        }
    }
    std::sort(out.begin(), out.end(), [](const UserPreset& a, const UserPreset& b) {
        return a.name < b.name;
    });
    return out;
}

bool deleteUserPreset(const std::string& id, const std::string& dirOverride) {
    std::string dir = dirOverride.empty() ? defaultUserPresetsDir() : dirOverride;
    fs::path filePath = fs::path(dir) / (slugifyPresetId(id) + ".khpreset");
    std::error_code ec;
    return fs::remove(filePath, ec);
}

} // namespace ph
