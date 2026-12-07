import json
import re
from pathlib import Path

CONFIG_PATH = Path(__file__).with_name("privacy.json")

ALWAYS_SECRET_PATTERNS = [
    r"^\.env", r"\.pem$", r"\.key$", r"\.p12$", r"\.pfx$", r"\.kdbx$", r"^id_(rsa|ed25519|ecdsa|dsa)",
    r"macaroon", r"api[_-]?key", r"private[_-]?key", r"\.ovpn$", r"auth\.json$", r"\.cookie$",
]
SECRET_WORD_PATTERNS = [r"wallet", r"mnemonic", r"seed", r"secret", r"credential", r"passw", r"token", r"cookie", r"keystore"]
SOURCE_CODE_EXTENSIONS = {
    "ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "rs", "go", "java", "kt", "swift", "c", "h", "cpp", "hpp",
    "cs", "rb", "php", "css", "scss", "html", "svg", "png", "jpg", "webp", "test", "spec", "snap", "gd", "tscn",
}
HEX_TOKEN = re.compile(r"^[A-Fa-f0-9]{32,}$")
MIXED_TOKEN = re.compile(r"^(?=.*\d)(?=.*[a-z])(?=.*[A-Z])[A-Za-z0-9_\-]{24,}$")
VAULT_FOLDER_PATTERN = re.compile(r"^(secrets?|credentials?|keys|keystore\d*|private|wallets?|_?auth|1password|seeds?|\.?ssh|\.?gnupg)$", re.IGNORECASE)
WAREHOUSE_NAMES = {
    "node_modules", "__pycache__", "build", "dist", "target", "venv", ".venv", "vendor", "cache",
    "Cache", "out", "coverage", "DerivedDataCache", "Intermediate", "Binaries", "Saved",
}
HIDDEN_LABEL = "privato"
PROTECTED_FILE_LABEL = "file protetto"


def _load_config():
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (OSError, ValueError):
        return {}


class Privacy:
    def __init__(self, config=None):
        config = _load_config() if config is None else config
        self.hidden_names = set(config.get("hidden_names", []))
        self.vault_names = set(config.get("vault_names", []))
        self.skipped_names = set(config.get("skipped_names", []))
        self._always_secret = re.compile("|".join(ALWAYS_SECRET_PATTERNS), re.IGNORECASE)
        self._secret_word = re.compile("|".join(SECRET_WORD_PATTERNS), re.IGNORECASE)

    @staticmethod
    def looks_like_token(name):
        stem = name.rsplit(".", 1)[0]
        return bool(HEX_TOKEN.match(stem) or (MIXED_TOKEN.match(stem) and stem.count("-") + stem.count("_") < 3))

    def is_secret_name(self, name):
        if self._always_secret.search(name) or self.looks_like_token(name):
            return True
        extension = name.rsplit(".", 1)[-1].lower() if "." in name.strip(".") else ""
        return bool(self._secret_word.search(name)) and extension not in SOURCE_CODE_EXTENSIONS

    def is_vault_folder(self, name):
        return name in self.vault_names or bool(VAULT_FOLDER_PATTERN.match(name)) or self.looks_like_token(name)

    def classify_folder(self, name):
        if name.startswith(".") or name in self.skipped_names:
            return "skip"
        if name in self.hidden_names:
            return "hidden"
        if self.is_vault_folder(name):
            return "vault"
        if name in WAREHOUSE_NAMES:
            return "warehouse"
        return "folder"

    def display_name(self, name):
        if name in self.hidden_names:
            return HIDDEN_LABEL
        if self.looks_like_token(name):
            return "••••"
        return name

    def public_segments(self, parts, last_is_file=False):
        visible = []
        for index, name in enumerate(parts):
            is_file = last_is_file and index == len(parts) - 1
            if name.startswith(".") or name in self.skipped_names:
                break
            if name in self.hidden_names:
                visible.append(HIDDEN_LABEL)
                break
            if is_file and self.is_secret_name(name):
                visible.append(PROTECTED_FILE_LABEL)
                break
            visible.append(self.display_name(name))
            if not is_file and self.is_vault_folder(name):
                break
        return visible
