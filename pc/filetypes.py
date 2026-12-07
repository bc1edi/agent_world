CATEGORY_EXTENSIONS = {
    "code": {"ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "rs", "go", "java", "kt", "swift", "c", "h", "cpp", "hpp",
             "cs", "rb", "php", "sh", "bash", "zsh", "gd", "lua", "sql", "html", "css", "scss", "svelte", "vue"},
    "doc": {"md", "txt", "pdf", "doc", "docx", "odt", "rtf", "epub", "pptx", "ppt", "odp", "xlsx", "xls", "ods", "csv"},
    "image": {"png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff", "heic", "psd", "xcf", "kra", "svg", "ico"},
    "audio": {"mp3", "wav", "flac", "ogg", "m4a", "aac", "aiff", "mid", "midi"},
    "video": {"mp4", "mov", "mkv", "webm", "avi", "m4v"},
    "archive": {"zip", "tar", "gz", "tgz", "xz", "bz2", "7z", "rar", "deb", "rpm", "appimage", "iso", "dmg"},
    "studio": {"blend", "blend1", "fbx", "obj", "glb", "gltf", "stl", "uasset", "umap", "usd", "usdz", "3ds"},
    "data": {"json", "yaml", "yml", "toml", "lock", "xml", "ini", "cfg", "conf", "plist", "db", "sqlite"},
}
EXTENSION_CATEGORY = {extension: category for category, extensions in CATEGORY_EXTENSIONS.items() for extension in extensions}


def file_category(name):
    if "." not in name.strip("."):
        return "other"
    return EXTENSION_CATEGORY.get(name.rsplit(".", 1)[-1].lower(), "other")
