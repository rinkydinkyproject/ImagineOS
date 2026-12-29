cmake_minimum_required(VERSION 3.24)
string(TIMESTAMP KUVAHAUS_BUILD_STAMP "%Y%m%d.%H%M")
set(KUVAHAUS_VERSION_BASE "0.4")
if(DEFINED KUVAHAUS_VERSION_OVERRIDE AND NOT "${KUVAHAUS_VERSION_OVERRIDE}" STREQUAL "")
    set(KUVAHAUS_VERSION_FULL "${KUVAHAUS_VERSION_OVERRIDE}")
else()
    set(KUVAHAUS_VERSION_FULL "${KUVAHAUS_VERSION_BASE}.${KUVAHAUS_BUILD_STAMP}")
endif()

project(KuvaHaus
    VERSION 0.4.0
    DESCRIPTION "KuvaHaus — Clean-Room Unified RAW, Film, Geometry & Creative Photography Suite"
    LANGUAGES CXX C
)
message(STATUS "KuvaHaus: Version ${KUVAHAUS_VERSION_FULL}")

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

include(GNUInstallDirs)
include(CTest)

option(PH_BUILD_GUI "Build Qt6 Quick adaptive GUI application" ON)
option(PH_BUILD_CLI "Build headless batch CLI tool" ON)
option(PH_BUILD_TESTS "Build unit and integration test suite" ON)
option(PH_ENABLE_OPENMP "Enable OpenMP multi-threading" ON)
option(PH_ENABLE_ONNX "Enable optional ONNX Runtime neural denoiser plugin loader" ON)
option(PH_ENABLE_WEBENGINE "Enable embedded Chromium WebView for ArtsyIntel Web Drop-In" ON)

find_package(PkgConfig QUIET)
find_package(Threads REQUIRED)

if(PH_ENABLE_OPENMP)
    find_package(OpenMP QUIET)
endif()

# Optional native imaging libraries (auto-detected via PkgConfig; graceful fallbacks for mobile/minimal builds)
set(PH_CORE_LIBS Threads::Threads)
set(PH_CORE_INCLUDE_DIRS)
set(PH_CORE_COMPILE_DEFS)

if(OpenMP_CXX_FOUND)
    list(APPEND PH_CORE_LIBS OpenMP::OpenMP_CXX)
    list(APPEND PH_CORE_COMPILE_DEFS PH_HAVE_OPENMP=1)
endif()

macro(ph_find_pkg VAR PKG DEFINE)
    if(PkgConfig_FOUND)
        pkg_check_modules(${VAR} QUIET IMPORTED_TARGET ${PKG})
        if(${VAR}_FOUND)
            list(APPEND PH_CORE_LIBS PkgConfig::${VAR})
            list(APPEND PH_CORE_COMPILE_DEFS ${DEFINE}=1)
            message(STATUS "KuvaHaus: Found ${PKG} (${${VAR}_VERSION})")
        else()
            message(STATUS "KuvaHaus: ${PKG} not found — using built-in clean-room fallback")
        endif()
    endif()
endmacro()

ph_find_pkg(LIBRAW    libraw_r   PH_HAVE_LIBRAW)
ph_find_pkg(LENSFUN   lensfun    PH_HAVE_LENSFUN)
ph_find_pkg(EXIV2     exiv2      PH_HAVE_EXIV2)
ph_find_pkg(LCMS2     lcms2      PH_HAVE_LCMS2)
ph_find_pkg(FFTW3F    fftw3f     PH_HAVE_FFTW3F)
ph_find_pkg(LIBTIFF   libtiff-4  PH_HAVE_LIBTIFF)
ph_find_pkg(LIBPNG    libpng     PH_HAVE_LIBPNG)
ph_find_pkg(LIBJPEG   libjpeg    PH_HAVE_LIBJPEG)
ph_find_pkg(LIBWEBP   libwebp    PH_HAVE_LIBWEBP)
ph_find_pkg(LIBJXL    libjxl     PH_HAVE_LIBJXL)
ph_find_pkg(LIBHEIF   libheif    PH_HAVE_LIBHEIF)
ph_find_pkg(LIBAVIF   libavif    PH_HAVE_LIBAVIF)
ph_find_pkg(SQLITE3   sqlite3    PH_HAVE_SQLITE3)

if(PH_ENABLE_ONNX)
    find_path(ONNXRUNTIME_INCLUDE_DIR onnxruntime_cxx_api.h PATH_SUFFIXES onnxruntime)
    find_library(ONNXRUNTIME_LIBRARY onnxruntime)
    if(ONNXRUNTIME_INCLUDE_DIR AND ONNXRUNTIME_LIBRARY)
        list(APPEND PH_CORE_INCLUDE_DIRS ${ONNXRUNTIME_INCLUDE_DIR})
        list(APPEND PH_CORE_LIBS ${ONNXRUNTIME_LIBRARY})
        list(APPEND PH_CORE_COMPILE_DEFS PH_HAVE_ONNXRUNTIME=1)
        message(STATUS "KuvaHaus: Found ONNX Runtime (${ONNXRUNTIME_LIBRARY})")
    endif()
endif()

# ==============================================================================
# Core C++20 Imaging & DAM Engine (libkuvahaus_core)
# ==============================================================================
add_library(kuvahaus_core STATIC
    core/src/image_buffer.cpp
    core/src/color_science.cpp
    core/src/image_io.cpp
    core/src/lens_optics.cpp
    core/src/rawlab_engine.cpp
    core/src/develop_engine.cpp
    core/src/local_adjustments.cpp
    core/src/analog_engine.cpp
    core/src/geometry_engine.cpp
    core/src/fx_studio_engine.cpp
    core/src/pipeline.cpp
    core/src/serialization.cpp
    core/src/catalog.cpp
)

target_include_directories(kuvahaus_core
    PUBLIC
        $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/core/include>
        $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
        ${PH_CORE_INCLUDE_DIRS}
)

target_link_libraries(kuvahaus_core PUBLIC ${PH_CORE_LIBS})
target_compile_definitions(kuvahaus_core PUBLIC ${PH_CORE_COMPILE_DEFS} KUVAHAUS_VERSION_STRING="${KUVAHAUS_VERSION_FULL}")

if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(kuvahaus_core PRIVATE -Wall -Wextra -Wno-unused-parameter)
endif()

# ==============================================================================
# Headless Batch CLI (kuvahaus-cli)
# ==============================================================================
if(PH_BUILD_CLI AND NOT ANDROID AND NOT IOS)
    add_executable(kuvahaus-cli cli/src/main.cpp)
    target_link_libraries(kuvahaus-cli PRIVATE kuvahaus_core)
    install(TARGETS kuvahaus-cli RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
endif()

# ==============================================================================
# Unified Adaptive Qt 6 Quick Application (kuvahaus)
# ==============================================================================
if(PH_BUILD_GUI)
    find_package(Qt6 6.5 REQUIRED COMPONENTS Core Gui Network Qml Quick QuickControls2 Concurrent Svg)
    set(PH_HAVE_WEBENGINE_VAL 0)
    if(PH_ENABLE_WEBENGINE AND NOT ANDROID AND NOT IOS)
        find_package(Qt6 QUIET COMPONENTS WebEngineQuick)
        if(Qt6WebEngineQuick_FOUND)
            set(PH_HAVE_WEBENGINE_VAL 1)
            message(STATUS "KuvaHaus: Found Qt6WebEngineQuick — ArtsyIntel embedded Web Drop-In enabled")
        endif()
    endif()
    qt_standard_project_setup(REQUIRES 6.5)
    if(COMMAND qt_policy)
        qt_policy(SET QTP0004 NEW)
    endif()

    set(PH_APP_SOURCES
        app/src/main.cpp
        app/src/image_provider.hpp
        app/src/image_provider.cpp
        app/src/studio_controller.hpp
        app/src/studio_controller.cpp
        app/src/ai_controller.hpp
        app/src/ai_controller.cpp
        app/src/photo_drag_tile.hpp
        app/src/photo_drag_tile.cpp
        app/src/histogram_item.hpp
        app/src/histogram_item.cpp
        app/src/tone_curve_item.hpp
        app/src/tone_curve_item.cpp
    )

    qt_add_executable(kuvahaus ${PH_APP_SOURCES})

    set(PH_QML_FILES
        app/qml/Main.qml
        app/qml/Theme.qml
        app/qml/components/ProSlider.qml
        app/qml/components/ProComboBox.qml
        app/qml/components/ProCheckBox.qml
        app/qml/components/StudioScrollView.qml
        app/qml/components/SectionCard.qml
        app/qml/components/StudioCanvas.qml
        app/qml/components/PersonaBar.qml
        app/qml/components/FilmstripBar.qml
        app/qml/studios/LibraryStudio.qml
        app/qml/studios/RawLabStudio.qml
        app/qml/studios/DevelopStudio.qml
        app/qml/studios/AnalogStudio.qml
        app/qml/studios/GeometryStudio.qml
        app/qml/studios/FxStudio.qml
        app/qml/studios/ArtsyIntelStudio.qml
        app/qml/studios/ExportStudio.qml
    )
    if(PH_HAVE_WEBENGINE_VAL)
        list(APPEND PH_QML_FILES app/qml/components/ArtsyWebView.qml)
    endif()
    foreach(qml_file ${PH_QML_FILES})
        get_filename_component(qml_name "${qml_file}" NAME)
        set_source_files_properties("${qml_file}" PROPERTIES QT_RESOURCE_ALIAS "${qml_name}")
    endforeach()
    set_source_files_properties(app/qml/Theme.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
    set_source_files_properties(app/resources/icons/kuvahaus.svg PROPERTIES QT_RESOURCE_ALIAS "kuvahaus.svg")

    qt_add_qml_module(kuvahaus
        URI KuvaHaus
        VERSION 1.0
        RESOURCE_PREFIX /qt/qml
        QML_FILES ${PH_QML_FILES}
        RESOURCES app/resources/icons/kuvahaus.svg
    )

    target_link_libraries(kuvahaus PRIVATE
        kuvahaus_core
        Qt6::Core
        Qt6::Gui
        Qt6::Network
        Qt6::Qml
        Qt6::Quick
        Qt6::QuickControls2
        Qt6::Concurrent
        Qt6::Svg
    )
    if(PH_HAVE_WEBENGINE_VAL)
        target_link_libraries(kuvahaus PRIVATE Qt6::WebEngineQuick)
        target_compile_definitions(kuvahaus PRIVATE PH_HAVE_WEBENGINE=1)
    endif()

    if(ANDROID)
        set_target_properties(kuvahaus PROPERTIES
            QT_ANDROID_PACKAGE_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/platforms/android"
            QT_ANDROID_TARGET_SDK_VERSION 35
            QT_ANDROID_MIN_SDK_VERSION 26
        )
    elseif(IOS)
        set_target_properties(kuvahaus PROPERTIES
            MACOSX_BUNDLE TRUE
            MACOSX_BUNDLE_INFO_PLIST "${CMAKE_CURRENT_SOURCE_DIR}/platforms/ios/Info.plist"
            XCODE_ATTRIBUTE_TARGETED_DEVICE_FAMILY "1,2"
        )
    endif()

    install(TARGETS kuvahaus
        BUNDLE DESTINATION .
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
        LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
    )

    if(UNIX AND NOT APPLE AND NOT ANDROID)
        install(FILES packaging/linux/org.kuvahaus.KuvaHaus.desktop
            DESTINATION ${CMAKE_INSTALL_DATADIR}/applications)
        install(FILES packaging/linux/org.kuvahaus.KuvaHaus.metainfo.xml
            DESTINATION ${CMAKE_INSTALL_DATADIR}/metainfo)
        install(FILES app/resources/icons/kuvahaus.svg
            DESTINATION ${CMAKE_INSTALL_DATADIR}/icons/hicolor/scalable/apps
            RENAME org.kuvahaus.KuvaHaus.svg)
    endif()
endif()

# ==============================================================================
# Unit & Integration Tests
# ==============================================================================
if(PH_BUILD_TESTS AND BUILD_TESTING AND NOT ANDROID AND NOT IOS)
    add_executable(kuvahaus_tests tests/test_suite.cpp)
    target_link_libraries(kuvahaus_tests PRIVATE kuvahaus_core)
    add_test(NAME kuvahaus_core_tests COMMAND kuvahaus_tests)

    if(PH_BUILD_GUI)
        add_executable(kuvahaus_ai_tests
            tests/test_ai.cpp
            app/src/ai_controller.hpp
            app/src/ai_controller.cpp
            app/src/studio_controller.hpp
            app/src/studio_controller.cpp
            app/src/image_provider.hpp
            app/src/image_provider.cpp
        )
        target_include_directories(kuvahaus_ai_tests PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/app/src)
        target_link_libraries(kuvahaus_ai_tests PRIVATE kuvahaus_core Qt6::Core Qt6::Gui Qt6::Network Qt6::Quick Qt6::Concurrent)
        add_test(NAME kuvahaus_artsyintel_tests COMMAND kuvahaus_ai_tests)
    endif()
endif()

# ==============================================================================
# CPack Multi-Distro Packaging (DEB, RPM, TGZ)
# ==============================================================================
set(CPACK_PACKAGE_NAME "kuvahaus")
set(CPACK_PACKAGE_VENDOR "KuvaHaus Project")
set(CPACK_PACKAGE_CONTACT "KuvaHaus Maintainers <maintainers@kuvahaus.org>")
set(CPACK_PACKAGE_DESCRIPTION_SUMMARY "Unified clean-room RAW, film, geometry, and creative photography suite")
set(CPACK_PACKAGE_VERSION "${KUVAHAUS_VERSION_FULL}")
set(CPACK_RESOURCE_FILE_LICENSE "${CMAKE_CURRENT_SOURCE_DIR}/LICENSE")

set(CPACK_DEBIAN_PACKAGE_MAINTAINER "KuvaHaus Maintainers <maintainers@kuvahaus.org>")
set(CPACK_DEBIAN_PACKAGE_SECTION "graphics")
set(CPACK_DEBIAN_PACKAGE_PRIORITY "optional")
if(CMAKE_SYSTEM_PROCESSOR MATCHES "x86_64|AMD64")
    set(CPACK_DEBIAN_PACKAGE_ARCHITECTURE "amd64")
elseif(CMAKE_SYSTEM_PROCESSOR MATCHES "aarch64|arm64")
    set(CPACK_DEBIAN_PACKAGE_ARCHITECTURE "arm64")
endif()
set(CPACK_DEBIAN_PACKAGE_DEPENDS "libqt6quick6, libqt6quickcontrols2-6, libqt6svg6, libraw23 | libraw20, liblensfun1, libexiv2-28 | libexiv2-27, liblcms2-2, libfftw3-single3, libtiff6 | libtiff5, libpng16-16, libjpeg62-turbo | libjpeg-turbo8, libwebp7, libsqlite3-0")
set(CPACK_DEBIAN_FILE_NAME DEB-DEFAULT)

set(CPACK_RPM_PACKAGE_LICENSE "GPL-3.0-or-later")
set(CPACK_RPM_PACKAGE_GROUP "Applications/Multimedia")
set(CPACK_RPM_PACKAGE_REQUIRES "qt6-qtdeclarative, qt6-qtsvg, LibRaw, lensfun, exiv2-libs, lcms2, fftw-libs-single, libtiff, libpng, libjpeg-turbo, libwebp, sqlite-libs")
set(CPACK_RPM_FILE_NAME RPM-DEFAULT)

include(CPack)
