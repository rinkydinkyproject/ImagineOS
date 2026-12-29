#include "ai_controller.hpp"
#include "studio_controller.hpp"

#include <QBuffer>
#include <QClipboard>
#include <QDesktopServices>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QGuiApplication>
#include <QHttpMultiPart>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMimeData>
#include <QNetworkRequest>
#include <QRegularExpression>
#include <QStandardPaths>
#include <QTimer>
#include <QUrl>
#include <algorithm>
#include <cmath>

static QString configDirPath() {
    QString dir = QStandardPaths::writableLocation(QStandardPaths::AppConfigLocation);
    if (dir.isEmpty()) dir = QDir::homePath() + "/.config/kuvahaus";
    QDir().mkpath(dir);
    return dir;
}

static QString dataDirPath() {
    QString dir = QStandardPaths::writableLocation(QStandardPaths::AppDataLocation);
    if (dir.isEmpty()) dir = QDir::homePath() + "/.local/share/kuvahaus";
    QDir().mkpath(dir);
    return dir;
}

AiController::AiController(StudioController* studio, QObject* parent)
    : QObject(parent), studio_(studio) {
    initDefaultProviders();
    loadConfig();
    loadUsageStats();
    rebuildProvidersModel();
    updateEstimate();
}

void AiController::initDefaultProviders() {
    providerConfigs_ = {
        {
            "openai", "OpenAI (ChatGPT)", "cloud", "api_key", "", "OPENAI_API_KEY",
            "https://api.openai.com/v1", "gpt-4o",
            {"gpt-4o", "gpt-4.1", "gpt-4.1-mini", "o4-mini", "gpt-image-1"},
            "https://chatgpt.com", true, "openai"
        },
        {
            "gemini", "Google Gemini", "cloud", "api_key", "", "GEMINI_API_KEY",
            "https://generativelanguage.googleapis.com/v1beta", "gemini-2.5-flash",
            {"gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash-exp-image-generation"},
            "https://gemini.google.com", true, "gemini"
        },
        {
            "anthropic", "Anthropic Claude", "cloud", "api_key", "", "ANTHROPIC_API_KEY",
            "https://api.anthropic.com/v1", "claude-sonnet-4-20250514",
            {"claude-sonnet-4-20250514", "claude-opus-4-20250514", "claude-3-5-haiku-latest"},
            "https://claude.ai", false, "anthropic"
        },
        {
            "openrouter", "OpenRouter / Cloud Proxy", "cloud", "api_key", "", "OPENROUTER_API_KEY",
            "https://openrouter.ai/api/v1", "openai/gpt-4o-mini",
            {"openai/gpt-4o-mini", "google/gemini-2.5-flash", "anthropic/claude-sonnet-4", "x-ai/grok-2-vision-1212", "qwen/qwen2.5-vl-72b-instruct"},
            "https://openrouter.ai/chat", false, "openai"
        },
        {
            "ollama", "Ollama (Local LLM)", "local", "local_http", "", "",
            "http://127.0.0.1:11434", "llava:latest",
            {"llava:latest", "qwen2.5vl:latest", "gemma3:12b", "llama3.2-vision:latest", "minicpm-v:latest"},
            "http://127.0.0.1:3000", false, "ollama"
        },
        {
            "lmstudio", "LM Studio (Local)", "local", "local_http", "", "",
            "http://127.0.0.1:1234/v1", "local-vision-model",
            {"local-vision-model"},
            "http://127.0.0.1:1234", false, "openai"
        },
        {
            "llamacpp", "llama.cpp / vLLM / Magnitude (Local)", "local", "local_http", "", "",
            "http://127.0.0.1:8080/v1", "local-model",
            {"local-model"},
            "http://127.0.0.1:8080", false, "openai"
        },
        {
            "sdwebui", "SD WebUI / Forge (Local img2img)", "local", "local_http", "", "",
            "http://127.0.0.1:7860", "active-checkpoint",
            {"active-checkpoint"},
            "http://127.0.0.1:7860", true, "sdwebui"
        }
    };
}

void AiController::rebuildProvidersModel() {
    providers_.clear();
    for (const auto& cfg : providerConfigs_) {
        QVariantMap m;
        m["id"] = cfg.id;
        m["name"] = cfg.name;
        m["category"] = cfg.category;
        m["supportsImageEdit"] = cfg.supportsImageEdit;
        m["webUrl"] = cfg.webUrl;
        m["protocol"] = cfg.protocol;
        providers_.append(m);
    }
    for (const auto& v : customLocalEndpoints_) {
        QVariantMap cm = v.toMap();
        QVariantMap m;
        m["id"] = cm["id"];
        m["name"] = cm["name"].toString() + " (Custom Local)";
        m["category"] = "local";
        m["supportsImageEdit"] = (cm["protocol"].toString() == "sdwebui");
        m["webUrl"] = cm["url"];
        m["protocol"] = cm["protocol"];
        providers_.append(m);
    }
    emit providersChanged();
}

static AiController::ProviderCfg* findCfgMutable(QList<AiController::ProviderCfg>& list, const QString& id) {
    for (auto& c : list) if (c.id == id) return &c;
    return list.isEmpty() ? nullptr : &list[0];
}

static const AiController::ProviderCfg* findCfgConst(const QList<AiController::ProviderCfg>& list, const QString& id) {
    for (const auto& c : list) if (c.id == id) return &c;
    return list.isEmpty() ? nullptr : &list[0];
}

void AiController::setActiveProviderId(const QString& id) {
    if (activeProviderId_ == id) return;
    activeProviderId_ = id;
    if (auto* cfg = findCfgConst(providerConfigs_, id)) {
        if (!cfg->supportsImageEdit && editMode_ == 1) editMode_ = 0;
        if (cfg->protocol == "sdwebui") editMode_ = 1;
    }
    saveConfig();
    emit configChanged();
    updateEstimate();
}

QString AiController::connectionMode() const {
    if (auto* c = findCfgConst(providerConfigs_, activeProviderId_)) return c->connectionMode;
    return QStringLiteral("local_http");
}

void AiController::setConnectionMode(const QString& mode) {
    if (auto* c = findCfgMutable(providerConfigs_, activeProviderId_)) {
        c->connectionMode = mode;
        saveConfig();
        emit configChanged();
    }
}

QString AiController::effectiveApiKey(const ProviderCfg& cfg) const {
    if (!cfg.apiKey.trimmed().isEmpty()) return cfg.apiKey.trimmed();
    if (!cfg.envVarName.isEmpty()) {
        QByteArray env = qgetenv(cfg.envVarName.toUtf8().constData());
        if (!env.isEmpty()) return QString::fromUtf8(env).trimmed();
        if (cfg.id == "gemini") {
            QByteArray gEnv = qgetenv("GOOGLE_API_KEY");
            if (!gEnv.isEmpty()) return QString::fromUtf8(gEnv).trimmed();
        }
    }
    return {};
}

QString AiController::apiKey() const {
    if (auto* c = findCfgConst(providerConfigs_, activeProviderId_)) return c->apiKey;
    for (const auto& v : customLocalEndpoints_) {
        auto m = v.toMap();
        if (m["id"].toString() == activeProviderId_) return m["apiKey"].toString();
    }
    return {};
}

bool AiController::apiKeyFromEnv() const {
    if (auto* c = findCfgConst(providerConfigs_, activeProviderId_)) {
        return c->apiKey.trimmed().isEmpty() && !effectiveApiKey(*c).isEmpty();
    }
    return false;
}

void AiController::setApiKey(const QString& key) {
    if (auto* c = findCfgMutable(providerConfigs_, activeProviderId_)) {
        c->apiKey = key.trimmed();
        saveConfig();
        emit configChanged();
        return;
    }
    for (auto& v : customLocalEndpoints_) {
        auto m = v.toMap();
        if (m["id"].toString() == activeProviderId_) {
            m["apiKey"] = key.trimmed();
            v = m;
            saveConfig();
            emit configChanged();
            return;
        }
    }
}

QString AiController::baseUrl() const {
    if (auto* c = findCfgConst(providerConfigs_, activeProviderId_)) return c->baseUrl;
    for (const auto& v : customLocalEndpoints_) {
        auto m = v.toMap();
        if (m["id"].toString() == activeProviderId_) return m["url"].toString();
    }
    return {};
}

void AiController::setBaseUrl(const QString& url) {
    if (auto* c = findCfgMutable(providerConfigs_, activeProviderId_)) {
        c->baseUrl = url.trimmed();
        saveConfig();
        emit configChanged();
        return;
    }
    for (auto& v : customLocalEndpoints_) {
        auto m = v.toMap();
        if (m["id"].toString() == activeProviderId_) {
            m["url"] = url.trimmed();
            v = m;
            saveConfig();
            emit configChanged();
            return;
        }
    }
}

QString AiController::modelId() const {
    if (auto* c = findCfgConst(providerConfigs_, activeProviderId_)) return c->modelId;
    for (const auto& v : customLocalEndpoints_) {
        auto m = v.toMap();
        if (m["id"].toString() == activeProviderId_) return m["model"].toString();
    }
    return {};
}

void AiController::setModelId(const QString& model) {
    if (auto* c = findCfgMutable(providerConfigs_, activeProviderId_)) {
        c->modelId = model.trimmed();
        if (!c->modelId.isEmpty() && !c->defaultModels.contains(c->modelId)) {
            c->defaultModels.prepend(c->modelId);
        }
        saveConfig();
        emit configChanged();
        updateEstimate();
        return;
    }
    for (auto& v : customLocalEndpoints_) {
        auto m = v.toMap();
        if (m["id"].toString() == activeProviderId_) {
            m["model"] = model.trimmed();
            v = m;
            saveConfig();
            emit configChanged();
            updateEstimate();
            return;
        }
    }
}

QStringList AiController::availableModels() const {
    if (auto* c = findCfgConst(providerConfigs_, activeProviderId_)) return c->defaultModels;
    for (const auto& v : customLocalEndpoints_) {
        auto m = v.toMap();
        if (m["id"].toString() == activeProviderId_) return {m["model"].toString()};
    }
    return {};
}

void AiController::setEditMode(int m) {
    editMode_ = std::clamp(m, 0, 1);
    saveConfig();
    emit configChanged();
    updateEstimate();
}

void AiController::setUploadMaxDim(int d) {
    uploadMaxDim_ = std::clamp(d, 256, 2048);
    saveConfig();
    emit configChanged();
    updateEstimate();
}

void AiController::setAutoApplyEdits(bool v) {
    autoApplyEdits_ = v;
    saveConfig();
    emit configChanged();
}

void AiController::setImg2imgDenoise(double v) {
    img2imgDenoise_ = std::clamp(v, 0.05, 0.95);
    emit configChanged();
}

void AiController::setPromptText(const QString& t) {
    if (promptText_ == t) return;
    promptText_ = t;
    emit promptChanged();
    updateEstimate();
}

void AiController::setActiveWebUrl(const QString& url) {
    if (activeWebUrl_ == url) return;
    activeWebUrl_ = url;
    emit webStateChanged();
}

QString AiController::webProfilePath() const {
    QString p = dataDirPath() + "/webprofile";
    QDir().mkpath(p);
    return p;
}

QVariantList AiController::webProviders() const {
    QVariantList list;
    auto add = [&](const QString& name, const QString& url, const QString& tag) {
        QVariantMap m;
        m["name"] = name;
        m["url"] = url;
        m["tag"] = tag;
        list.append(m);
    };
    add("ChatGPT Web", "https://chatgpt.com", "Cloud");
    add("Google Gemini", "https://gemini.google.com", "Cloud");
    add("Google AI Studio", "https://aistudio.google.com", "Cloud");
    add("Claude Web", "https://claude.ai", "Cloud");
    add("Perplexity", "https://www.perplexity.ai", "Cloud");
    add("OpenRouter Chat", "https://openrouter.ai/chat", "Cloud");
    add("Local ComfyUI (:8188)", "http://127.0.0.1:8188", "Local");
    add("Local SD WebUI (:7860)", "http://127.0.0.1:7860", "Local");
    add("Local Open WebUI (:3000)", "http://127.0.0.1:3000", "Local");
    return list;
}

// ==============================================================================
// Pre-Flight Token & USD Cost Estimator (Provider-Specific Vision Tiling Math)
// ==============================================================================
QVariantMap AiController::estimateTokensAndCost(const QString& providerId, const QString& modelId,
                                                int imgWidth, int imgHeight, int promptChars, int editMode) {
    int w = std::max(64, imgWidth);
    int h = std::max(64, imgHeight);
    int textTokens = 260 + std::max(1, promptChars / 4); // system instruction + prompt
    int imgTokens = 0;
    int outTokens = (editMode == 1) ? 1200 : 320;
    double inPricePerM = 0.0;
    double outPricePerM = 0.0;
    double perImageFee = 0.0;
    bool isLocal = (providerId == "ollama" || providerId == "lmstudio" ||
                    providerId == "llamacpp" || providerId == "sdwebui" ||
                    providerId.startsWith("custom_"));

    if (providerId == "openai") {
        // OpenAI high-detail tile formula: 85 base + 170 per 512x512 tile
        int tilesX = std::max(1, (w + 511) / 512);
        int tilesY = std::max(1, (h + 511) / 512);
        imgTokens = 85 + 170 * tilesX * tilesY;
        if (modelId.contains("gpt-image")) {
            inPricePerM = 5.0; outPricePerM = 40.0; perImageFee = 0.04;
        } else if (modelId.contains("4.1-mini") || modelId.contains("4o-mini")) {
            inPricePerM = 0.40; outPricePerM = 1.60;
        } else if (modelId.contains("o4-mini")) {
            inPricePerM = 1.10; outPricePerM = 4.40;
        } else {
            inPricePerM = 2.50; outPricePerM = 10.00;
        }
    } else if (providerId == "gemini") {
        // Gemini vision tiling: ~258 tokens per 768x768 tile
        int tilesX = std::max(1, (w + 767) / 768);
        int tilesY = std::max(1, (h + 767) / 768);
        imgTokens = 258 * tilesX * tilesY;
        if (modelId.contains("pro")) {
            inPricePerM = 1.25; outPricePerM = 10.00;
        } else if (editMode == 1 || modelId.contains("image")) {
            inPricePerM = 0.30; outPricePerM = 2.50; perImageFee = 0.039;
        } else {
            inPricePerM = 0.15; outPricePerM = 0.60;
        }
    } else if (providerId == "anthropic") {
        // Claude vision formula: (width * height) / 750
        imgTokens = std::max(150, (w * h) / 750);
        if (modelId.contains("opus")) {
            inPricePerM = 15.0; outPricePerM = 75.0;
        } else if (modelId.contains("haiku")) {
            inPricePerM = 0.80; outPricePerM = 4.00;
        } else {
            inPricePerM = 3.00; outPricePerM = 15.00;
        }
    } else if (providerId == "openrouter") {
        imgTokens = std::max(256, (w * h) / 800);
        inPricePerM = 1.00; outPricePerM = 4.00;
    } else {
        // Local LLM / Local SD WebUI
        imgTokens = std::max(256, (w * h) / 1024);
    }

    int inTotal = textTokens + imgTokens;
    double costUsd = isLocal ? 0.0 : ((inTotal / 1e6) * inPricePerM + (outTokens / 1e6) * outPricePerM + perImageFee);

    QVariantMap res;
    res["inputTokens"] = inTotal;
    res["outputTokens"] = outTokens;
    res["costUsd"] = costUsd;
    res["isLocal"] = isLocal;
    res["summary"] = isLocal
        ? QString("Local / Free ($0.00)  •  ~%1 in / %2 out tokens").arg(inTotal).arg(outTokens)
        : QString("Est. ~$%1 USD  •  ~%2 in / %3 out tokens").arg(costUsd, 0, 'f', 4).arg(inTotal).arg(outTokens);
    return res;
}

void AiController::updateEstimate() {
    auto est = estimateTokensAndCost(activeProviderId_, modelId(),
                                     uploadMaxDim_, (uploadMaxDim_ * 2) / 3,
                                     promptText_.size(), editMode_);
    estInputTokens_ = est["inputTokens"].toInt();
    estOutputTokens_ = est["outputTokens"].toInt();
    estCostUsd_ = est["costUsd"].toDouble();
    estCostSummary_ = est["summary"].toString();
    emit estimateChanged();
}

// ==============================================================================
// Automatic Local LLM & Local Image Server Discovery (Async Non-Blocking)
// ==============================================================================
void AiController::detectLocalServers() {
    if (isDetectingLocal_) return;
    isDetectingLocal_ = true;
    detectedLocalServers_.clear();
    emit localServersChanged();
    setStatus(QStringLiteral("Scanning localhost for Ollama, LM Studio, llama.cpp, vLLM, Magnitude, ComfyUI & SD WebUI..."));

    struct ProbeTarget {
        QString providerId;
        QString label;
        QString baseUrl;
        QString probePath;
        QString kind; // "ollama" | "openai" | "comfyui" | "sdwebui"
    };

    const QList<ProbeTarget> targets = {
        {"ollama",   "Ollama",              "http://127.0.0.1:11434",    "/api/tags",           "ollama"},
        {"lmstudio", "LM Studio",           "http://127.0.0.1:1234/v1",  "/models",             "openai"},
        {"llamacpp", "llama.cpp Server",    "http://127.0.0.1:8080/v1",  "/models",             "openai"},
        {"llamacpp", "vLLM / LocalAI",      "http://127.0.0.1:8000/v1",  "/models",             "openai"},
        {"llamacpp", "Magnitude / Local",   "http://127.0.0.1:11435/v1", "/models",             "openai"},
        {"llamacpp", "Jan / Local OpenAI",  "http://127.0.0.1:1337/v1",  "/models",             "openai"},
        {"sdwebui",  "SD WebUI / Forge",    "http://127.0.0.1:7860",     "/sdapi/v1/sd-models", "sdwebui"},
        {"comfyui",  "ComfyUI Web Studio",  "http://127.0.0.1:8188",     "/system_stats",       "comfyui"}
    };

    pendingProbes_ = targets.size();

    for (const auto& t : targets) {
        QNetworkRequest req(QUrl(t.baseUrl + t.probePath));
        req.setTransferTimeout(900);
        QNetworkReply* reply = net_.get(req);

        connect(reply, &QNetworkReply::finished, this, [this, reply, t]() {
            reply->deleteLater();
            if (reply->error() == QNetworkReply::NoError) {
                QByteArray body = reply->readAll();
                QJsonDocument doc = QJsonDocument::fromJson(body);
                QStringList models;

                if (t.kind == "ollama" && doc.isObject()) {
                    for (const auto& v : doc.object()["models"].toArray()) {
                        QString name = v.toObject()["name"].toString();
                        if (!name.isEmpty()) models << name;
                    }
                } else if (t.kind == "openai" && doc.isObject()) {
                    for (const auto& v : doc.object()["data"].toArray()) {
                        QString id = v.toObject()["id"].toString();
                        if (!id.isEmpty()) models << id;
                    }
                } else if (t.kind == "sdwebui" && doc.isArray()) {
                    for (const auto& v : doc.array()) {
                        QString title = v.toObject()["title"].toString();
                        if (!title.isEmpty()) models << title;
                    }
                } else if (t.kind == "comfyui") {
                    models << "ComfyUI Workflow (Web Drop-In)";
                }

                if (models.isEmpty()) models << "default";

                // Update matching provider's available models automatically
                if (auto* cfg = findCfgMutable(providerConfigs_, t.providerId)) {
                    for (const auto& m : models) {
                        if (!cfg->defaultModels.contains(m)) cfg->defaultModels.prepend(m);
                    }
                    if (!models.isEmpty()) cfg->modelId = models.first();
                }

                QVariantMap entry;
                entry["providerId"] = t.providerId;
                entry["label"] = t.label;
                entry["baseUrl"] = t.baseUrl;
                entry["models"] = models;
                entry["primaryModel"] = models.first();
                entry["kind"] = t.kind;
                detectedLocalServers_.append(entry);
                emit localServersChanged();
                emit configChanged();
            }

            if (--pendingProbes_ <= 0) {
                isDetectingLocal_ = false;
                emit localServersChanged();
                if (detectedLocalServers_.isEmpty()) {
                    setStatus(QStringLiteral("No running local AI servers found (start Ollama, LM Studio, llama-server, or ComfyUI and click Re-Scan)"));
                } else {
                    setStatus(QString("Detected %1 local AI runtime(s) ready for zero-cost offline editing").arg(detectedLocalServers_.size()));
                }
            }
        });
    }
}

void AiController::selectDetectedLocalServer(const QString& providerId, const QString& baseUrl, const QString& modelName) {
    if (providerId == "comfyui") {
        setActiveWebUrl(baseUrl);
        setStatus(QStringLiteral("Loaded Local ComfyUI into Web Drop-In Studio"));
        return;
    }
    if (auto* cfg = findCfgMutable(providerConfigs_, providerId)) {
        cfg->baseUrl = baseUrl;
        cfg->modelId = modelName;
        if (!cfg->defaultModels.contains(modelName)) cfg->defaultModels.prepend(modelName);
    }
    setActiveProviderId(providerId);
    setStatus(QString("Selected local server: %1 (%2)").arg(baseUrl, modelName));
}

bool AiController::addCustomLocalEndpoint(const QString& name, const QString& url,
                                          const QString& protocol, const QString& model,
                                          const QString& apiKey) {
    QString cleanName = name.trimmed();
    QString cleanUrl = url.trimmed();
    if (cleanName.isEmpty() || cleanUrl.isEmpty()) {
        setStatus(QStringLiteral("Provide both a name and endpoint URL for your custom local LLM"));
        return false;
    }
    QString id = "custom_" + cleanName.toLower().replace(QRegularExpression("[^a-z0-9]+"), "_");
    QVariantMap m;
    m["id"] = id;
    m["name"] = cleanName;
    m["url"] = cleanUrl;
    m["protocol"] = protocol.isEmpty() ? "openai" : protocol;
    m["model"] = model.trimmed().isEmpty() ? "local-model" : model.trimmed();
    m["apiKey"] = apiKey.trimmed();

    // Replace existing if same ID
    bool replaced = false;
    for (auto& v : customLocalEndpoints_) {
        if (v.toMap()["id"].toString() == id) { v = m; replaced = true; break; }
    }
    if (!replaced) customLocalEndpoints_.append(m);

    // Also add into providerConfigs_ so execution & UI treat it identically
    ProviderCfg cfg;
    cfg.id = id;
    cfg.name = cleanName + " (Custom Local)";
    cfg.category = "local";
    cfg.connectionMode = "local_http";
    cfg.apiKey = m["apiKey"].toString();
    cfg.baseUrl = cleanUrl;
    cfg.modelId = m["model"].toString();
    cfg.defaultModels = {cfg.modelId};
    cfg.webUrl = cleanUrl;
    cfg.protocol = m["protocol"].toString();
    cfg.supportsImageEdit = (cfg.protocol == "sdwebui");
    bool found = false;
    for (auto& existing : providerConfigs_) {
        if (existing.id == id) { existing = cfg; found = true; break; }
    }
    if (!found) providerConfigs_.append(cfg);

    saveConfig();
    rebuildProvidersModel();
    emit localServersChanged();
    setActiveProviderId(id);
    setStatus(QString("Added custom local LLM \"%1\" (%2)").arg(cleanName, cleanUrl));
    return true;
}

bool AiController::removeCustomLocalEndpoint(const QString& id) {
    for (int i = 0; i < customLocalEndpoints_.size(); ++i) {
        if (customLocalEndpoints_[i].toMap()["id"].toString() == id) {
            customLocalEndpoints_.removeAt(i);
            break;
        }
    }
    for (int i = 0; i < providerConfigs_.size(); ++i) {
        if (providerConfigs_[i].id == id) {
            providerConfigs_.removeAt(i);
            break;
        }
    }
    if (activeProviderId_ == id) activeProviderId_ = QStringLiteral("openai");
    saveConfig();
    rebuildProvidersModel();
    emit localServersChanged();
    emit configChanged();
    setStatus(QStringLiteral("Removed custom local endpoint"));
    return true;
}

void AiController::testActiveConnection() {
    auto* cfg = findCfgConst(providerConfigs_, activeProviderId_);
    if (!cfg) return;
    setStatus(QString("Testing connection to %1...").arg(cfg->name));

    QString testUrl = cfg->baseUrl;
    QNetworkRequest req;
    QString key = effectiveApiKey(*cfg);

    if (cfg->protocol == "ollama") {
        req.setUrl(QUrl(testUrl + "/api/tags"));
    } else if (cfg->protocol == "gemini") {
        req.setUrl(QUrl(testUrl + "/models?key=" + key));
    } else if (cfg->protocol == "anthropic") {
        req.setUrl(QUrl(testUrl + "/models"));
        req.setRawHeader("x-api-key", key.toUtf8());
        req.setRawHeader("anthropic-version", "2023-06-01");
    } else if (cfg->protocol == "sdwebui") {
        req.setUrl(QUrl(testUrl + "/sdapi/v1/sd-models"));
    } else {
        req.setUrl(QUrl(testUrl + "/models"));
        if (!key.isEmpty()) req.setRawHeader("Authorization", ("Bearer " + key).toUtf8());
    }
    req.setTransferTimeout(5000);
    QNetworkReply* reply = net_.get(req);
    connect(reply, &QNetworkReply::finished, this, [this, reply, name = cfg->name]() {
        reply->deleteLater();
        int httpStatus = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        if (reply->error() == QNetworkReply::NoError) {
            setStatus(QString("Connected to %1 (HTTP %2 OK)").arg(name).arg(httpStatus));
        } else {
            setStatus(QString("Connection check for %1 failed (HTTP %2): %3")
                          .arg(name).arg(httpStatus).arg(reply->errorString()));
        }
    });
}

// ==============================================================================
// JSON Slider Recipe Parser (Robust against Markdown code fences & prose)
// ==============================================================================
QVariantMap AiController::parseAiSliderJson(const QString& rawText, QString* explanationOut) {
    QString text = rawText.trimmed();
    QString jsonCandidate;

    // Extract ```json ... ``` block if present, otherwise outermost { ... }
    QRegularExpression fenceRe(QStringLiteral("```(?:json)?\\s*(\\{[\\s\\S]*?\\})\\s*```"));
    auto match = fenceRe.match(text);
    if (match.hasMatch()) {
        jsonCandidate = match.captured(1);
    } else {
        int first = text.indexOf('{');
        int last = text.lastIndexOf('}');
        if (first >= 0 && last > first) {
            jsonCandidate = text.mid(first, last - first + 1);
        }
    }

    QVariantMap patch;
    if (jsonCandidate.isEmpty()) {
        if (explanationOut) *explanationOut = text;
        return patch;
    }

    QJsonParseError err{};
    QJsonDocument doc = QJsonDocument::fromJson(jsonCandidate.toUtf8(), &err);
    if (err.error != QJsonParseError::NoError || !doc.isObject()) {
        if (explanationOut) *explanationOut = text;
        return patch;
    }

    QJsonObject obj = doc.object();
    if (explanationOut) {
        QString note = obj.value("explanation").toString();
        if (note.isEmpty()) note = obj.value("summary").toString();
        *explanationOut = note.isEmpty() ? text : note;
    }

    QJsonObject paramsObj = obj.contains("params") && obj["params"].isObject()
        ? obj["params"].toObject() : obj;

    // Whitelist safe KuvaHaus parameter keys (prevents malformed AI output from touching anything unintended)
    static const QSet<QString> allowed = {
        "pr.lumaDenoise", "pr.chromaDenoise", "pr.detailRecovery", "pr.optSharpGlobal",
        "dev.exposure", "dev.adaptiveLighting", "dev.highlights", "dev.midtones",
        "dev.shadows", "dev.whites", "dev.blacks", "dev.contrast", "dev.microcontrast",
        "dev.fineContrast", "dev.dehaze", "dev.tempK", "dev.tint", "dev.vibrancy",
        "dev.saturation", "dev.sharpenAmount", "dev.sharpenRadius",
        "an.enabled", "an.filmStock", "an.filmIntensity", "an.grainEnabled", "an.grainIntensity",
        "an.chemicalTone", "an.toneIntensity", "an.vignette", "an.lightLeakStyle", "an.lightLeakIntensity",
        "geo.horizon", "geo.keystoneV", "geo.keystoneH",
        "fx.monoEnabled", "fx.monoContrast", "fx.monoStructure", "fx.monoBurnEdges",
        "fx.hdrEnabled", "fx.hdrComp", "fx.hdrStructure", "fx.hdrDepth"
    };

    for (auto it = paramsObj.begin(); it != paramsObj.end(); ++it) {
        if (allowed.contains(it.key())) {
            patch[it.key()] = it.value().toVariant();
        }
    }
    return patch;
}

QString AiController::buildSystemInstruction() const {
    return QStringLiteral(
        "You are ArtsyIntel, an expert photographic colorist and retoucher integrated inside KuvaHaus. "
        "Analyze the attached photograph and the user's creative instruction. "
        "Return ONLY valid JSON with two keys: \"explanation\" (1-2 concise sentences) and \"params\" "
        "(an object mapping KuvaHaus non-destructive parameter keys to numeric/boolean values). "
        "Available keys and valid ranges:\n"
        "- dev.exposure (-3.0..3.0 EV), dev.adaptiveLighting (0..100), dev.dehaze (0..100)\n"
        "- dev.highlights (-100..100), dev.midtones (-100..100), dev.shadows (-100..100), dev.whites (-100..100), dev.blacks (-100..100)\n"
        "- dev.contrast (-100..100), dev.microcontrast (-100..100), dev.fineContrast (-100..100)\n"
        "- dev.tempK (2500..10000, neutral=5500), dev.tint (-100..100), dev.vibrancy (-100..100), dev.saturation (-100..100)\n"
        "- dev.sharpenAmount (0..60), dev.sharpenRadius (0.5..2.0)\n"
        "- pr.lumaDenoise (0..60), pr.chromaDenoise (0..70), pr.optSharpGlobal (0..40)\n"
        "- an.enabled (bool), an.filmStock (0..18: 1=WarmPortrait, 4=Cinema800T, 7=LandscapeSlide, 12=ClassicPanBW, 13=StreetBW, 17=InfraredBW), an.filmIntensity (0..100), an.grainEnabled (bool), an.grainIntensity (0..60), an.vignette (-60..40)\n"
        "- fx.monoEnabled (bool), fx.monoContrast (-50..80), fx.monoStructure (-50..80), fx.monoBurnEdges (0..60)\n"
        "- fx.hdrEnabled (bool), fx.hdrComp (0..80), fx.hdrStructure (-40..60), fx.hdrDepth (0..60)\n"
        "Prefer tasteful, natural edits without crushing blacks or oversoftening portraits."
    );
}

// ==============================================================================
// Execute Live AI Request (Cloud APIs & Local LLMs / SD WebUI)
// ==============================================================================
void AiController::cancelActiveRequest() {
    if (activeReply_) {
        activeReply_->abort();
        activeReply_ = nullptr;
    }
    if (isBusy_) {
        isBusy_ = false;
        emit busyChanged();
        setStatus(QStringLiteral("AI request cancelled"));
    }
}

void AiController::runAiEdit() {
    if (isBusy_ || !studio_) return;
    auto* cfg = findCfgConst(providerConfigs_, activeProviderId_);
    if (!cfg) return;

    QString key = effectiveApiKey(*cfg);
    if (cfg->category == "cloud" && key.isEmpty()) {
        lastErrorText_ = QString("No API key configured for %1. Enter a key, export %2, or switch to a Local LLM / Web Drop-In.")
                             .arg(cfg->name, cfg->envVarName);
        emit responseChanged();
        setStatus(lastErrorText_);
        return;
    }

    QImage preview = studio_->renderCurrentForAi(uploadMaxDim_);
    if (preview.isNull()) {
        lastErrorText_ = QStringLiteral("No active image loaded in canvas.");
        emit responseChanged();
        return;
    }

    QByteArray imgBytes;
    QBuffer buf(&imgBytes);
    buf.open(QIODevice::WriteOnly);
    if (editMode_ == 1) {
        preview.save(&buf, "PNG");
    } else {
        preview.save(&buf, "JPEG", 88);
    }
    QString base64Img = QString::fromLatin1(imgBytes.toBase64());

    isBusy_ = true;
    lastErrorText_.clear();
    pendingPatch_.clear();
    pendingPatchPreview_.clear();
    pendingEditedImage_ = QImage();
    emit busyChanged();
    emit responseChanged();
    setStatus(QString("Sending %1×%2 frame to %3 (%4)...")
                  .arg(preview.width()).arg(preview.height()).arg(cfg->name, cfg->modelId));

    const QString providerId = cfg->id;
    const QString model = cfg->modelId;
    const QString protocol = cfg->protocol;

    // --------------------------------------------------------------------------
    // MODE 1: Direct Generative Pixel Editing (OpenAI gpt-image-1 / Gemini Image / Local SD WebUI)
    // --------------------------------------------------------------------------
    if (editMode_ == 1) {
        if (protocol == "sdwebui") {
            QNetworkRequest req(QUrl(cfg->baseUrl + "/sdapi/v1/img2img"));
            req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
            req.setTransferTimeout(120000);
            QJsonObject body;
            body["init_images"] = QJsonArray{base64Img};
            body["prompt"] = promptText_;
            body["denoising_strength"] = img2imgDenoise_;
            body["steps"] = 24;
            body["width"] = preview.width();
            body["height"] = preview.height();

            activeReply_ = net_.post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
            connect(activeReply_, &QNetworkReply::finished, this, [this, providerId, model]() {
                QNetworkReply* r = activeReply_; activeReply_ = nullptr;
                isBusy_ = false; emit busyChanged();
                if (!r) return;
                r->deleteLater();
                if (r->error() != QNetworkReply::NoError) {
                    lastErrorText_ = r->errorString() + " " + QString::fromUtf8(r->readAll()).left(300);
                    emit responseChanged(); setStatus(QStringLiteral("SD WebUI img2img failed")); return;
                }
                auto doc = QJsonDocument::fromJson(r->readAll());
                auto imgs = doc.object()["images"].toArray();
                if (!imgs.isEmpty()) {
                    QImage outImg;
                    outImg.loadFromData(QByteArray::fromBase64(imgs[0].toString().toLatin1()));
                    handleEditedImageReply(providerId, model, outImg, "Local SD WebUI img2img completed", 0, 0);
                }
            });
            return;
        }

        if (protocol == "openai") {
            auto* multi = new QHttpMultiPart(QHttpMultiPart::FormDataType);
            QHttpPart modelPart;
            modelPart.setHeader(QNetworkRequest::ContentDispositionHeader, "form-data; name=\"model\"");
            modelPart.setBody((model.contains("image") ? model : QStringLiteral("gpt-image-1")).toUtf8());
            multi->append(modelPart);

            QHttpPart promptPart;
            promptPart.setHeader(QNetworkRequest::ContentDispositionHeader, "form-data; name=\"prompt\"");
            promptPart.setBody(promptText_.toUtf8());
            multi->append(promptPart);

            QHttpPart imgPart;
            imgPart.setHeader(QNetworkRequest::ContentTypeHeader, "image/png");
            imgPart.setHeader(QNetworkRequest::ContentDispositionHeader, "form-data; name=\"image\"; filename=\"kuvahaus.png\"");
            imgPart.setBody(imgBytes);
            multi->append(imgPart);

            QNetworkRequest req(QUrl(cfg->baseUrl + "/images/edits"));
            req.setRawHeader("Authorization", ("Bearer " + key).toUtf8());
            req.setTransferTimeout(120000);
            activeReply_ = net_.post(req, multi);
            multi->setParent(activeReply_);
            connect(activeReply_, &QNetworkReply::finished, this, [this, providerId, model]() {
                QNetworkReply* r = activeReply_; activeReply_ = nullptr;
                isBusy_ = false; emit busyChanged();
                if (!r) return;
                r->deleteLater();
                QByteArray raw = r->readAll();
                if (r->error() != QNetworkReply::NoError) {
                    lastErrorText_ = r->errorString() + " — " + QString::fromUtf8(raw).left(300);
                    emit responseChanged(); setStatus(QStringLiteral("OpenAI image edit failed")); return;
                }
                auto doc = QJsonDocument::fromJson(raw);
                auto arr = doc.object()["data"].toArray();
                if (!arr.isEmpty()) {
                    QString b64 = arr[0].toObject()["b64_json"].toString();
                    QImage outImg;
                    outImg.loadFromData(QByteArray::fromBase64(b64.toLatin1()));
                    auto usage = doc.object()["usage"].toObject();
                    handleEditedImageReply(providerId, model, outImg, "OpenAI generative image edit ready",
                                           usage["input_tokens"].toInt(estInputTokens_),
                                           usage["output_tokens"].toInt(estOutputTokens_));
                }
            });
            return;
        }

        if (protocol == "gemini") {
            QString urlStr = cfg->baseUrl + "/models/" + model + ":generateContent";
            if (cfg->connectionMode != "oauth_bearer") urlStr += "?key=" + key;
            QNetworkRequest req{QUrl{urlStr}};
            req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
            if (cfg->connectionMode == "oauth_bearer") req.setRawHeader("Authorization", ("Bearer " + key).toUtf8());
            req.setTransferTimeout(120000);

            QJsonObject inlineData;
            inlineData["mimeType"] = "image/png";
            inlineData["data"] = base64Img;
            QJsonObject imgPart; imgPart["inlineData"] = inlineData;
            QJsonObject txtPart; txtPart["text"] = promptText_;
            QJsonObject content; content["parts"] = QJsonArray{txtPart, imgPart};
            QJsonObject genCfg; genCfg["responseModalities"] = QJsonArray{"TEXT", "IMAGE"};
            QJsonObject body;
            body["contents"] = QJsonArray{content};
            body["generationConfig"] = genCfg;

            activeReply_ = net_.post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
            connect(activeReply_, &QNetworkReply::finished, this, [this, providerId, model]() {
                QNetworkReply* r = activeReply_; activeReply_ = nullptr;
                isBusy_ = false; emit busyChanged();
                if (!r) return;
                r->deleteLater();
                QByteArray raw = r->readAll();
                if (r->error() != QNetworkReply::NoError) {
                    lastErrorText_ = r->errorString() + " — " + QString::fromUtf8(raw).left(300);
                    emit responseChanged(); setStatus(QStringLiteral("Gemini image edit failed")); return;
                }
                auto doc = QJsonDocument::fromJson(raw);
                auto parts = doc.object()["candidates"].toArray()[0].toObject()["content"].toObject()["parts"].toArray();
                QString note;
                QImage outImg;
                for (const auto& pv : parts) {
                    auto po = pv.toObject();
                    if (po.contains("text")) note += po["text"].toString();
                    if (po.contains("inlineData")) {
                        outImg.loadFromData(QByteArray::fromBase64(po["inlineData"].toObject()["data"].toString().toLatin1()));
                    }
                }
                auto um = doc.object()["usageMetadata"].toObject();
                if (!outImg.isNull()) {
                    handleEditedImageReply(providerId, model, outImg, note.isEmpty() ? "Gemini image edit ready" : note,
                                           um["promptTokenCount"].toInt(estInputTokens_),
                                           um["candidatesTokenCount"].toInt(estOutputTokens_));
                } else {
                    lastResponseText_ = note.isEmpty() ? "Model returned text without an image; try selecting an image-generation model or switch to Smart Slider mode." : note;
                    emit responseChanged();
                }
            });
            return;
        }
    }

    // --------------------------------------------------------------------------
    // MODE 0: Non-Destructive Smart Slider Recipe (OpenAI / Gemini / Claude / Ollama / Local OpenAI)
    // --------------------------------------------------------------------------
    const QString sysPrompt = buildSystemInstruction();

    if (protocol == "gemini") {
        QString urlStr = cfg->baseUrl + "/models/" + model + ":generateContent";
        if (cfg->connectionMode != "oauth_bearer") urlStr += "?key=" + key;
        QNetworkRequest req{QUrl{urlStr}};
        req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
        if (cfg->connectionMode == "oauth_bearer") req.setRawHeader("Authorization", ("Bearer " + key).toUtf8());
        req.setTransferTimeout(60000);

        QJsonObject inlineData;
        inlineData["mimeType"] = "image/jpeg";
        inlineData["data"] = base64Img;
        QJsonObject imgPart; imgPart["inlineData"] = inlineData;
        QJsonObject txtPart; txtPart["text"] = sysPrompt + "\n\nUser request: " + promptText_;
        QJsonObject content; content["parts"] = QJsonArray{txtPart, imgPart};
        QJsonObject body; body["contents"] = QJsonArray{content};

        activeReply_ = net_.post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
        connect(activeReply_, &QNetworkReply::finished, this, [this, providerId, model]() {
            QNetworkReply* r = activeReply_; activeReply_ = nullptr;
            isBusy_ = false; emit busyChanged();
            if (!r) return;
            r->deleteLater();
            QByteArray raw = r->readAll();
            if (r->error() != QNetworkReply::NoError) {
                lastErrorText_ = r->errorString() + " — " + QString::fromUtf8(raw).left(300);
                emit responseChanged(); setStatus(QStringLiteral("Gemini request failed")); return;
            }
            auto doc = QJsonDocument::fromJson(raw);
            QString replyTxt = doc.object()["candidates"].toArray()[0].toObject()["content"].toObject()["parts"].toArray()[0].toObject()["text"].toString();
            auto um = doc.object()["usageMetadata"].toObject();
            handleVisionRecipeReply(providerId, model, replyTxt,
                                    um["promptTokenCount"].toInt(estInputTokens_),
                                    um["candidatesTokenCount"].toInt(estOutputTokens_));
        });
    } else if (protocol == "anthropic") {
        QNetworkRequest req(QUrl(cfg->baseUrl + "/messages"));
        req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
        req.setRawHeader("x-api-key", key.toUtf8());
        req.setRawHeader("anthropic-version", "2023-06-01");
        req.setTransferTimeout(60000);

        QJsonObject src; src["type"] = "base64"; src["media_type"] = "image/jpeg"; src["data"] = base64Img;
        QJsonObject imgBlock; imgBlock["type"] = "image"; imgBlock["source"] = src;
        QJsonObject txtBlock; txtBlock["type"] = "text"; txtBlock["text"] = promptText_;
        QJsonObject userMsg; userMsg["role"] = "user"; userMsg["content"] = QJsonArray{imgBlock, txtBlock};
        QJsonObject body;
        body["model"] = model;
        body["max_tokens"] = 700;
        body["system"] = sysPrompt;
        body["messages"] = QJsonArray{userMsg};

        activeReply_ = net_.post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
        connect(activeReply_, &QNetworkReply::finished, this, [this, providerId, model]() {
            QNetworkReply* r = activeReply_; activeReply_ = nullptr;
            isBusy_ = false; emit busyChanged();
            if (!r) return;
            r->deleteLater();
            QByteArray raw = r->readAll();
            if (r->error() != QNetworkReply::NoError) {
                lastErrorText_ = r->errorString() + " — " + QString::fromUtf8(raw).left(300);
                emit responseChanged(); setStatus(QStringLiteral("Claude request failed")); return;
            }
            auto doc = QJsonDocument::fromJson(raw);
            QString replyTxt = doc.object()["content"].toArray()[0].toObject()["text"].toString();
            auto usage = doc.object()["usage"].toObject();
            handleVisionRecipeReply(providerId, model, replyTxt,
                                    usage["input_tokens"].toInt(estInputTokens_),
                                    usage["output_tokens"].toInt(estOutputTokens_));
        });
    } else if (protocol == "ollama") {
        QNetworkRequest req(QUrl(cfg->baseUrl + "/api/chat"));
        req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
        req.setTransferTimeout(120000);

        QJsonObject sysMsg; sysMsg["role"] = "system"; sysMsg["content"] = sysPrompt;
        QJsonObject usrMsg; usrMsg["role"] = "user"; usrMsg["content"] = promptText_;
        usrMsg["images"] = QJsonArray{base64Img};
        QJsonObject body;
        body["model"] = model;
        body["stream"] = false;
        body["messages"] = QJsonArray{sysMsg, usrMsg};

        activeReply_ = net_.post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
        connect(activeReply_, &QNetworkReply::finished, this, [this, providerId, model]() {
            QNetworkReply* r = activeReply_; activeReply_ = nullptr;
            isBusy_ = false; emit busyChanged();
            if (!r) return;
            r->deleteLater();
            QByteArray raw = r->readAll();
            if (r->error() != QNetworkReply::NoError) {
                lastErrorText_ = r->errorString() + " — " + QString::fromUtf8(raw).left(300);
                emit responseChanged(); setStatus(QStringLiteral("Ollama request failed")); return;
            }
            auto doc = QJsonDocument::fromJson(raw);
            QString replyTxt = doc.object()["message"].toObject()["content"].toString();
            handleVisionRecipeReply(providerId, model, replyTxt,
                                    doc.object()["prompt_eval_count"].toInt(estInputTokens_),
                                    doc.object()["eval_count"].toInt(estOutputTokens_));
        });
    } else {
        // OpenAI / OpenRouter / LM Studio / llama.cpp / vLLM / Magnitude / Custom OpenAI-Compatible
        QNetworkRequest req(QUrl(cfg->baseUrl + "/chat/completions"));
        req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
        if (!key.isEmpty()) req.setRawHeader("Authorization", ("Bearer " + key).toUtf8());
        req.setTransferTimeout(90000);

        QJsonObject sysMsg; sysMsg["role"] = "system"; sysMsg["content"] = sysPrompt;
        QJsonObject txtPart; txtPart["type"] = "text"; txtPart["text"] = promptText_;
        QJsonObject urlObj; urlObj["url"] = "data:image/jpeg;base64," + base64Img;
        QJsonObject imgPart; imgPart["type"] = "image_url"; imgPart["image_url"] = urlObj;
        QJsonObject usrMsg; usrMsg["role"] = "user"; usrMsg["content"] = QJsonArray{txtPart, imgPart};

        QJsonObject body;
        body["model"] = model;
        body["max_tokens"] = 700;
        body["messages"] = QJsonArray{sysMsg, usrMsg};

        activeReply_ = net_.post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
        connect(activeReply_, &QNetworkReply::finished, this, [this, providerId, model]() {
            QNetworkReply* r = activeReply_; activeReply_ = nullptr;
            isBusy_ = false; emit busyChanged();
            if (!r) return;
            r->deleteLater();
            QByteArray raw = r->readAll();
            if (r->error() != QNetworkReply::NoError) {
                lastErrorText_ = r->errorString() + " — " + QString::fromUtf8(raw).left(300);
                emit responseChanged(); setStatus(QStringLiteral("AI request failed")); return;
            }
            auto doc = QJsonDocument::fromJson(raw);
            QString replyTxt = doc.object()["choices"].toArray()[0].toObject()["message"].toObject()["content"].toString();
            auto usage = doc.object()["usage"].toObject();
            handleVisionRecipeReply(providerId, model, replyTxt,
                                    usage["prompt_tokens"].toInt(estInputTokens_),
                                    usage["completion_tokens"].toInt(estOutputTokens_));
        });
    }
}

void AiController::handleVisionRecipeReply(const QString& providerId, const QString& model,
                                           const QString& rawText, int inTok, int outTok) {
    QString explanation;
    pendingPatch_ = parseAiSliderJson(rawText, &explanation);
    lastResponseText_ = explanation;

    pendingPatchPreview_.clear();
    for (auto it = pendingPatch_.begin(); it != pendingPatch_.end(); ++it) {
        QVariantMap row;
        row["key"] = it.key();
        row["value"] = it.value().toString();
        pendingPatchPreview_.append(row);
    }

    auto est = estimateTokensAndCost(providerId, model, uploadMaxDim_, (uploadMaxDim_ * 2) / 3, promptText_.size(), 0);
    double actualCost = est["isLocal"].toBool() ? 0.0
        : est["costUsd"].toDouble() * (static_cast<double>(std::max(1, inTok + outTok)) /
                                       std::max(1, est["inputTokens"].toInt() + est["outputTokens"].toInt()));
    recordUsage(providerId, inTok, outTok, 0, actualCost);

    emit responseChanged();
    if (!pendingPatch_.isEmpty() && autoApplyEdits_) {
        applyPendingPatch();
    } else if (!pendingPatch_.isEmpty()) {
        setStatus(QString("AI proposed %1 non-destructive slider adjustments — click Apply AI Recipe").arg(pendingPatch_.size()));
    } else {
        setStatus(QStringLiteral("AI response received"));
    }
}

void AiController::handleEditedImageReply(const QString& providerId, const QString& model,
                                          const QImage& editedImg, const QString& note, int inTok, int outTok) {
    pendingEditedImage_ = editedImg;
    lastResponseText_ = note;
    auto est = estimateTokensAndCost(providerId, model, uploadMaxDim_, (uploadMaxDim_ * 2) / 3, promptText_.size(), 1);
    recordUsage(providerId, inTok, outTok, 1, est["costUsd"].toDouble());
    emit responseChanged();
    if (!pendingEditedImage_.isNull() && autoApplyEdits_) {
        applyPendingEditedImage();
    } else {
        setStatus(QStringLiteral("AI edited image received — click Apply Image to Canvas"));
    }
}

void AiController::applyPendingPatch() {
    if (pendingPatch_.isEmpty() || !studio_) return;
    studio_->applyAiParameterPatch(pendingPatch_);
    setStatus(QString("Applied %1 AI adjustments non-destructively (Ctrl+Z to undo)").arg(pendingPatch_.size()));
}

void AiController::applyPendingEditedImage() {
    if (pendingEditedImage_.isNull() || !studio_) return;
    studio_->applyAiEditedImage(pendingEditedImage_, QString("ArtsyIntel (%1)").arg(activeProviderId_));
    setStatus(QStringLiteral("Applied AI edited image to live canvas (Revert to Original available anytime)"));
}

// ==============================================================================
// Web Drop-In Staging, Clipboard & Download Integration
// ==============================================================================
QString AiController::stageCurrentPhotoForDrop(bool copyToClipboard) {
    if (!studio_) return {};
    QImage img = studio_->renderCurrentForAi(std::max(1024, uploadMaxDim_));
    if (img.isNull()) return {};

    QString stageDir = dataDirPath() + "/ai_stage";
    QDir().mkpath(stageDir);
    QString outPath = stageDir + "/kuvahaus_staged_photo.png";
    img.save(outPath, "PNG");
    stagedPhotoPath_ = outPath;
    emit webStateChanged();

    if (copyToClipboard) {
        if (auto* cb = QGuiApplication::clipboard()) {
            auto* mime = new QMimeData();
            mime->setImageData(img);
            mime->setUrls({QUrl::fromLocalFile(outPath)});
            cb->setMimeData(mime);
        }
        setStatus(QStringLiteral("Staged & copied photo to clipboard — press Ctrl+V or drag thumbnail into Web AI!"));
    }
    return outPath;
}

bool AiController::importEditedFromClipboard() {
    if (!studio_) return false;
    auto* cb = QGuiApplication::clipboard();
    if (!cb) return false;
    QImage img = cb->image();
    if (img.isNull() && cb->mimeData() && cb->mimeData()->hasUrls()) {
        for (const QUrl& u : cb->mimeData()->urls()) {
            if (u.isLocalFile()) {
                QImage fromFile(u.toLocalFile());
                if (!fromFile.isNull()) { img = fromFile; break; }
            }
        }
    }
    if (img.isNull()) {
        setStatus(QStringLiteral("No image found in clipboard — right-click the edited photo in Web AI and choose Copy Image"));
        return false;
    }
    studio_->applyAiEditedImage(img, QStringLiteral("ArtsyIntel Web Clipboard"));
    setStatus(QString("Imported %1×%2 AI-edited image from clipboard into live canvas!").arg(img.width()).arg(img.height()));
    return true;
}

bool AiController::importEditedFromFile(const QString& filePath) {
    if (!studio_) return false;
    QString local = filePath.startsWith("file://") ? QUrl(filePath).toLocalFile() : filePath;
    QImage img(local);
    if (img.isNull()) {
        setStatus(QString("Could not load image: %1").arg(local));
        return false;
    }
    studio_->applyAiEditedImage(img, QString("ArtsyIntel (%1)").arg(QFileInfo(local).fileName()));
    setStatus(QString("Imported AI edit %1 into live canvas!").arg(QFileInfo(local).fileName()));
    return true;
}

void AiController::notifyWebDownloadFinished(const QString& localPath) {
    lastDownloadedFile_ = localPath;
    emit webStateChanged();
    setStatus(QString("Web AI downloaded %1 — click Import Latest Download to load into canvas!").arg(QFileInfo(localPath).fileName()));
}

void AiController::openInExternalBrowser(const QString& url) {
    QDesktopServices::openUrl(QUrl(url));
    setStatus(QString("Opened %1 in system browser (photo already copied to clipboard!)").arg(url));
}

// ==============================================================================
// Usage Tracking & Persistent Config (0600 permissions)
// ==============================================================================
void AiController::recordUsage(const QString& providerId, int inTok, int outTok, int imgCount, double costUsd) {
    auto& b = usageByProvider_[providerId];
    b.requests += 1;
    b.inputTokens += inTok;
    b.outputTokens += outTok;
    b.editedImages += imgCount;
    b.estimatedUsd += costUsd;

    totalRequests_ += 1;
    totalInputTokens_ += inTok;
    totalOutputTokens_ += outTok;
    totalEditedImages_ += imgCount;
    totalSpendUsd_ += costUsd;
    saveUsageStats();
    emit usageStatsChanged();
}

QVariantList AiController::providerUsageBreakdown() const {
    QVariantList out;
    for (auto it = usageByProvider_.begin(); it != usageByProvider_.end(); ++it) {
        QVariantMap m;
        m["providerId"] = it.key();
        m["requests"] = it.value().requests;
        m["inputTokens"] = it.value().inputTokens;
        m["outputTokens"] = it.value().outputTokens;
        m["editedImages"] = it.value().editedImages;
        m["estimatedUsd"] = it.value().estimatedUsd;
        out.append(m);
    }
    return out;
}

void AiController::resetUsageStats() {
    usageByProvider_.clear();
    totalRequests_ = 0;
    totalInputTokens_ = 0;
    totalOutputTokens_ = 0;
    totalEditedImages_ = 0;
    totalSpendUsd_ = 0.0;
    saveUsageStats();
    emit usageStatsChanged();
    setStatus(QStringLiteral("Reset ArtsyIntel estimated usage counters"));
}

void AiController::loadConfig() {
    QFile f(configDirPath() + "/ai_config.json");
    if (!f.open(QIODevice::ReadOnly)) return;
    auto doc = QJsonDocument::fromJson(f.readAll());
    if (!doc.isObject()) return;
    QJsonObject root = doc.object();
    activeProviderId_ = root.value("activeProviderId").toString(activeProviderId_);
    editMode_ = root.value("editMode").toInt(editMode_);
    uploadMaxDim_ = root.value("uploadMaxDim").toInt(uploadMaxDim_);
    autoApplyEdits_ = root.value("autoApplyEdits").toBool(autoApplyEdits_);

    QJsonObject provs = root.value("providers").toObject();
    for (auto& cfg : providerConfigs_) {
        if (!provs.contains(cfg.id)) continue;
        auto po = provs[cfg.id].toObject();
        cfg.connectionMode = po.value("connectionMode").toString(cfg.connectionMode);
        cfg.apiKey = po.value("apiKey").toString();
        cfg.baseUrl = po.value("baseUrl").toString(cfg.baseUrl);
        cfg.modelId = po.value("modelId").toString(cfg.modelId);
    }

    customLocalEndpoints_.clear();
    for (const auto& v : root.value("customLocal").toArray()) {
        auto m = v.toObject().toVariantMap();
        if (!m["id"].toString().isEmpty()) {
            customLocalEndpoints_.append(m);
            ProviderCfg cfg;
            cfg.id = m["id"].toString();
            cfg.name = m["name"].toString() + " (Custom Local)";
            cfg.category = "local";
            cfg.connectionMode = "local_http";
            cfg.apiKey = m["apiKey"].toString();
            cfg.baseUrl = m["url"].toString();
            cfg.modelId = m["model"].toString();
            cfg.defaultModels = {cfg.modelId};
            cfg.webUrl = cfg.baseUrl;
            cfg.protocol = m.value("protocol", QStringLiteral("openai")).toString();
            cfg.supportsImageEdit = (cfg.protocol == "sdwebui");
            providerConfigs_.append(cfg);
        }
    }
}

void AiController::saveConfig() {
    QJsonObject root;
    root["activeProviderId"] = activeProviderId_;
    root["editMode"] = editMode_;
    root["uploadMaxDim"] = uploadMaxDim_;
    root["autoApplyEdits"] = autoApplyEdits_;

    QJsonObject provs;
    for (const auto& cfg : providerConfigs_) {
        if (cfg.id.startsWith("custom_")) continue;
        QJsonObject po;
        po["connectionMode"] = cfg.connectionMode;
        po["apiKey"] = cfg.apiKey;
        po["baseUrl"] = cfg.baseUrl;
        po["modelId"] = cfg.modelId;
        provs[cfg.id] = po;
    }
    root["providers"] = provs;

    QJsonArray cust;
    for (const auto& v : customLocalEndpoints_) {
        cust.append(QJsonObject::fromVariantMap(v.toMap()));
    }
    root["customLocal"] = cust;

    QString path = configDirPath() + "/ai_config.json";
    QFile f(path);
    if (f.open(QIODevice::WriteOnly)) {
        f.write(QJsonDocument(root).toJson(QJsonDocument::Indented));
        f.close();
        QFile::setPermissions(path, QFileDevice::ReadOwner | QFileDevice::WriteOwner);
    }
}

void AiController::loadUsageStats() {
    QFile f(configDirPath() + "/ai_usage.json");
    if (!f.open(QIODevice::ReadOnly)) return;
    auto doc = QJsonDocument::fromJson(f.readAll());
    if (!doc.isObject()) return;
    auto root = doc.object();
    totalRequests_ = root.value("totalRequests").toInt();
    totalInputTokens_ = root.value("totalInputTokens").toInt();
    totalOutputTokens_ = root.value("totalOutputTokens").toInt();
    totalEditedImages_ = root.value("totalEditedImages").toInt();
    totalSpendUsd_ = root.value("totalSpendUsd").toDouble();
    auto byProv = root.value("byProvider").toObject();
    for (auto it = byProv.begin(); it != byProv.end(); ++it) {
        auto o = it.value().toObject();
        UsageBucket b;
        b.requests = o["requests"].toInt();
        b.inputTokens = o["inputTokens"].toInt();
        b.outputTokens = o["outputTokens"].toInt();
        b.editedImages = o["editedImages"].toInt();
        b.estimatedUsd = o["estimatedUsd"].toDouble();
        usageByProvider_[it.key()] = b;
    }
}

void AiController::saveUsageStats() {
    QJsonObject root;
    root["totalRequests"] = totalRequests_;
    root["totalInputTokens"] = totalInputTokens_;
    root["totalOutputTokens"] = totalOutputTokens_;
    root["totalEditedImages"] = totalEditedImages_;
    root["totalSpendUsd"] = totalSpendUsd_;
    QJsonObject byProv;
    for (auto it = usageByProvider_.begin(); it != usageByProvider_.end(); ++it) {
        QJsonObject o;
        o["requests"] = it.value().requests;
        o["inputTokens"] = it.value().inputTokens;
        o["outputTokens"] = it.value().outputTokens;
        o["editedImages"] = it.value().editedImages;
        o["estimatedUsd"] = it.value().estimatedUsd;
        byProv[it.key()] = o;
    }
    root["byProvider"] = byProv;
    QFile f(configDirPath() + "/ai_usage.json");
    if (f.open(QIODevice::WriteOnly)) {
        f.write(QJsonDocument(root).toJson(QJsonDocument::Indented));
    }
}

void AiController::setStatus(const QString& msg) {
    aiStatusText_ = msg;
    emit statusChanged();
}
