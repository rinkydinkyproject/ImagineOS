#pragma once

#include <QImage>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QObject>
#include <QString>
#include <QVariantList>
#include <QVariantMap>

class StudioController;

class AiController : public QObject {
    Q_OBJECT

    // Provider & Connection Configuration
    Q_PROPERTY(QVariantList providers READ providers NOTIFY providersChanged)
    Q_PROPERTY(QString activeProviderId READ activeProviderId WRITE setActiveProviderId NOTIFY configChanged)
    Q_PROPERTY(QString connectionMode READ connectionMode WRITE setConnectionMode NOTIFY configChanged)
    Q_PROPERTY(QString apiKey READ apiKey WRITE setApiKey NOTIFY configChanged)
    Q_PROPERTY(bool apiKeyFromEnv READ apiKeyFromEnv NOTIFY configChanged)
    Q_PROPERTY(QString baseUrl READ baseUrl WRITE setBaseUrl NOTIFY configChanged)
    Q_PROPERTY(QString modelId READ modelId WRITE setModelId NOTIFY configChanged)
    Q_PROPERTY(QStringList availableModels READ availableModels NOTIFY configChanged)
    Q_PROPERTY(int editMode READ editMode WRITE setEditMode NOTIFY configChanged)
    Q_PROPERTY(int uploadMaxDim READ uploadMaxDim WRITE setUploadMaxDim NOTIFY configChanged)
    Q_PROPERTY(bool autoApplyEdits READ autoApplyEdits WRITE setAutoApplyEdits NOTIFY configChanged)
    Q_PROPERTY(double img2imgDenoise READ img2imgDenoise WRITE setImg2imgDenoise NOTIFY configChanged)

    // Local LLM / Image Server Auto-Detection
    Q_PROPERTY(bool isDetectingLocal READ isDetectingLocal NOTIFY localServersChanged)
    Q_PROPERTY(QVariantList detectedLocalServers READ detectedLocalServers NOTIFY localServersChanged)
    Q_PROPERTY(QVariantList customLocalEndpoints READ customLocalEndpoints NOTIFY localServersChanged)

    // Pre-Flight & Cumulative Usage / Cost Estimator
    Q_PROPERTY(int estimatedInputTokens READ estimatedInputTokens NOTIFY estimateChanged)
    Q_PROPERTY(int estimatedOutputTokens READ estimatedOutputTokens NOTIFY estimateChanged)
    Q_PROPERTY(double estimatedRequestCostUsd READ estimatedRequestCostUsd NOTIFY estimateChanged)
    Q_PROPERTY(QString estimatedCostSummary READ estimatedCostSummary NOTIFY estimateChanged)
    Q_PROPERTY(int totalRequests READ totalRequests NOTIFY usageStatsChanged)
    Q_PROPERTY(int totalInputTokens READ totalInputTokens NOTIFY usageStatsChanged)
    Q_PROPERTY(int totalOutputTokens READ totalOutputTokens NOTIFY usageStatsChanged)
    Q_PROPERTY(int totalEditedImages READ totalEditedImages NOTIFY usageStatsChanged)
    Q_PROPERTY(double totalEstimatedSpendUsd READ totalEstimatedSpendUsd NOTIFY usageStatsChanged)
    Q_PROPERTY(QVariantList providerUsageBreakdown READ providerUsageBreakdown NOTIFY usageStatsChanged)

    // Active Request State & Results
    Q_PROPERTY(bool isBusy READ isBusy NOTIFY busyChanged)
    Q_PROPERTY(QString promptText READ promptText WRITE setPromptText NOTIFY promptChanged)
    Q_PROPERTY(QString lastResponseText READ lastResponseText NOTIFY responseChanged)
    Q_PROPERTY(QString lastErrorText READ lastErrorText NOTIFY responseChanged)
    Q_PROPERTY(bool hasPendingPatch READ hasPendingPatch NOTIFY responseChanged)
    Q_PROPERTY(QVariantList pendingPatchPreview READ pendingPatchPreview NOTIFY responseChanged)
    Q_PROPERTY(bool hasPendingEditedImage READ hasPendingEditedImage NOTIFY responseChanged)
    Q_PROPERTY(QString aiStatusText READ aiStatusText NOTIFY statusChanged)

    // Web Drop-In Studio Bridge
    Q_PROPERTY(QVariantList webProviders READ webProviders CONSTANT)
    Q_PROPERTY(QString activeWebUrl READ activeWebUrl WRITE setActiveWebUrl NOTIFY webStateChanged)
    Q_PROPERTY(QString stagedPhotoPath READ stagedPhotoPath NOTIFY webStateChanged)
    Q_PROPERTY(QString lastDownloadedFile READ lastDownloadedFile NOTIFY webStateChanged)
    Q_PROPERTY(QString webProfilePath READ webProfilePath CONSTANT)

public:
    struct ProviderCfg {
        QString id;
        QString name;
        QString category;        // "cloud" | "local"
        QString connectionMode;  // "api_key" | "oauth_bearer" | "local_http" | "web"
        QString apiKey;
        QString envVarName;
        QString baseUrl;
        QString modelId;
        QStringList defaultModels;
        QString webUrl;
        bool supportsImageEdit = false;
        QString protocol;        // "openai" | "gemini" | "anthropic" | "ollama" | "sdwebui"
    };

    explicit AiController(StudioController* studio, QObject* parent = nullptr);

    QVariantList providers() const { return providers_; }
    QString activeProviderId() const { return activeProviderId_; }
    void setActiveProviderId(const QString& id);

    QString connectionMode() const;
    void setConnectionMode(const QString& mode);
    QString apiKey() const;
    void setApiKey(const QString& key);
    bool apiKeyFromEnv() const;
    QString baseUrl() const;
    void setBaseUrl(const QString& url);
    QString modelId() const;
    void setModelId(const QString& model);
    QStringList availableModels() const;

    int editMode() const { return editMode_; }
    void setEditMode(int m);
    int uploadMaxDim() const { return uploadMaxDim_; }
    void setUploadMaxDim(int d);
    bool autoApplyEdits() const { return autoApplyEdits_; }
    void setAutoApplyEdits(bool v);
    double img2imgDenoise() const { return img2imgDenoise_; }
    void setImg2imgDenoise(double v);

    bool isDetectingLocal() const { return isDetectingLocal_; }
    QVariantList detectedLocalServers() const { return detectedLocalServers_; }
    QVariantList customLocalEndpoints() const { return customLocalEndpoints_; }

    int estimatedInputTokens() const { return estInputTokens_; }
    int estimatedOutputTokens() const { return estOutputTokens_; }
    double estimatedRequestCostUsd() const { return estCostUsd_; }
    QString estimatedCostSummary() const { return estCostSummary_; }

    int totalRequests() const { return totalRequests_; }
    int totalInputTokens() const { return totalInputTokens_; }
    int totalOutputTokens() const { return totalOutputTokens_; }
    int totalEditedImages() const { return totalEditedImages_; }
    double totalEstimatedSpendUsd() const { return totalSpendUsd_; }
    QVariantList providerUsageBreakdown() const;

    bool isBusy() const { return isBusy_; }
    QString promptText() const { return promptText_; }
    void setPromptText(const QString& t);
    QString lastResponseText() const { return lastResponseText_; }
    QString lastErrorText() const { return lastErrorText_; }
    bool hasPendingPatch() const { return !pendingPatch_.isEmpty(); }
    QVariantList pendingPatchPreview() const { return pendingPatchPreview_; }
    bool hasPendingEditedImage() const { return !pendingEditedImage_.isNull(); }
    QString aiStatusText() const { return aiStatusText_; }

    QVariantList webProviders() const;
    QString activeWebUrl() const { return activeWebUrl_; }
    void setActiveWebUrl(const QString& url);
    QString stagedPhotoPath() const { return stagedPhotoPath_; }
    QString lastDownloadedFile() const { return lastDownloadedFile_; }
    QString webProfilePath() const;

    // Actions
    Q_INVOKABLE void detectLocalServers();
    Q_INVOKABLE void selectDetectedLocalServer(const QString& providerId, const QString& baseUrl, const QString& modelName);
    Q_INVOKABLE bool addCustomLocalEndpoint(const QString& name, const QString& url, const QString& protocol, const QString& model, const QString& apiKey);
    Q_INVOKABLE bool removeCustomLocalEndpoint(const QString& id);
    Q_INVOKABLE void testActiveConnection();

    Q_INVOKABLE void runAiEdit();
    Q_INVOKABLE void cancelActiveRequest();
    Q_INVOKABLE void applyPendingPatch();
    Q_INVOKABLE void applyPendingEditedImage();
    Q_INVOKABLE void resetUsageStats();

    // Web Drop-In Bridge Actions
    Q_INVOKABLE QString stageCurrentPhotoForDrop(bool copyToClipboard = true);
    Q_INVOKABLE bool importEditedFromClipboard();
    Q_INVOKABLE bool importEditedFromFile(const QString& filePath);
    Q_INVOKABLE void notifyWebDownloadFinished(const QString& localPath);
    Q_INVOKABLE void openInExternalBrowser(const QString& url);

    // Pure helpers exposed for unit testing
    static QVariantMap estimateTokensAndCost(const QString& providerId, const QString& modelId,
                                             int imgWidth, int imgHeight, int promptChars, int editMode);
    static QVariantMap parseAiSliderJson(const QString& rawText, QString* explanationOut = nullptr);

signals:
    void providersChanged();
    void configChanged();
    void localServersChanged();
    void estimateChanged();
    void usageStatsChanged();
    void busyChanged();
    void promptChanged();
    void responseChanged();
    void statusChanged();
    void webStateChanged();

private:
    struct UsageBucket {
        int requests = 0;
        int inputTokens = 0;
        int outputTokens = 0;
        int editedImages = 0;
        double estimatedUsd = 0.0;
    };

    void initDefaultProviders();
    void rebuildProvidersModel();
    void loadConfig();
    void saveConfig();
    void loadUsageStats();
    void saveUsageStats();
    void updateEstimate();
    void recordUsage(const QString& providerId, int inTok, int outTok, int imgCount, double costUsd);
    QString effectiveApiKey(const ProviderCfg& cfg) const;
    QString buildSystemInstruction() const;
    void handleVisionRecipeReply(const QString& providerId, const QString& model,
                                 const QString& rawText, int inTok, int outTok);
    void handleEditedImageReply(const QString& providerId, const QString& model,
                                const QImage& editedImg, const QString& note, int inTok, int outTok);
    void setStatus(const QString& msg);

    StudioController* studio_ = nullptr;
    QNetworkAccessManager net_;
    QNetworkReply* activeReply_ = nullptr;

    QList<ProviderCfg> providerConfigs_;
    QVariantList providers_;
    QString activeProviderId_ = QStringLiteral("openai");
    int editMode_ = 0;           // 0 = Non-Destructive Slider Recipe, 1 = Direct AI Pixel Edit
    int uploadMaxDim_ = 1024;
    bool autoApplyEdits_ = true;
    double img2imgDenoise_ = 0.45;

    bool isDetectingLocal_ = false;
    int pendingProbes_ = 0;
    QVariantList detectedLocalServers_;
    QVariantList customLocalEndpoints_;

    int estInputTokens_ = 0;
    int estOutputTokens_ = 0;
    double estCostUsd_ = 0.0;
    QString estCostSummary_;

    int totalRequests_ = 0;
    int totalInputTokens_ = 0;
    int totalOutputTokens_ = 0;
    int totalEditedImages_ = 0;
    double totalSpendUsd_ = 0.0;
    QHash<QString, UsageBucket> usageByProvider_;

    bool isBusy_ = false;
    QString promptText_ = QStringLiteral("Enhance lighting, color balance, and micro-contrast while keeping skin tones natural.");
    QString lastResponseText_;
    QString lastErrorText_;
    QVariantMap pendingPatch_;
    QVariantList pendingPatchPreview_;
    QImage pendingEditedImage_;
    QString aiStatusText_ = QStringLiteral("ArtsyIntel Ready — Select a cloud API, auto-detected local LLM, or Web Drop-In");

    QString activeWebUrl_ = QStringLiteral("https://chatgpt.com");
    QString stagedPhotoPath_;
    QString lastDownloadedFile_;
};
