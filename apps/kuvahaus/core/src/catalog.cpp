#include "kuvahaus/engines.hpp"
#include "kuvahaus/image_io.hpp"

#include <algorithm>
#include <cstdlib>
#include <filesystem>

#ifdef PH_HAVE_SQLITE3
#include <sqlite3.h>
#endif

namespace fs = std::filesystem;

namespace ph {

static std::string defaultCatalogPath() {
    const char* xdg = std::getenv("XDG_DATA_HOME");
    fs::path base;
    if (xdg && xdg[0] != '\0') {
        base = fs::path(xdg) / "kuvahaus";
    } else {
        const char* home = std::getenv("HOME");
        base = home ? (fs::path(home) / ".local/share/kuvahaus") : fs::temp_directory_path();
    }
    std::error_code ec;
    fs::create_directories(base, ec);
    return (base / "catalog.sqlite").string();
}

PhotoCatalog::PhotoCatalog(const std::string& dbPath)
    : dbPath_(dbPath.empty() ? defaultCatalogPath() : dbPath) {
#ifdef PH_HAVE_SQLITE3
    sqlite3* handle = nullptr;
    if (sqlite3_open(dbPath_.c_str(), &handle) == SQLITE_OK) {
        db_ = handle;
        initSchema();
    } else if (handle) {
        sqlite3_close(handle);
    }
#endif
}

PhotoCatalog::~PhotoCatalog() {
#ifdef PH_HAVE_SQLITE3
    if (db_) {
        sqlite3_close(static_cast<sqlite3*>(db_));
        db_ = nullptr;
    }
#endif
}

void PhotoCatalog::initSchema() {
#ifdef PH_HAVE_SQLITE3
    const char* sql = R"SQL(
        CREATE TABLE IF NOT EXISTS photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE NOT NULL,
            file_name TEXT NOT NULL,
            folder TEXT NOT NULL,
            camera_model TEXT DEFAULT '',
            lens_model TEXT DEFAULT '',
            date_time TEXT DEFAULT '',
            iso INTEGER DEFAULT 0,
            focal_mm REAL DEFAULT 0.0,
            aperture_f REAL DEFAULT 0.0,
            rating INTEGER DEFAULT 0,
            flag INTEGER DEFAULT 0,
            color_label INTEGER DEFAULT 0,
            is_raw INTEGER DEFAULT 0,
            keywords TEXT DEFAULT '',
            project_name TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_photos_folder ON photos(folder);
        CREATE INDEX IF NOT EXISTS idx_photos_rating ON photos(rating);
        CREATE INDEX IF NOT EXISTS idx_photos_project ON photos(project_name);
    )SQL";
    sqlite3_exec(static_cast<sqlite3*>(db_), sql, nullptr, nullptr, nullptr);
#endif
}

bool PhotoCatalog::upsertEntry(const CatalogEntry& e) {
#ifdef PH_HAVE_SQLITE3
    if (!db_) return false;
    const char* sql = R"SQL(
        INSERT INTO photos (path, file_name, folder, camera_model, lens_model, date_time,
                            iso, focal_mm, aperture_f, rating, flag, color_label, is_raw, keywords, project_name)
        VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15)
        ON CONFLICT(path) DO UPDATE SET
            camera_model=excluded.camera_model,
            lens_model=excluded.lens_model,
            date_time=excluded.date_time,
            iso=excluded.iso,
            focal_mm=excluded.focal_mm,
            aperture_f=excluded.aperture_f,
            is_raw=excluded.is_raw;
    )SQL";
    sqlite3_stmt* st = nullptr;
    if (sqlite3_prepare_v2(static_cast<sqlite3*>(db_), sql, -1, &st, nullptr) != SQLITE_OK) return false;
    sqlite3_bind_text(st, 1, e.path.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 2, e.fileName.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 3, e.folder.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 4, e.cameraModel.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 5, e.lensModel.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 6, e.dateTime.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int(st, 7, e.iso);
    sqlite3_bind_double(st, 8, e.focalLengthMm);
    sqlite3_bind_double(st, 9, e.apertureF);
    sqlite3_bind_int(st, 10, e.rating);
    sqlite3_bind_int(st, 11, e.flag);
    sqlite3_bind_int(st, 12, e.colorLabel);
    sqlite3_bind_int(st, 13, e.isRaw ? 1 : 0);
    sqlite3_bind_text(st, 14, e.keywordsCsv.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 15, e.projectName.c_str(), -1, SQLITE_TRANSIENT);
    bool ok = (sqlite3_step(st) == SQLITE_DONE);
    sqlite3_finalize(st);
    return ok;
#else
    (void)e;
    return false;
#endif
}

int PhotoCatalog::scanFolder(const std::string& folderPath, bool recursive) {
    if (!fs::exists(folderPath) || !fs::is_directory(folderPath)) return 0;
    int count = 0;

    auto processPath = [&](const fs::path& p) {
        if (!fs::is_regular_file(p)) return;
        std::string full = p.string();
        if (!isSupportedImagePath(full)) return;
        ImageMetadata meta;
        readMetadata(full, meta);
        CatalogEntry entry;
        entry.path = full;
        entry.fileName = p.filename().string();
        entry.folder = p.parent_path().string();
        entry.cameraModel = meta.cameraModel;
        entry.lensModel = meta.lensModel;
        entry.dateTime = meta.dateTime;
        entry.iso = meta.iso;
        entry.focalLengthMm = meta.focalLengthMm;
        entry.apertureF = meta.apertureF;
        entry.isRaw = isRawFilePath(full);
        if (upsertEntry(entry)) ++count;
    };

    std::error_code ec;
    if (recursive) {
        for (const auto& entry : fs::recursive_directory_iterator(folderPath, fs::directory_options::skip_permission_denied, ec)) {
            processPath(entry.path());
        }
    } else {
        for (const auto& entry : fs::directory_iterator(folderPath, ec)) {
            processPath(entry.path());
        }
    }
    return count;
}

std::vector<CatalogEntry> PhotoCatalog::query(const CatalogFilter& f) const {
    std::vector<CatalogEntry> out;
#ifdef PH_HAVE_SQLITE3
    if (!db_) return out;
    std::string sql = "SELECT id, path, file_name, folder, camera_model, lens_model, date_time, "
                      "iso, focal_mm, aperture_f, rating, flag, color_label, is_raw, keywords, project_name "
                      "FROM photos WHERE rating >= ?1";
    if (!f.folder.empty()) sql += " AND folder = ?2";
    if (!f.projectName.empty()) sql += " AND project_name = ?3";
    if (f.flagFilter != -99) sql += " AND flag = ?4";
    if (f.colorLabelFilter >= 0) sql += " AND color_label = ?5";
    if (f.rawOnly) sql += " AND is_raw = 1";
    if (!f.searchText.empty()) {
        sql += " AND (file_name LIKE ?6 OR camera_model LIKE ?6 OR lens_model LIKE ?6 OR keywords LIKE ?6)";
    }
    sql += " ORDER BY file_name ASC;";

    sqlite3_stmt* st = nullptr;
    if (sqlite3_prepare_v2(static_cast<sqlite3*>(db_), sql.c_str(), -1, &st, nullptr) != SQLITE_OK) return out;
    sqlite3_bind_int(st, 1, f.minRating);
    if (!f.folder.empty()) sqlite3_bind_text(st, 2, f.folder.c_str(), -1, SQLITE_TRANSIENT);
    if (!f.projectName.empty()) sqlite3_bind_text(st, 3, f.projectName.c_str(), -1, SQLITE_TRANSIENT);
    if (f.flagFilter != -99) sqlite3_bind_int(st, 4, f.flagFilter);
    if (f.colorLabelFilter >= 0) sqlite3_bind_int(st, 5, f.colorLabelFilter);
    std::string likePattern = "%" + f.searchText + "%";
    if (!f.searchText.empty()) sqlite3_bind_text(st, 6, likePattern.c_str(), -1, SQLITE_TRANSIENT);

    auto colStr = [&](int c) -> std::string {
        const unsigned char* txt = sqlite3_column_text(st, c);
        return txt ? reinterpret_cast<const char*>(txt) : "";
    };

    while (sqlite3_step(st) == SQLITE_ROW) {
        CatalogEntry e;
        e.id = sqlite3_column_int64(st, 0);
        e.path = colStr(1);
        e.fileName = colStr(2);
        e.folder = colStr(3);
        e.cameraModel = colStr(4);
        e.lensModel = colStr(5);
        e.dateTime = colStr(6);
        e.iso = sqlite3_column_int(st, 7);
        e.focalLengthMm = static_cast<float>(sqlite3_column_double(st, 8));
        e.apertureF = static_cast<float>(sqlite3_column_double(st, 9));
        e.rating = sqlite3_column_int(st, 10);
        e.flag = sqlite3_column_int(st, 11);
        e.colorLabel = sqlite3_column_int(st, 12);
        e.isRaw = (sqlite3_column_int(st, 13) != 0);
        e.keywordsCsv = colStr(14);
        e.projectName = colStr(15);
        out.push_back(std::move(e));
    }
    sqlite3_finalize(st);
#else
    (void)f;
#endif
    return out;
}

static bool updateIntField(void* db, const char* col, const std::string& path, int val) {
#ifdef PH_HAVE_SQLITE3
    if (!db) return false;
    std::string sql = std::string("UPDATE photos SET ") + col + " = ?1 WHERE path = ?2;";
    sqlite3_stmt* st = nullptr;
    if (sqlite3_prepare_v2(static_cast<sqlite3*>(db), sql.c_str(), -1, &st, nullptr) != SQLITE_OK) return false;
    sqlite3_bind_int(st, 1, val);
    sqlite3_bind_text(st, 2, path.c_str(), -1, SQLITE_TRANSIENT);
    bool ok = (sqlite3_step(st) == SQLITE_DONE);
    sqlite3_finalize(st);
    return ok;
#else
    (void)db; (void)col; (void)path; (void)val;
    return false;
#endif
}

static bool updateTextField(void* db, const char* col, const std::string& path, const std::string& val) {
#ifdef PH_HAVE_SQLITE3
    if (!db) return false;
    std::string sql = std::string("UPDATE photos SET ") + col + " = ?1 WHERE path = ?2;";
    sqlite3_stmt* st = nullptr;
    if (sqlite3_prepare_v2(static_cast<sqlite3*>(db), sql.c_str(), -1, &st, nullptr) != SQLITE_OK) return false;
    sqlite3_bind_text(st, 1, val.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 2, path.c_str(), -1, SQLITE_TRANSIENT);
    bool ok = (sqlite3_step(st) == SQLITE_DONE);
    sqlite3_finalize(st);
    return ok;
#else
    (void)db; (void)col; (void)path; (void)val;
    return false;
#endif
}

bool PhotoCatalog::setRating(const std::string& path, int rating) {
    return updateIntField(db_, "rating", path, std::clamp(rating, 0, 5));
}
bool PhotoCatalog::setFlag(const std::string& path, int flag) {
    return updateIntField(db_, "flag", path, std::clamp(flag, -1, 1));
}
bool PhotoCatalog::setColorLabel(const std::string& path, int colorLabel) {
    return updateIntField(db_, "color_label", path, std::clamp(colorLabel, 0, 5));
}
bool PhotoCatalog::setKeywords(const std::string& path, const std::string& keywordsCsv) {
    return updateTextField(db_, "keywords", path, keywordsCsv);
}
bool PhotoCatalog::setProject(const std::string& path, const std::string& projectName) {
    return updateTextField(db_, "project_name", path, projectName);
}

std::vector<std::string> PhotoCatalog::listProjects() const {
    std::vector<std::string> out;
#ifdef PH_HAVE_SQLITE3
    if (!db_) return out;
    const char* sql = "SELECT DISTINCT project_name FROM photos WHERE project_name != '' ORDER BY project_name;";
    sqlite3_stmt* st = nullptr;
    if (sqlite3_prepare_v2(static_cast<sqlite3*>(db_), sql, -1, &st, nullptr) == SQLITE_OK) {
        while (sqlite3_step(st) == SQLITE_ROW) {
            const unsigned char* t = sqlite3_column_text(st, 0);
            if (t) out.emplace_back(reinterpret_cast<const char*>(t));
        }
        sqlite3_finalize(st);
    }
#endif
    return out;
}

} // namespace ph
