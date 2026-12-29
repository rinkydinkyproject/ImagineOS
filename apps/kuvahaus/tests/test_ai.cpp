#include <QCoreApplication>
#include <cmath>
#include <iostream>

#include "ai_controller.hpp"

static int gPassed = 0;
static int gFailed = 0;

#define AI_CHECK(cond, msg) do { \
    if (cond) { ++gPassed; std::cout << "  [PASS] " << msg << "\n"; } \
    else { ++gFailed; std::cerr << "  [FAIL] " << msg << "\n"; } \
} while (0)

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    std::cout << "=== ArtsyIntel AI Provider, Cost Estimator & Parser Tests ===\n";

    // 1. Token & USD cost estimation across Cloud vs Local LLMs
    {
        auto oai = AiController::estimateTokensAndCost("openai", "gpt-4o", 1024, 768, 120, 0);
        AI_CHECK(oai["inputTokens"].toInt() > 500 && oai["costUsd"].toDouble() > 0.001 && !oai["isLocal"].toBool(),
                 "OpenAI GPT-4o vision tile token & USD estimate");

        auto gem = AiController::estimateTokensAndCost("gemini", "gemini-2.5-flash", 1024, 768, 120, 0);
        AI_CHECK(gem["inputTokens"].toInt() > 400 && gem["costUsd"].toDouble() > 0.0 && gem["costUsd"].toDouble() < oai["costUsd"].toDouble(),
                 "Google Gemini 2.5 Flash vision token & cost estimate");

        auto claude = AiController::estimateTokensAndCost("anthropic", "claude-sonnet-4-20250514", 1024, 768, 120, 0);
        AI_CHECK(claude["inputTokens"].toInt() > 1000 && claude["costUsd"].toDouble() > 0.003,
                 "Anthropic Claude vision pixel-area token & cost estimate");

        auto local = AiController::estimateTokensAndCost("ollama", "qwen2.5vl:latest", 1024, 768, 120, 0);
        AI_CHECK(local["isLocal"].toBool() && local["costUsd"].toDouble() == 0.0 && local["summary"].toString().contains("Local / Free"),
                 "Local Ollama LLM reports $0.00 cost");

        auto imgEdit = AiController::estimateTokensAndCost("openai", "gpt-image-1", 1024, 1024, 80, 1);
        AI_CHECK(imgEdit["costUsd"].toDouble() >= 0.04,
                 "OpenAI gpt-image-1 direct pixel edit includes per-image fee");
    }

    // 2. Structured JSON Slider Recipe parsing & whitelist safety
    {
        QString raw = QStringLiteral(
            "Here is my color grade recommendation:\n"
            "```json\n"
            "{\n"
            "  \"explanation\": \"Warm golden portrait with lifted shadows and light vibrance.\",\n"
            "  \"params\": {\n"
            "    \"dev.exposure\": 0.25,\n"
            "    \"dev.shadows\": 18,\n"
            "    \"dev.vibrancy\": 15,\n"
            "    \"dev.tempK\": 6100,\n"
            "    \"an.enabled\": true,\n"
            "    \"an.filmStock\": 1,\n"
            "    \"malicious.unknownKey\": 999\n"
            "  }\n"
            "}\n"
            "```\n");
        QString explanation;
        auto patch = AiController::parseAiSliderJson(raw, &explanation);
        AI_CHECK(explanation.contains("Warm golden portrait"), "Extracts AI reasoning explanation");
        AI_CHECK(patch.size() == 6, "Parses valid KuvaHaus keys and strips unknown/unsafe keys");
        AI_CHECK(std::fabs(patch["dev.exposure"].toDouble() - 0.25) < 1e-4 &&
                 patch["dev.tempK"].toInt() == 6100 &&
                 patch["an.enabled"].toBool() &&
                 !patch.contains("malicious.unknownKey"),
                 "Typed values extracted cleanly for non-destructive slider application");
    }

    std::cout << "\nSummary: " << gPassed << " passed, " << gFailed << " failed.\n";
    return (gFailed == 0) ? 0 : 1;
}
