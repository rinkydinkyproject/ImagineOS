#include "kuvahaus/image_io.hpp"
#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <set>

#ifdef PH_HAVE_LIBRAW
#include <libraw/libraw.h>
#endif

#ifdef PH_HAVE_EXIV2
#include <exiv2/exiv2.hpp>
#endif

#ifdef PH_HAVE_LIBTIFF
#include <tiffio.h>
#endif

#ifdef PH_HAVE_LIBPNG
#include <png.h>
#endif

#ifdef PH_HAVE_LIBJPEG
#include <jpeglib.h>
#endif

#ifdef PH_HAVE_LIBWEBP
#include <webp/decode.h>
#include <webp/encode.h>
#endif

#ifdef PH_HAVE_LIBJXL
#include <jxl/decode.h>
#include <jxl/decode_cxx.h>
#include <jxl/encode.h>
#include <jxl/encode_cxx.h>
#endif

#ifdef PH_HAVE_LIBHEIF
#include <libheif/heif.h>
#endif

#ifdef PH_HAVE_LIBAVIF
#include <avif/avif.h>
#endif

namespace fs = std::filesystem;

namespace ph {

static std::string toLowerExt(const std::string& path) {
    std::string ext = fs::path(path).extension().string();
    std::transform(ext.begin(), ext.end(), ext.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return ext;
}

bool isRawFilePath(const std::string& path) {
    static const std::set<std::string> rawExts = {
        ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2",
        ".raf", ".orf", ".rw2", ".rwl", ".dng", ".pef", ".srw", ".x3f",
        ".3fr", ".fff", ".iiq", ".mef", ".mos", ".mrw", ".erf", ".kdc", ".dcr"
    };
    return rawExts.count(toLowerExt(path)) > 0;
}

bool isSupportedImagePath(const std::string& path) {
    if (isRawFilePath(path)) return true;
    static const std::set<std::string> stdExts = {
        ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".jxl", ".heic", ".heif", ".avif", ".ppm"
    };
    return stdExts.count(toLowerExt(path)) > 0;
}

std::vector<std::string> listSupportedImagesInFolder(const std::string& folderPath, bool recursive) {
    std::vector<std::string> files;
    if (!fs::exists(folderPath) || !fs::is_directory(folderPath)) return files;
    std::error_code ec;
    if (recursive) {
        for (const auto& entry : fs::recursive_directory_iterator(folderPath, fs::directory_options::skip_permission_denied, ec)) {
            if (entry.is_regular_file(ec) && isSupportedImagePath(entry.path().string())) {
                files.push_back(entry.path().string());
            }
        }
    } else {
        for (const auto& entry : fs::directory_iterator(folderPath, ec)) {
            if (entry.is_regular_file(ec) && isSupportedImagePath(entry.path().string())) {
                files.push_back(entry.path().string());
            }
        }
    }
    std::sort(files.begin(), files.end());
    return files;
}

bool readMetadata(const std::string& path, ImageMetadata& outMeta) {
    outMeta.filePath = path;
    outMeta.fileName = fs::path(path).filename().string();
    outMeta.isRaw = isRawFilePath(path);

#ifdef PH_HAVE_EXIV2
    try {
        auto image = Exiv2::ImageFactory::open(path);
        if (image.get()) {
            image->readMetadata();
            auto& exif = image->exifData();
            auto getStr = [&](const char* key) -> std::string {
                auto it = exif.findKey(Exiv2::ExifKey(key));
                return (it != exif.end()) ? it->toString() : "";
            };
            auto getFloat = [&](const char* key) -> float {
                auto it = exif.findKey(Exiv2::ExifKey(key));
                return (it != exif.end()) ? it->toFloat() : 0.0f;
            };
            outMeta.cameraMake = getStr("Exif.Image.Make");
            outMeta.cameraModel = getStr("Exif.Image.Model");
            outMeta.lensModel = getStr("Exif.Photo.LensModel");
            if (outMeta.lensModel.empty()) outMeta.lensModel = getStr("Exif.Photo.LensSpecification");
            outMeta.dateTime = getStr("Exif.Photo.DateTimeOriginal");
            if (outMeta.dateTime.empty()) outMeta.dateTime = getStr("Exif.Image.DateTime");
            outMeta.focalLengthMm = getFloat("Exif.Photo.FocalLength");
            outMeta.apertureF = getFloat("Exif.Photo.FNumber");
            outMeta.shutterSpeedSec = getFloat("Exif.Photo.ExposureTime");
            outMeta.iso = static_cast<int>(getFloat("Exif.Photo.ISOSpeedRatings"));
            outMeta.artist = getStr("Exif.Image.Artist");
            outMeta.copyright = getStr("Exif.Image.Copyright");
            outMeta.description = getStr("Exif.Image.ImageDescription");
            return true;
        }
    } catch (...) {
    }
#endif
    return false;
}

#ifdef PH_HAVE_LIBPNG
static bool loadPNG(const std::string& path, ImageBuffer& out) {
    FILE* fp = std::fopen(path.c_str(), "rb");
    if (!fp) return false;
    png_structp png = png_create_read_struct(PNG_LIBPNG_VER_STRING, nullptr, nullptr, nullptr);
    if (!png) { std::fclose(fp); return false; }
    png_infop info = png_create_info_struct(png);
    if (!info || setjmp(png_jmpbuf(png))) {
        png_destroy_read_struct(&png, &info, nullptr);
        std::fclose(fp);
        return false;
    }
    png_init_io(png, fp);
    png_read_info(png, info);

    int w = static_cast<int>(png_get_image_width(png, info));
    int h = static_cast<int>(png_get_image_height(png, info));
    png_byte colorType = png_get_color_type(png, info);
    png_byte bitDepth = png_get_bit_depth(png, info);

    if (colorType == PNG_COLOR_TYPE_PALETTE) png_set_palette_to_rgb(png);
    if (colorType == PNG_COLOR_TYPE_GRAY && bitDepth < 8) png_set_expand_gray_1_2_4_to_8(png);
    if (png_get_valid(png, info, PNG_INFO_tRNS)) png_set_tRNS_to_alpha(png);
    if (colorType == PNG_COLOR_TYPE_GRAY || colorType == PNG_COLOR_TYPE_GRAY_ALPHA) png_set_gray_to_rgb(png);
    if (!(colorType & PNG_COLOR_MASK_ALPHA)) png_set_filler(png, 0xFFFF, PNG_FILLER_AFTER);
    if (bitDepth == 16) png_set_swap(png); // little-endian host
    png_read_update_info(png, info);

    size_t rowBytes = png_get_rowbytes(png, info);
    std::vector<uint8_t> raw(rowBytes * h);
    std::vector<png_bytep> rows(h);
    for (int y = 0; y < h; ++y) rows[y] = raw.data() + y * rowBytes;
    png_read_image(png, rows.data());
    png_destroy_read_struct(&png, &info, nullptr);
    std::fclose(fp);

    out = ImageBuffer(w, h);
    out.colorSpace = ColorSpace::LinearRec2020;
    bool is16 = (bitDepth == 16);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float r, g, b;
            if (is16) {
                const uint16_t* p = reinterpret_cast<const uint16_t*>(rows[y]) + x * 4;
                r = srgbToLinear(p[0] / 65535.0f);
                g = srgbToLinear(p[1] / 65535.0f);
                b = srgbToLinear(p[2] / 65535.0f);
            } else {
                const uint8_t* p = rows[y] + x * 4;
                r = srgbToLinear(p[0] / 255.0f);
                g = srgbToLinear(p[1] / 255.0f);
                b = srgbToLinear(p[2] / 255.0f);
            }
            out.setRGB(x, y, linearSRGBToRec2020({r, g, b}));
        }
    }
    return true;
}
#endif

#ifdef PH_HAVE_LIBJPEG
static bool loadJPEG(const std::string& path, ImageBuffer& out) {
    FILE* fp = std::fopen(path.c_str(), "rb");
    if (!fp) return false;
    jpeg_decompress_struct cinfo{};
    jpeg_error_mgr jerr{};
    cinfo.err = jpeg_std_error(&jerr);
    jpeg_create_decompress(&cinfo);
    jpeg_stdio_src(&cinfo, fp);
    if (jpeg_read_header(&cinfo, TRUE) != JPEG_HEADER_OK) {
        jpeg_destroy_decompress(&cinfo);
        std::fclose(fp);
        return false;
    }
    cinfo.out_color_space = JCS_RGB;
    jpeg_start_decompress(&cinfo);

    int w = static_cast<int>(cinfo.output_width);
    int h = static_cast<int>(cinfo.output_height);
    out = ImageBuffer(w, h);
    out.colorSpace = ColorSpace::LinearRec2020;

    std::vector<uint8_t> row(w * 3);
    JSAMPROW rowPtr = row.data();
    for (int y = 0; y < h; ++y) {
        jpeg_read_scanlines(&cinfo, &rowPtr, 1);
        for (int x = 0; x < w; ++x) {
            RGBf lin{
                srgbToLinear(row[x * 3 + 0] / 255.0f),
                srgbToLinear(row[x * 3 + 1] / 255.0f),
                srgbToLinear(row[x * 3 + 2] / 255.0f)
            };
            out.setRGB(x, y, linearSRGBToRec2020(lin));
        }
    }
    jpeg_finish_decompress(&cinfo);
    jpeg_destroy_decompress(&cinfo);
    std::fclose(fp);
    return true;
}
#endif

#ifdef PH_HAVE_LIBTIFF
static bool loadTIFF(const std::string& path, ImageBuffer& out) {
    TIFF* tif = TIFFOpen(path.c_str(), "r");
    if (!tif) return false;
    uint32_t w = 0, h = 0;
    uint16_t bps = 8, spp = 3, sampleFmt = SAMPLEFORMAT_UINT;
    TIFFGetField(tif, TIFFTAG_IMAGEWIDTH, &w);
    TIFFGetField(tif, TIFFTAG_IMAGELENGTH, &h);
    TIFFGetFieldDefaulted(tif, TIFFTAG_BITSPERSAMPLE, &bps);
    TIFFGetFieldDefaulted(tif, TIFFTAG_SAMPLESPERPIXEL, &spp);
    TIFFGetFieldDefaulted(tif, TIFFTAG_SAMPLEFORMAT, &sampleFmt);

    out = ImageBuffer(static_cast<int>(w), static_cast<int>(h));
    out.colorSpace = ColorSpace::LinearRec2020;

    if (bps == 16 && spp >= 3 && !TIFFIsTiled(tif)) {
        std::vector<uint16_t> buf(TIFFScanlineSize(tif) / 2 + 4);
        for (uint32_t y = 0; y < h; ++y) {
            if (TIFFReadScanline(tif, buf.data(), y) < 0) break;
            for (uint32_t x = 0; x < w; ++x) {
                float r = buf[x * spp + 0] / 65535.0f;
                float g = buf[x * spp + 1] / 65535.0f;
                float b = buf[x * spp + 2] / 65535.0f;
                out.setRGB(static_cast<int>(x), static_cast<int>(y),
                           linearSRGBToRec2020({srgbToLinear(r), srgbToLinear(g), srgbToLinear(b)}));
            }
        }
    } else if (bps == 32 && sampleFmt == SAMPLEFORMAT_IEEEFP && spp >= 3 && !TIFFIsTiled(tif)) {
        std::vector<float> buf(TIFFScanlineSize(tif) / 4 + 4);
        for (uint32_t y = 0; y < h; ++y) {
            if (TIFFReadScanline(tif, buf.data(), y) < 0) break;
            for (uint32_t x = 0; x < w; ++x) {
                out.setRGB(static_cast<int>(x), static_cast<int>(y),
                           linearSRGBToRec2020({buf[x * spp + 0], buf[x * spp + 1], buf[x * spp + 2]}));
            }
        }
    } else {
        std::vector<uint32_t> raster(static_cast<size_t>(w) * h);
        if (TIFFReadRGBAImageOriented(tif, w, h, raster.data(), ORIENTATION_TOPLEFT, 0)) {
            for (uint32_t y = 0; y < h; ++y) {
                for (uint32_t x = 0; x < w; ++x) {
                    uint32_t px = raster[y * w + x];
                    RGBf lin{
                        srgbToLinear(TIFFGetR(px) / 255.0f),
                        srgbToLinear(TIFFGetG(px) / 255.0f),
                        srgbToLinear(TIFFGetB(px) / 255.0f)
                    };
                    out.setRGB(static_cast<int>(x), static_cast<int>(y), linearSRGBToRec2020(lin));
                }
            }
        }
    }
    TIFFClose(tif);
    return !out.empty();
}
#endif

static bool loadPPM(const std::string& path, ImageBuffer& out) {
    std::ifstream in(path, std::ios::binary);
    if (!in.is_open()) return false;
    std::string magic;
    int w = 0, h = 0, maxVal = 255;
    in >> magic >> w >> h >> maxVal;
    if (magic != "P6" || w <= 0 || h <= 0) return false;
    in.get();
    std::vector<uint8_t> raw(static_cast<size_t>(w) * h * 3);
    in.read(reinterpret_cast<char*>(raw.data()), static_cast<std::streamsize>(raw.size()));
    out = ImageBuffer(w, h);
    out.colorSpace = ColorSpace::LinearRec2020;
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            size_t i = (static_cast<size_t>(y) * w + x) * 3;
            RGBf lin{
                srgbToLinear(raw[i] / static_cast<float>(maxVal)),
                srgbToLinear(raw[i + 1] / static_cast<float>(maxVal)),
                srgbToLinear(raw[i + 2] / static_cast<float>(maxVal))
            };
            out.setRGB(x, y, linearSRGBToRec2020(lin));
        }
    }
    return true;
}

bool loadImage(const std::string& path, ImageBuffer& outImage,
               const LoadOptions& options, std::string* errorOut) {
    if (!fs::exists(path)) {
        if (errorOut) *errorOut = "File does not exist: " + path;
        return false;
    }

    std::string ext = toLowerExt(path);
    bool loaded = false;

    if (isRawFilePath(path)) {
#ifdef PH_HAVE_LIBRAW
        LibRaw raw;
        int ret = raw.open_file(path.c_str());
        if (ret != LIBRAW_SUCCESS) {
            if (errorOut) *errorOut = std::string("LibRaw open failed: ") + libraw_strerror(ret);
            return false;
        }
        ret = raw.unpack();
        if (ret != LIBRAW_SUCCESS) {
            if (errorOut) *errorOut = std::string("LibRaw unpack failed: ") + libraw_strerror(ret);
            return false;
        }
        raw.imgdata.params.output_bps = 16;
        raw.imgdata.params.gamm[0] = 1.0; // Strictly linear sensor output!
        raw.imgdata.params.gamm[1] = 1.0;
        raw.imgdata.params.no_auto_bright = 0; // Gentle highlight-safe auto exposure normalization
        raw.imgdata.params.auto_bright_thr = 0.002f;
        raw.imgdata.params.use_camera_wb = options.useCameraWB ? 1 : 0;
        raw.imgdata.params.use_auto_wb = options.autoWhiteBalance ? 1 : 0;
        raw.imgdata.params.half_size = options.halfSizePreview ? 1 : 0;
        raw.imgdata.params.highlight = options.highlightMode;
        raw.imgdata.params.output_color = 1; // Linear sRGB -> converted cleanly to Rec.2020 working space
        switch (options.demosaic) {
            case DemosaicAlgorithm::FastBilinear: raw.imgdata.params.user_qual = 0; break;
            case DemosaicAlgorithm::AHD:          raw.imgdata.params.user_qual = 3; break;
            case DemosaicAlgorithm::DCB:          raw.imgdata.params.user_qual = 4; break;
            case DemosaicAlgorithm::DHT:          raw.imgdata.params.user_qual = 11; break;
            case DemosaicAlgorithm::AAHD:         raw.imgdata.params.user_qual = 12; break;
        }
        ret = raw.dcraw_process();
        if (ret != LIBRAW_SUCCESS) {
            if (errorOut) *errorOut = std::string("LibRaw process failed: ") + libraw_strerror(ret);
            return false;
        }
        libraw_processed_image_t* mem = raw.dcraw_make_mem_image(&ret);
        if (!mem) {
            if (errorOut) *errorOut = "LibRaw failed to create memory image";
            return false;
        }
        outImage = ImageBuffer(mem->width, mem->height);
        outImage.colorSpace = ColorSpace::LinearRec2020;
        const uint16_t* src16 = reinterpret_cast<const uint16_t*>(mem->data);
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < mem->height; ++y) {
            for (int x = 0; x < mem->width; ++x) {
                size_t idx = (static_cast<size_t>(y) * mem->width + x) * mem->colors;
                float r = src16[idx + 0] / 65535.0f;
                float g = (mem->colors > 1) ? src16[idx + 1] / 65535.0f : r;
                float b = (mem->colors > 2) ? src16[idx + 2] / 65535.0f : r;
                outImage.setRGB(x, y, linearSRGBToRec2020({r, g, b}));
            }
        }
        outImage.metadata.cameraMake = raw.imgdata.idata.make;
        outImage.metadata.cameraModel = raw.imgdata.idata.model;
        outImage.metadata.lensModel = raw.imgdata.lens.Lens;
        outImage.metadata.focalLengthMm = raw.imgdata.other.focal_len;
        outImage.metadata.apertureF = raw.imgdata.other.aperture;
        outImage.metadata.shutterSpeedSec = raw.imgdata.other.shutter;
        outImage.metadata.iso = static_cast<int>(raw.imgdata.other.iso_speed);
        outImage.metadata.isRaw = true;
        outImage.metadata.rawWidth = mem->width;
        outImage.metadata.rawHeight = mem->height;
        for (int i = 0; i < 4; ++i) {
            outImage.metadata.wbMultipliers[i] = raw.imgdata.color.cam_mul[i];
        }
        LibRaw::dcraw_clear_mem(mem);
        loaded = true;
#else
        if (errorOut) *errorOut = "LibRaw support not enabled in this build";
        return false;
#endif
    } else if (ext == ".png") {
#ifdef PH_HAVE_LIBPNG
        loaded = loadPNG(path, outImage);
#endif
    } else if (ext == ".jpg" || ext == ".jpeg") {
#ifdef PH_HAVE_LIBJPEG
        loaded = loadJPEG(path, outImage);
#endif
    } else if (ext == ".tif" || ext == ".tiff") {
#ifdef PH_HAVE_LIBTIFF
        loaded = loadTIFF(path, outImage);
#endif
    } else if (ext == ".webp") {
#ifdef PH_HAVE_LIBWEBP
        std::ifstream f(path, std::ios::binary | std::ios::ate);
        if (f.is_open()) {
            std::vector<uint8_t> bytes(f.tellg());
            f.seekg(0);
            f.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
            int w = 0, h = 0;
            uint8_t* rgba = WebPDecodeRGBA(bytes.data(), bytes.size(), &w, &h);
            if (rgba) {
                outImage = ImageBuffer(w, h);
                outImage.colorSpace = ColorSpace::LinearRec2020;
                for (int y = 0; y < h; ++y) {
                    for (int x = 0; x < w; ++x) {
                        size_t i = (static_cast<size_t>(y) * w + x) * 4;
                        outImage.setRGB(x, y, linearSRGBToRec2020({
                            srgbToLinear(rgba[i] / 255.0f),
                            srgbToLinear(rgba[i + 1] / 255.0f),
                            srgbToLinear(rgba[i + 2] / 255.0f)
                        }));
                    }
                }
                WebPFree(rgba);
                loaded = true;
            }
        }
#endif
    } else if (ext == ".ppm") {
        loaded = loadPPM(path, outImage);
    }

    if (!loaded) {
        if (errorOut) *errorOut = "Unsupported or unreadable image format: " + path;
        return false;
    }

    ImageMetadata meta;
    if (readMetadata(path, meta)) {
        if (outImage.metadata.cameraMake.empty()) outImage.metadata.cameraMake = meta.cameraMake;
        if (outImage.metadata.cameraModel.empty()) outImage.metadata.cameraModel = meta.cameraModel;
        if (outImage.metadata.lensModel.empty()) outImage.metadata.lensModel = meta.lensModel;
        if (outImage.metadata.focalLengthMm <= 0.0f) outImage.metadata.focalLengthMm = meta.focalLengthMm;
        if (outImage.metadata.apertureF <= 0.0f) outImage.metadata.apertureF = meta.apertureF;
        if (outImage.metadata.iso <= 0) outImage.metadata.iso = meta.iso;
        outImage.metadata.dateTime = meta.dateTime;
        outImage.metadata.artist = meta.artist;
        outImage.metadata.copyright = meta.copyright;
    }
    outImage.metadata.filePath = path;
    outImage.metadata.fileName = fs::path(path).filename().string();
    outImage.metadata.rawWidth = outImage.width();
    outImage.metadata.rawHeight = outImage.height();
    return true;
}

#ifdef PH_HAVE_LIBJPEG
static bool decodeJpegMemScaled(const uint8_t* data, size_t size, int maxDim, ImageBuffer& out) {
    if (!data || size < 16) return false;
    jpeg_decompress_struct cinfo{};
    jpeg_error_mgr jerr{};
    cinfo.err = jpeg_std_error(&jerr);
    jpeg_create_decompress(&cinfo);
    jpeg_mem_src(&cinfo, data, static_cast<unsigned long>(size));
    if (jpeg_read_header(&cinfo, TRUE) != JPEG_HEADER_OK) {
        jpeg_destroy_decompress(&cinfo);
        return false;
    }
    int longest = static_cast<int>(std::max(cinfo.image_width, cinfo.image_height));
    cinfo.scale_num = 1;
    if (longest >= maxDim * 8) cinfo.scale_denom = 8;
    else if (longest >= maxDim * 4) cinfo.scale_denom = 4;
    else if (longest >= maxDim * 2) cinfo.scale_denom = 2;
    else cinfo.scale_denom = 1;
    cinfo.dct_method = JDCT_IFAST;
    cinfo.out_color_space = JCS_RGB;
    jpeg_start_decompress(&cinfo);

    int w = static_cast<int>(cinfo.output_width);
    int h = static_cast<int>(cinfo.output_height);
    out = ImageBuffer(w, h);
    out.colorSpace = ColorSpace::LinearRec2020;
    std::vector<uint8_t> row(static_cast<size_t>(w) * 3);
    JSAMPROW rowPtr = row.data();
    for (int y = 0; y < h; ++y) {
        jpeg_read_scanlines(&cinfo, &rowPtr, 1);
        for (int x = 0; x < w; ++x) {
            out.setRGB(x, y, linearSRGBToRec2020({
                srgbToLinear(row[x * 3 + 0] / 255.0f),
                srgbToLinear(row[x * 3 + 1] / 255.0f),
                srgbToLinear(row[x * 3 + 2] / 255.0f)
            }));
        }
    }
    jpeg_finish_decompress(&cinfo);
    jpeg_destroy_decompress(&cinfo);
    if (std::max(out.width(), out.height()) > maxDim) {
        out = out.makePreview(maxDim);
    }
    return !out.empty();
}

static bool loadJpegThumbnailFast(const std::string& path, int maxDim, ImageBuffer& out) {
    FILE* fp = std::fopen(path.c_str(), "rb");
    if (!fp) return false;
    jpeg_decompress_struct cinfo{};
    jpeg_error_mgr jerr{};
    cinfo.err = jpeg_std_error(&jerr);
    jpeg_create_decompress(&cinfo);
    jpeg_stdio_src(&cinfo, fp);
    if (jpeg_read_header(&cinfo, TRUE) != JPEG_HEADER_OK) {
        jpeg_destroy_decompress(&cinfo);
        std::fclose(fp);
        return false;
    }
    int longest = static_cast<int>(std::max(cinfo.image_width, cinfo.image_height));
    cinfo.scale_num = 1;
    if (longest >= maxDim * 8) cinfo.scale_denom = 8;
    else if (longest >= maxDim * 4) cinfo.scale_denom = 4;
    else if (longest >= maxDim * 2) cinfo.scale_denom = 2;
    else cinfo.scale_denom = 1;
    cinfo.dct_method = JDCT_IFAST;
    cinfo.out_color_space = JCS_RGB;
    jpeg_start_decompress(&cinfo);

    int w = static_cast<int>(cinfo.output_width);
    int h = static_cast<int>(cinfo.output_height);
    out = ImageBuffer(w, h);
    out.colorSpace = ColorSpace::LinearRec2020;
    std::vector<uint8_t> row(static_cast<size_t>(w) * 3);
    JSAMPROW rowPtr = row.data();
    for (int y = 0; y < h; ++y) {
        jpeg_read_scanlines(&cinfo, &rowPtr, 1);
        for (int x = 0; x < w; ++x) {
            out.setRGB(x, y, linearSRGBToRec2020({
                srgbToLinear(row[x * 3 + 0] / 255.0f),
                srgbToLinear(row[x * 3 + 1] / 255.0f),
                srgbToLinear(row[x * 3 + 2] / 255.0f)
            }));
        }
    }
    jpeg_finish_decompress(&cinfo);
    jpeg_destroy_decompress(&cinfo);
    std::fclose(fp);
    if (std::max(out.width(), out.height()) > maxDim) {
        out = out.makePreview(maxDim);
    }
    return !out.empty();
}
#endif

bool loadThumbnail(const std::string& path, int maxDim, ImageBuffer& outThumb) {
    std::string ext = toLowerExt(path);

    // 1. Ultra-fast embedded JPEG thumbnail extraction for RAW camera files (~2ms vs ~400ms!)
    if (isRawFilePath(path)) {
#if defined(PH_HAVE_LIBRAW) && defined(PH_HAVE_LIBJPEG)
        LibRaw raw;
        if (raw.open_file(path.c_str()) == LIBRAW_SUCCESS && raw.unpack_thumb() == LIBRAW_SUCCESS) {
            int err = 0;
            libraw_processed_image_t* thumb = raw.dcraw_make_mem_thumb(&err);
            if (thumb) {
                bool ok = false;
                if (thumb->type == LIBRAW_IMAGE_JPEG) {
                    ok = decodeJpegMemScaled(thumb->data, thumb->data_size, maxDim, outThumb);
                }
                LibRaw::dcraw_clear_mem(thumb);
                if (ok) return true;
            }
        }
#endif
    }

    // 2. Ultra-fast DCT-scaled JPEG thumbnail decode
    if (ext == ".jpg" || ext == ".jpeg") {
#ifdef PH_HAVE_LIBJPEG
        if (loadJpegThumbnailFast(path, maxDim, outThumb)) return true;
#endif
    }

    // 3. Fallback for PNG, TIFF, WebP, or RAW without embedded JPEG
    LoadOptions opts;
    opts.halfSizePreview = true;
    opts.demosaic = DemosaicAlgorithm::FastBilinear;
    ImageBuffer full;
    if (!loadImage(path, full, opts)) return false;
    outThumb = full.makePreview(maxDim);
    return !outThumb.empty();
}

static std::string extensionForFormat(ExportFormat fmt) {
    switch (fmt) {
        case ExportFormat::JPEG: return ".jpg";
        case ExportFormat::PNG8:
        case ExportFormat::PNG16: return ".png";
        case ExportFormat::TIFF8:
        case ExportFormat::TIFF16: return ".tif";
        case ExportFormat::LinearDNG_TIFF16: return ".dng";
        case ExportFormat::WebP: return ".webp";
        case ExportFormat::JPEG_XL: return ".jxl";
        case ExportFormat::AVIF: return ".avif";
        case ExportFormat::HEIF: return ".heic";
    }
    return ".jpg";
}

// Simple crisp 5x7 bitmap font renderer for non-destructive export watermarking
static void drawWatermark(ImageBuffer& img, const std::string& text, float opacity, int position) {
    if (text.empty() || opacity <= 0.01f) return;
    int scale = std::max(2, img.width() / 320);
    int charW = 6 * scale;
    int charH = 8 * scale;
    int totalW = static_cast<int>(text.size()) * charW;
    int pad = std::max(12, img.width() / 40);

    int startX = pad, startY = pad;
    switch (position) {
        case 0: startX = pad; startY = pad; break;
        case 1: startX = img.width() - totalW - pad; startY = pad; break;
        case 2: startX = pad; startY = img.height() - charH - pad; break;
        case 3: startX = img.width() - totalW - pad; startY = img.height() - charH - pad; break;
        default: startX = (img.width() - totalW) / 2; startY = (img.height() - charH) / 2; break;
    }

    // Translucent dark pill behind watermark text for legibility
    int bx0 = std::clamp(startX - pad / 3, 0, img.width() - 1);
    int by0 = std::clamp(startY - pad / 4, 0, img.height() - 1);
    int bx1 = std::clamp(startX + totalW + pad / 3, 0, img.width() - 1);
    int by1 = std::clamp(startY + charH + pad / 4, 0, img.height() - 1);
    for (int y = by0; y <= by1; ++y) {
        for (int x = bx0; x <= bx1; ++x) {
            RGBf c = img.getRGB(x, y);
            float bgMix = opacity * 0.45f;
            img.setRGB(x, y, c * (1.0f - bgMix));
        }
    }

    // Minimal crisp glyph strokes for uppercase/digits/symbols
    for (size_t i = 0; i < text.size(); ++i) {
        char ch = static_cast<char>(std::toupper(static_cast<unsigned char>(text[i])));
        if (ch == ' ') continue;
        int gx = startX + static_cast<int>(i) * charW;
        for (int py = 0; py < 7; ++py) {
            for (int px = 0; px < 5; ++px) {
                bool on = (py == 0 || py == 6 || px == 0 || px == 4);
                if (ch == 'K') on = (px == 0) || (px + py == 4 && py <= 3) || (py - px == 2 && py >= 3);
                else if (ch == 'V') on = ((px == 0 || px == 4) && py < 4) || ((px == 1 || px == 3) && py >= 4 && py < 6) || (px == 2 && py == 6);
                else if (ch == 'A') on = (py == 0 && px > 0 && px < 4) || ((px == 0 || px == 4) && py > 0) || (py == 3);
                else if (ch == 'H') on = (px == 0 || px == 4 || py == 3);
                else if (ch == 'U') on = (px == 0 || px == 4 || py == 6);
                else if (ch == 'S') on = (py == 0 || py == 3 || py == 6 || (px == 0 && py < 3) || (px == 4 && py > 3));
                else if (ch == 'C') on = (px == 0 || py == 0 || py == 6);
                if (!on) continue;
                for (int sy = 0; sy < scale; ++sy) {
                    for (int sx = 0; sx < scale; ++sx) {
                        int x = gx + px * scale + sx;
                        int y = startY + py * scale + sy;
                        if (x >= 0 && x < img.width() && y >= 0 && y < img.height()) {
                            RGBf c = img.getRGB(x, y);
                            RGBf w{0.92f, 0.92f, 0.92f};
                            img.setRGB(x, y, c * (1.0f - opacity) + w * opacity);
                        }
                    }
                }
            }
        }
    }
}

ExportResult exportImage(const ImageBuffer& processedLinear,
                         const ExportParams& params,
                         const std::string& explicitOutputPath) {
    ExportResult res;
    if (processedLinear.empty()) {
        res.error = "Cannot export empty image";
        return res;
    }

    ImageBuffer outImg = processedLinear.clone();
    if (params.resizeEnabled && (params.maxWidth > 0 || params.maxHeight > 0)) {
        float sx = (params.maxWidth > 0) ? static_cast<float>(params.maxWidth) / outImg.width() : 1e9f;
        float sy = (params.maxHeight > 0) ? static_cast<float>(params.maxHeight) / outImg.height() : 1e9f;
        float s = std::min({1.0f, sx, sy});
        if (s < 0.999f) {
            outImg = outImg.resize(std::max(1, static_cast<int>(std::round(outImg.width() * s))),
                                   std::max(1, static_cast<int>(std::round(outImg.height() * s))));
        }
    }

    if (params.watermarkEnabled) {
        drawWatermark(outImg, params.watermarkText, params.watermarkOpacity, params.watermarkPosition);
    }

    std::string outPath = explicitOutputPath;
    if (outPath.empty()) {
        fs::path base = outImg.metadata.fileName.empty() ? fs::path("kuvahaus_export") : fs::path(outImg.metadata.fileName).stem();
        fs::path dir = params.outputDir.empty() ? fs::current_path() : fs::path(params.outputDir);
        fs::create_directories(dir);
        outPath = (dir / (base.string() + params.suffix + extensionForFormat(params.format))).string();
    } else {
        fs::path p(outPath);
        if (p.has_parent_path()) fs::create_directories(p.parent_path());
    }

    int w = outImg.width();
    int h = outImg.height();

    // Convert into target display color space
    auto toEncoded8RGB = [&]() {
        std::vector<uint8_t> rgb(static_cast<size_t>(w) * h * 3);
        for (int y = 0; y < h; ++y) {
            for (int x = 0; x < w; ++x) {
                RGBf e = linearWorkingToColorSpace(outImg.getRGB(x, y), outImg.colorSpace, params.colorSpace);
                size_t i = (static_cast<size_t>(y) * w + x) * 3;
                rgb[i + 0] = static_cast<uint8_t>(std::clamp(e.r * 255.0f + 0.5f, 0.0f, 255.0f));
                rgb[i + 1] = static_cast<uint8_t>(std::clamp(e.g * 255.0f + 0.5f, 0.0f, 255.0f));
                rgb[i + 2] = static_cast<uint8_t>(std::clamp(e.b * 255.0f + 0.5f, 0.0f, 255.0f));
            }
        }
        return rgb;
    };

    auto toEncoded16RGB = [&](bool linearOutput) {
        std::vector<uint16_t> rgb(static_cast<size_t>(w) * h * 3);
        for (int y = 0; y < h; ++y) {
            for (int x = 0; x < w; ++x) {
                RGBf e = linearOutput
                    ? linearRec2020ToSRGB(outImg.getRGB(x, y))
                    : linearWorkingToColorSpace(outImg.getRGB(x, y), outImg.colorSpace, params.colorSpace);
                size_t i = (static_cast<size_t>(y) * w + x) * 3;
                rgb[i + 0] = static_cast<uint16_t>(std::clamp(e.r * 65535.0f + 0.5f, 0.0f, 65535.0f));
                rgb[i + 1] = static_cast<uint16_t>(std::clamp(e.g * 65535.0f + 0.5f, 0.0f, 65535.0f));
                rgb[i + 2] = static_cast<uint16_t>(std::clamp(e.b * 65535.0f + 0.5f, 0.0f, 65535.0f));
            }
        }
        return rgb;
    };

    bool ok = false;
    switch (params.format) {
        case ExportFormat::JPEG: {
#ifdef PH_HAVE_LIBJPEG
            auto rgb = toEncoded8RGB();
            FILE* fp = std::fopen(outPath.c_str(), "wb");
            if (fp) {
                jpeg_compress_struct cinfo{};
                jpeg_error_mgr jerr{};
                cinfo.err = jpeg_std_error(&jerr);
                jpeg_create_compress(&cinfo);
                jpeg_stdio_dest(&cinfo, fp);
                cinfo.image_width = w;
                cinfo.image_height = h;
                cinfo.input_components = 3;
                cinfo.in_color_space = JCS_RGB;
                jpeg_set_defaults(&cinfo);
                jpeg_set_quality(&cinfo, std::clamp(params.quality, 1, 100), TRUE);
                jpeg_start_compress(&cinfo, TRUE);
                for (int y = 0; y < h; ++y) {
                    JSAMPROW row = rgb.data() + static_cast<size_t>(y) * w * 3;
                    jpeg_write_scanlines(&cinfo, &row, 1);
                }
                jpeg_finish_compress(&cinfo);
                jpeg_destroy_compress(&cinfo);
                std::fclose(fp);
                ok = true;
            }
#endif
            break;
        }
        case ExportFormat::PNG8:
        case ExportFormat::PNG16: {
#ifdef PH_HAVE_LIBPNG
            FILE* fp = std::fopen(outPath.c_str(), "wb");
            if (fp) {
                png_structp png = png_create_write_struct(PNG_LIBPNG_VER_STRING, nullptr, nullptr, nullptr);
                png_infop info = png ? png_create_info_struct(png) : nullptr;
                if (png && info && !setjmp(png_jmpbuf(png))) {
                    png_init_io(png, fp);
                    int bits = (params.format == ExportFormat::PNG16) ? 16 : 8;
                    png_set_IHDR(png, info, w, h, bits, PNG_COLOR_TYPE_RGB,
                                 PNG_INTERLACE_NONE, PNG_COMPRESSION_TYPE_BASE, PNG_FILTER_TYPE_BASE);
                    png_write_info(png, info);
                    if (bits == 16) {
                        png_set_swap(png);
                        auto rgb16 = toEncoded16RGB(false);
                        for (int y = 0; y < h; ++y) {
                            png_write_row(png, reinterpret_cast<png_const_bytep>(rgb16.data() + static_cast<size_t>(y) * w * 3));
                        }
                    } else {
                        auto rgb8 = toEncoded8RGB();
                        for (int y = 0; y < h; ++y) {
                            png_write_row(png, rgb8.data() + static_cast<size_t>(y) * w * 3);
                        }
                    }
                    png_write_end(png, nullptr);
                    ok = true;
                }
                if (png) png_destroy_write_struct(&png, &info);
                std::fclose(fp);
            }
#endif
            break;
        }
        case ExportFormat::TIFF8:
        case ExportFormat::TIFF16:
        case ExportFormat::LinearDNG_TIFF16: {
#ifdef PH_HAVE_LIBTIFF
            TIFF* tif = TIFFOpen(outPath.c_str(), "w");
            if (tif) {
                bool is16 = (params.format != ExportFormat::TIFF8);
                bool isLinearDng = (params.format == ExportFormat::LinearDNG_TIFF16);
                TIFFSetField(tif, TIFFTAG_IMAGEWIDTH, w);
                TIFFSetField(tif, TIFFTAG_IMAGELENGTH, h);
                TIFFSetField(tif, TIFFTAG_SAMPLESPERPIXEL, 3);
                TIFFSetField(tif, TIFFTAG_BITSPERSAMPLE, is16 ? 16 : 8);
                TIFFSetField(tif, TIFFTAG_ORIENTATION, ORIENTATION_TOPLEFT);
                TIFFSetField(tif, TIFFTAG_PLANARCONFIG, PLANARCONFIG_CONTIG);
                TIFFSetField(tif, TIFFTAG_PHOTOMETRIC, PHOTOMETRIC_RGB);
                TIFFSetField(tif, TIFFTAG_COMPRESSION, COMPRESSION_ADOBE_DEFLATE);
                TIFFSetField(tif, TIFFTAG_SOFTWARE, "KuvaHaus " KUVAHAUS_VERSION_STRING " (Clean-Room Linear Pipeline)");
                if (isLinearDng) {
                    // Standard DNG 1.4 linear RGB tags
                    uint8_t dngVer[4] = {1, 4, 0, 0};
                    TIFFSetField(tif, TIFFTAG_DNGVERSION, dngVer);
                    TIFFSetField(tif, TIFFTAG_DNGBACKWARDVERSION, dngVer);
                    TIFFSetField(tif, TIFFTAG_UNIQUECAMERAMODEL,
                                 outImg.metadata.cameraModel.empty() ? "KuvaHaus Linear" : outImg.metadata.cameraModel.c_str());
                }
                if (is16) {
                    auto rgb16 = toEncoded16RGB(isLinearDng);
                    for (int y = 0; y < h; ++y) {
                        TIFFWriteScanline(tif, rgb16.data() + static_cast<size_t>(y) * w * 3, y, 0);
                    }
                } else {
                    auto rgb8 = toEncoded8RGB();
                    for (int y = 0; y < h; ++y) {
                        TIFFWriteScanline(tif, rgb8.data() + static_cast<size_t>(y) * w * 3, y, 0);
                    }
                }
                TIFFClose(tif);
                ok = true;
            }
#endif
            break;
        }
        case ExportFormat::WebP: {
#ifdef PH_HAVE_LIBWEBP
            auto rgb = toEncoded8RGB();
            uint8_t* encoded = nullptr;
            size_t sz = WebPEncodeRGB(rgb.data(), w, h, w * 3, static_cast<float>(params.quality), &encoded);
            if (encoded && sz > 0) {
                std::ofstream out(outPath, std::ios::binary);
                out.write(reinterpret_cast<const char*>(encoded), static_cast<std::streamsize>(sz));
                ok = out.good();
                WebPFree(encoded);
            }
#endif
            break;
        }
        case ExportFormat::JPEG_XL: {
#ifdef PH_HAVE_LIBJXL
            auto rgb = toEncoded8RGB();
            auto enc = JxlEncoderMake(nullptr);
            JxlBasicInfo basicInfo;
            JxlEncoderInitBasicInfo(&basicInfo);
            basicInfo.xsize = w;
            basicInfo.ysize = h;
            basicInfo.bits_per_sample = 8;
            basicInfo.num_color_channels = 3;
            basicInfo.uses_original_profile = JXL_FALSE;
            JxlEncoderSetBasicInfo(enc.get(), &basicInfo);

            JxlColorEncoding colorEnc{};
            JxlColorEncodingSetToSRGB(&colorEnc, JXL_FALSE);
            JxlEncoderSetColorEncoding(enc.get(), &colorEnc);

            JxlEncoderFrameSettings* frameSettings = JxlEncoderFrameSettingsCreate(enc.get(), nullptr);
            float dist = JxlEncoderDistanceFromQuality(static_cast<float>(params.quality));
            JxlEncoderSetFrameDistance(frameSettings, dist);

            JxlPixelFormat pxFmt{3, JXL_TYPE_UINT8, JXL_NATIVE_ENDIAN, 0};
            if (JxlEncoderAddImageFrame(frameSettings, &pxFmt, rgb.data(), rgb.size()) == JXL_ENC_SUCCESS) {
                JxlEncoderCloseInput(enc.get());
                std::vector<uint8_t> compressed(65536);
                uint8_t* nextOut = compressed.data();
                size_t availOut = compressed.size();
                JxlEncoderStatus st = JXL_ENC_NEED_MORE_OUTPUT;
                while (st == JXL_ENC_NEED_MORE_OUTPUT) {
                    st = JxlEncoderProcessOutput(enc.get(), &nextOut, &availOut);
                    if (st == JXL_ENC_NEED_MORE_OUTPUT) {
                        size_t offset = static_cast<size_t>(nextOut - compressed.data());
                        compressed.resize(compressed.size() * 2);
                        nextOut = compressed.data() + offset;
                        availOut = compressed.size() - offset;
                    }
                }
                if (st == JXL_ENC_SUCCESS) {
                    compressed.resize(static_cast<size_t>(nextOut - compressed.data()));
                    std::ofstream out(outPath, std::ios::binary);
                    out.write(reinterpret_cast<const char*>(compressed.data()),
                              static_cast<std::streamsize>(compressed.size()));
                    ok = out.good();
                }
            }
#endif
            break;
        }
        case ExportFormat::AVIF: {
#ifdef PH_HAVE_LIBAVIF
            auto rgb = toEncoded8RGB();
            avifImage* avif = avifImageCreate(w, h, 8, AVIF_PIXEL_FORMAT_YUV444);
            avifRGBImage avifRgb;
            avifRGBImageSetDefaults(&avifRgb, avif);
            avifRgb.format = AVIF_RGB_FORMAT_RGB;
            avifRgb.pixels = rgb.data();
            avifRgb.rowBytes = static_cast<uint32_t>(w * 3);
            if (avifImageRGBToYUV(avif, &avifRgb) == AVIF_RESULT_OK) {
                avifEncoder* encoder = avifEncoderCreate();
                encoder->quality = std::clamp(params.quality, 0, 100);
                encoder->speed = 6;
                avifRWData rawOut = AVIF_DATA_EMPTY;
                if (avifEncoderWrite(encoder, avif, &rawOut) == AVIF_RESULT_OK) {
                    std::ofstream out(outPath, std::ios::binary);
                    out.write(reinterpret_cast<const char*>(rawOut.data),
                              static_cast<std::streamsize>(rawOut.size));
                    ok = out.good();
                    avifRWDataFree(&rawOut);
                }
                avifEncoderDestroy(encoder);
            }
            avifImageDestroy(avif);
#endif
            break;
        }
        case ExportFormat::HEIF: {
#ifdef PH_HAVE_LIBHEIF
            auto rgb = toEncoded8RGB();
            heif_context* ctx = heif_context_alloc();
            heif_encoder* enc = nullptr;
            if (heif_context_get_encoder_for_format(ctx, heif_compression_HEVC, &enc).code == heif_error_Ok) {
                heif_encoder_set_lossy_quality(enc, std::clamp(params.quality, 1, 100));
                heif_image* himg = nullptr;
                heif_image_create(w, h, heif_colorspace_RGB, heif_chroma_interleaved_RGB, &himg);
                heif_image_add_plane(himg, heif_channel_interleaved, w, h, 8);
                int stride = 0;
                uint8_t* dst = heif_image_get_plane(himg, heif_channel_interleaved, &stride);
                for (int y = 0; y < h; ++y) {
                    std::memcpy(dst + y * stride, rgb.data() + static_cast<size_t>(y) * w * 3, static_cast<size_t>(w) * 3);
                }
                heif_image_handle* handle = nullptr;
                if (heif_context_encode_image(ctx, himg, enc, nullptr, &handle).code == heif_error_Ok) {
                    if (heif_context_write_to_file(ctx, outPath.c_str()).code == heif_error_Ok) {
                        ok = true;
                    }
                    heif_image_handle_release(handle);
                }
                heif_image_release(himg);
                heif_encoder_release(enc);
            }
            heif_context_free(ctx);
#endif
            break;
        }
    }

    if (!ok) {
        // Guaranteed fallback: write lossless PPM if codec library unavailable
        std::string fallbackPath = outPath + ".ppm";
        auto rgb = toEncoded8RGB();
        std::ofstream f(fallbackPath, std::ios::binary);
        f << "P6\n" << w << " " << h << "\n255\n";
        f.write(reinterpret_cast<const char*>(rgb.data()), static_cast<std::streamsize>(rgb.size()));
        if (f.good()) {
            res.ok = true;
            res.outputPath = fallbackPath;
            res.bytesWritten = fs::file_size(fallbackPath);
            return res;
        }
        res.error = "Failed to encode output file: " + outPath;
        return res;
    }

    res.ok = true;
    res.outputPath = outPath;
    if (fs::exists(outPath)) res.bytesWritten = fs::file_size(outPath);
    return res;
}

// Clean-Room Multi-Exposure HDR Merge (Debevec linear radiance fusion + Ward MTB translation alignment + ghosting weight)
bool mergeHdrBrackets(const std::vector<ImageBuffer>& brackets,
                      const std::vector<float>& exposureTimesSec,
                      ImageBuffer& outLinearHdr,
                      bool alignImages,
                      bool suppressGhosts) {
    if (brackets.empty() || brackets.size() != exposureTimesSec.size()) return false;
    int w = brackets[0].width();
    int h = brackets[0].height();
    for (const auto& b : brackets) {
        if (b.width() != w || b.height() != h) return false;
    }

    size_t refIdx = brackets.size() / 2;
    std::vector<std::pair<int, int>> shifts(brackets.size(), {0, 0});

    if (alignImages && brackets.size() > 1) {
        // Simple robust Ward Median Threshold Bitmap (MTB) alignment on downsampled luminance
        auto makeMtb = [&](const ImageBuffer& img) {
            ImageBuffer small = img.makePreview(256);
            std::vector<float> lums(small.pixelCount());
            for (int y = 0; y < small.height(); ++y)
                for (int x = 0; x < small.width(); ++x)
                    lums[y * small.width() + x] = luminanceRec2020(small.getRGB(x, y));
            std::vector<float> sorted = lums;
            std::nth_element(sorted.begin(), sorted.begin() + sorted.size() / 2, sorted.end());
            float med = sorted[sorted.size() / 2];
            std::vector<uint8_t> bits(lums.size());
            for (size_t i = 0; i < lums.size(); ++i) bits[i] = (lums[i] > med) ? 1 : 0;
            return std::tuple<std::vector<uint8_t>, int, int>{bits, small.width(), small.height()};
        };
        auto [refBits, sw, sh] = makeMtb(brackets[refIdx]);
        float scaleX = static_cast<float>(w) / sw;
        float scaleY = static_cast<float>(h) / sh;

        for (size_t i = 0; i < brackets.size(); ++i) {
            if (i == refIdx) continue;
            auto [curBits, cw, ch] = makeMtb(brackets[i]);
            int bestDx = 0, bestDy = 0;
            int bestErr = 1 << 30;
            for (int dy = -6; dy <= 6; ++dy) {
                for (int dx = -6; dx <= 6; ++dx) {
                    int err = 0;
                    for (int y = 6; y < sh - 6; ++y) {
                        for (int x = 6; x < sw - 6; ++x) {
                            err += (refBits[y * sw + x] != curBits[(y + dy) * sw + (x + dx)]) ? 1 : 0;
                        }
                    }
                    if (err < bestErr) {
                        bestErr = err;
                        bestDx = dx;
                        bestDy = dy;
                    }
                }
            }
            shifts[i] = {static_cast<int>(std::round(bestDx * scaleX)),
                         static_cast<int>(std::round(bestDy * scaleY))};
        }
    }

    outLinearHdr = ImageBuffer(w, h);
    outLinearHdr.colorSpace = brackets[refIdx].colorSpace;
    outLinearHdr.metadata = brackets[refIdx].metadata;

    // Hat weighting function favoring well-exposed mid-range linear samples
    auto hatWeight = [](float v) {
        float g = linearToSrgb(std::clamp(v, 0.0f, 1.0f));
        return std::max(0.005f, 1.0f - std::pow(2.0f * g - 1.0f, 6.0f));
    };

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            RGBf refPx = brackets[refIdx].getRGB(x, y);
            float refExp = std::max(1e-6f, exposureTimesSec[refIdx]);
            RGBf refRad = refPx * (1.0f / refExp);

            RGBf radSum{0.0f, 0.0f, 0.0f};
            float wSum = 0.0f;
            for (size_t i = 0; i < brackets.size(); ++i) {
                int sx = std::clamp(x + shifts[i].first, 0, w - 1);
                int sy = std::clamp(y + shifts[i].second, 0, h - 1);
                RGBf px = brackets[i].getRGB(sx, sy);
                float expT = std::max(1e-6f, exposureTimesSec[i]);
                RGBf rad = px * (1.0f / expT);
                float l = luminanceRec2020(px);
                float wt = hatWeight(l);
                if (suppressGhosts && i != refIdx) {
                    float diff = std::fabs(luminanceRec2020(rad) - luminanceRec2020(refRad))
                               / std::max(0.05f, luminanceRec2020(refRad));
                    wt *= std::exp(-diff * diff * 1.5f);
                }
                radSum += rad * wt;
                wSum += wt;
            }
            RGBf finalRad = (wSum > 1e-6f) ? (radSum * (refExp / wSum)) : refPx;
            outLinearHdr.setRGB(x, y, finalRad);
        }
    }
    return true;
}

std::vector<std::string> supportedCapabilities() {
    std::vector<std::string> caps = {"32-bit Float Linear Rec.2020 Core"};
#ifdef PH_HAVE_OPENMP
    caps.push_back("OpenMP Multi-Core");
#endif
#ifdef PH_HAVE_LIBRAW
    caps.push_back("LibRaw RAW Decoder");
#endif
#ifdef PH_HAVE_LENSFUN
    caps.push_back("Lensfun Optical Database");
#endif
#ifdef PH_HAVE_EXIV2
    caps.push_back("Exiv2 EXIF/IPTC/XMP");
#endif
#ifdef PH_HAVE_LCMS2
    caps.push_back("LittleCMS2 ICC Color Engine");
#endif
#ifdef PH_HAVE_FFTW3F
    caps.push_back("FFTW3 Frequency Deconvolution");
#endif
#ifdef PH_HAVE_ONNXRUNTIME
    caps.push_back("ONNX Runtime Neural Denoise Hook");
#endif
#ifdef PH_HAVE_LIBJXL
    caps.push_back("JPEG XL");
#endif
#ifdef PH_HAVE_LIBAVIF
    caps.push_back("AVIF");
#endif
#ifdef PH_HAVE_LIBHEIF
    caps.push_back("HEIF/HEIC");
#endif
#ifdef PH_HAVE_LIBTIFF
    caps.push_back("16-bit TIFF & Linear DNG");
#endif
#ifdef PH_HAVE_SQLITE3
    caps.push_back("SQLite3 DAM Catalog");
#endif
    return caps;
}

} // namespace ph
