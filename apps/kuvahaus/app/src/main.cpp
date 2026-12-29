#include <QCommandLineParser>
#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickStyle>
#include <QQuickWindow>
#include <QTimer>

#ifdef PH_HAVE_WEBENGINE
#include <QtWebEngineQuick/QtWebEngineQuick>
#endif

#include "ai_controller.hpp"
#include "histogram_item.hpp"
#include "image_provider.hpp"
#include "photo_drag_tile.hpp"
#include "studio_controller.hpp"
#include "tone_curve_item.hpp"

int main(int argc, char* argv[]) {
    bool headlessMode = (qgetenv("QT_QPA_PLATFORM") == "offscreen");
    for (int i = 1; i < argc; ++i) {
        if (QByteArray(argv[i]) == "--screenshot") headlessMode = true;
    }

    bool webEngineActive = false;
#ifdef PH_HAVE_WEBENGINE
    if (!headlessMode) {
        QtWebEngineQuick::initialize();
        webEngineActive = true;
    }
#endif

    QGuiApplication app(argc, argv);
    app.setOrganizationName(QStringLiteral("KuvaHaus"));
    app.setOrganizationDomain(QStringLiteral("kuvahaus.org"));
    app.setApplicationName(QStringLiteral("KuvaHaus"));
    app.setApplicationVersion(QStringLiteral(KUVAHAUS_VERSION_STRING));

    qputenv("QT_QUICK_CONTROLS_MATERIAL_THEME", "Dark");
    qputenv("QT_QUICK_CONTROLS_MATERIAL_ACCENT", "#F59E0B");
    qputenv("QT_QUICK_CONTROLS_MATERIAL_BACKGROUND", "#161922");
    QQuickStyle::setStyle(QStringLiteral("Material"));

    QCommandLineParser parser;
    parser.setApplicationDescription(QStringLiteral("KuvaHaus Unified Clean-Room Photography Suite"));
    parser.addHelpOption();
    parser.addVersionOption();
    QCommandLineOption studioOpt(QStringLiteral("studio"), QStringLiteral("Initial studio persona index (0..7)"), QStringLiteral("index"), QStringLiteral("2"));
    QCommandLineOption layoutOpt(QStringLiteral("layout"), QStringLiteral("Layout override (auto|desktop|tablet|mobile)"), QStringLiteral("mode"), QStringLiteral("auto"));
    QCommandLineOption presetOpt(QStringLiteral("preset"), QStringLiteral("Apply startup preset"), QStringLiteral("name"), QString());
    QCommandLineOption screenshotOpt(QStringLiteral("screenshot"), QStringLiteral("Render window to PNG and exit"), QStringLiteral("path"), QString());
    parser.addOption(studioOpt);
    parser.addOption(layoutOpt);
    parser.addOption(presetOpt);
    parser.addOption(screenshotOpt);
    parser.addPositionalArgument(QStringLiteral("image"), QStringLiteral("Optional image file to open"));
    parser.process(app);

    qmlRegisterType<HistogramItem>("KuvaHaus.Native", 1, 0, "HistogramItem");
    qmlRegisterType<ToneCurveItem>("KuvaHaus.Native", 1, 0, "ToneCurveItem");
    qmlRegisterType<PhotoDragTile>("KuvaHaus.Native", 1, 0, "PhotoDragTile");

    auto* provider = new LiveImageProvider();
    StudioController controller(provider);
    AiController aiController(&controller);
    controller.setActivePersona(parser.value(studioOpt).toInt());
    controller.setLayoutOverride(parser.value(layoutOpt));

    if (!parser.positionalArguments().isEmpty()) {
        controller.openImageFileSync(parser.positionalArguments().first());
        controller.renderSynchronously();
    }
    if (!parser.value(presetOpt).isEmpty()) {
        controller.applyPreset(parser.value(presetOpt));
        controller.renderSynchronously();
    }

    QQmlApplicationEngine engine;
    engine.addImageProvider(QStringLiteral("kuvahaus"), provider);
    engine.rootContext()->setContextProperty(QStringLiteral("studio"), &controller);
    engine.rootContext()->setContextProperty(QStringLiteral("ai"), &aiController);
    engine.rootContext()->setContextProperty(QStringLiteral("hasWebEngine"), webEngineActive);
    engine.rootContext()->setContextProperty(QStringLiteral("appVersion"), QStringLiteral(KUVAHAUS_VERSION_STRING));

    QObject::connect(
        &engine,
        &QQmlApplicationEngine::objectCreationFailed,
        &app,
        []() { QCoreApplication::exit(-1); },
        Qt::QueuedConnection);

    engine.loadFromModule(QStringLiteral("KuvaHaus"), QStringLiteral("Main"));

    // Optional automated screenshot verification mode (works on desktop & offscreen CI!)
    const QString shotPath = parser.value(screenshotOpt);
    if (!shotPath.isEmpty() && !engine.rootObjects().isEmpty()) {
        if (qgetenv("KUVAHAUS_DEMO_CHROMAPOINT") == "1") {
            controller.addLocalLayer(0, 0.50f, 0.38f);
            controller.addLocalLayer(1, 0.50f, 0.20f);
            controller.renderSynchronously();
        }
        auto* win = qobject_cast<QQuickWindow*>(engine.rootObjects().first());
        if (win) {
            QTimer::singleShot(350, &app, [win, shotPath, &app]() {
                if (qgetenv("KUVAHAUS_DEMO_CHROMAPOINT") == "1") {
                    const auto items = win->findChildren<QObject*>();
                    for (QObject* obj : items) {
                        if (obj->inherits("QQuickFlickable") && obj->property("contentHeight").toDouble() > 900.0) {
                            const double maxY = qMax(0.0, obj->property("contentHeight").toDouble() - obj->property("height").toDouble());
                            obj->setProperty("contentY", maxY * 0.68);
                        }
                    }
                    QTimer::singleShot(120, &app, [win, shotPath, &app]() {
                        QImage img = win->grabWindow();
                        img.save(shotPath);
                        app.quit();
                    });
                    return;
                }
                QImage img = win->grabWindow();
                img.save(shotPath);
                app.quit();
            });
        }
    }

    return app.exec();
}
