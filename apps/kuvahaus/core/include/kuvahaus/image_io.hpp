#pragma once

#include <string>
#include <vector>

#include "kuvahaus/edit_params.hpp"
#include "kuvahaus/types.hpp"

namespace ph {

struct LoadOptions {
    DemosaicAlgorithm demosaic = DemosaicAlgorithm::DCB;
    bool halfSizePreview = false;
    bool autoWhiteBalance = false;
    bool useCameraWB = true;
    int highlightMode = 2; // 0=clip, 1=unclip, 2=blend, 3+=rebuild
};

struct ExportResult {
    bool ok = false;
    std::string outputPath;
    std::string error;
    size_t bytesWritten = 0;
};

// Detects whether file extension is a supported camera RAW format
bool isRawFilePath(const std::string& path);
bool isSupportedImagePath(const std::string& path);
std::vector<std::string> listSupportedImagesInFolder(const std::string& folderPath, bool recursive = false);

// Loads RAW (via LibRaw) or standard formats (TIFF, PNG, JPEG, WebP, JXL, HEIF, AVIF, PPM)
// into a 32-bit float linear working-space ImageBuffer with full EXIF/IPTC/XMP metadata
bool loadImage(const std::string& path, ImageBuffer& outImage,
               const LoadOptions& options = {}, std::string* errorOut = nullptr);

// Extracts fast embedded JPEG/thumbnail preview for Library DAM grid
bool loadThumbnail(const std::string& path, int maxDim, ImageBuffer& outThumb);

// Reads EXIF/IPTC/XMP metadata using Exiv2 (or LibRaw fallback)
bool readMetadata(const std::string& path, ImageMetadata& outMeta);

// Exports processed image in requested format, bit depth, color space, watermark & metadata
ExportResult exportImage(const ImageBuffer& processedLinear,
                         const ExportParams& params,
                         const std::string& explicitOutputPath = "");

// HDR Multi-Exposure Merge (Debevec radiance fusion + Ward MTB alignment + ghosting suppression)
bool mergeHdrBrackets(const std::vector<ImageBuffer>& brackets,
                      const std::vector<float>& exposureTimesSec,
                      ImageBuffer& outLinearHdr,
                      bool alignImages = true,
                      bool suppressGhosts = true);

// List of compiled-in codec & backend capabilities
std::vector<std::string> supportedCapabilities();

} // namespace ph
