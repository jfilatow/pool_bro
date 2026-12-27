import hashlib
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", ".pytest_cache", "node_modules"}
BINARY_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".woff", ".woff2"}

# SHA-256 digests of forbidden personal/private terms (stored as hashes so no private literals appear in this repo)
FORBIDDEN_TERM_HASHES = set([
    "795a9cb77b8fdabfe057fddcc3c975cb15238087e266ae3b1b622a8d7038b212",
    "0c73a07161524b2d60bfa700fa537b5385409239a41e5844c31c8a0e7b09ae96",
    "66e81f1c27f73b3aa21ec182330b0404ad01b86415ad6c08d0aace300a5923e6",
    "62f3cef2de450f41a029d142af609faabe187f79431cac037b9057866793406d",
    "6b4dd2d449aa8727c4af08d17825f7d19ce1bd56f0ef42da4e014c058f872bdd",
    "61de0c5b9120202b9255b7996ffb4f1c8efa3f06920123c42a444b804215019d",
    "dc617647d188dde2e980e4b97769c72cc6234142045fda0e0526ea2417c9d081",
    "8213a074b3351b28d5bc9b7d32d087e62a95caf8e690cb30c89bb1d775ea2cfe",
    "da0689cbb039a506632830e76672cc426a1f82875f3f872ab14ddb886c19ad0b",
    "dc1a90bdf7b5f710e3a4daa2ec80a45fd43b3056269792d53532fa7d80db0814",
    "60ab0426fef077d6e1f8bd0b2a497642a0a626365aee6100205a8f1c8fbb2254",
    "cda386e70e4c2a6c50e8eadb3e65f68ab59625d29bc442037cb7da2a39a5650b",
    "dca1a74147a9628bd15682579ae6c05ab4baadc837a8364ec0ba611fb1987db4",
    "78ef6cc349d0ce8c029a5ed66858b72e0f3380842bbb56909175b5c98060fd99",
    "aaf6ae7c807bd8d6ef1889582320dc56cc696e3e45ff0f7c9a530d9938483de6",
    "27d300fe53b3b94f115cfd63be02d868bcb8f755e56893709418084c1bfab1cd",
    "4c1001c251c1c923bca00789638afb17e908d526bf3e9975407c65d2b03f4b10",
    "2fdfb2a32ee1c40f9c00c987c2d81788e6e968ce271b8daec716447a390ed713",
    "42570c45c81fdb5d1964f9e7aaead823df063412a3ae28ddca46dadb25bf6282",
    "ae89323c1b89d564e5cc8d23558e8c40317a1c624f4b8e461f36708f9819b083",
    "e762a7d71191ebce5b1c877b0c0ee987dfa5a397cc4dec869a9bcae41357b0dd",
    "b518fa547de3502dc9db898f547241c28825487925f122939f1df7b9ea08c1d1",
    "1ce7a0cc652bad39be86a79a7333392f8a5105a7cf8b7c87d1c91ab079e4179e",
    "b54d95d5181f7d877750c4d354815886adffd5f9b8a6da72328603b91ecf1bf8",
    "37943a9aa2d596bc7e2212a32270c1f710bb3614ebc954f79c0fd506e405537d",
    "609ea4bf975eace0768c1a65efa428ec66813f65dff0e0febeba2f8f1175896e",
    "719dd82c92010bd20cb851128d46949592e8490ca8a9bc56096941b486d0c83f",
    "8e424db8e5664ade76226356bcf5ef6ad9d0879bdad6377db835868b17c443ba",
    "591bfe88c880df9685d3e298cac2271681a78e017441426ae3d5bd6c73cd3db7",
    "70298bb80045115c6eeb00c95d2bc7299a44b80a6e3d63badbb5bf7b57dd3f49",
    "35b7682ae0a8d274586942d807c1d36220944ad791903f0728d4723557e91db9"
])

# Generic PII / local-path / secret patterns
FORBIDDEN_REGEXES = [
    ("local_path", re.compile(r"(?i)(/workspace/pool|/home/box|/Users/[A-Za-z0-9._-]+|C:\\Users\\)")),
    ("secret_token", re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})")),
    ("uuid", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)),
    ("personal_email", re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.com\b|example\.org\b|users\.noreply\.github\.com\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
]


def iter_text_files(root: Path):
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() in BINARY_EXTS:
            continue
        yield p


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.lower().encode("utf-8")).hexdigest()


class TestPrivacyLint(unittest.TestCase):
    def test_no_personal_data_paths_or_secrets(self) -> None:
        violations: list[str] = []
        token_re = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")

        for path in iter_text_files(REPO_ROOT):
            rel = path.relative_to(REPO_ROOT)
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue

            # 1. Generic regex checks (skip test_privacy.py's own regex definitions line)
            for name, rx in FORBIDDEN_REGEXES:
                if rel.as_posix() == "tests/test_privacy.py":
                    continue
                for m in rx.finditer(text):
                    violations.append(f"{rel}: matched {name} -> {m.group(0)!r}")

            # 2. Hashed blocklist checks over 1-grams, 2-grams, and 3-grams
            words = token_re.findall(text.lower())
            for i in range(len(words)):
                w1 = words[i]
                if sha256_hex(w1) in FORBIDDEN_TERM_HASHES:
                    violations.append(f"{rel}: matched forbidden 1-gram token")
                if i + 1 < len(words):
                    w2 = f"{words[i]} {words[i + 1]}"
                    if sha256_hex(w2) in FORBIDDEN_TERM_HASHES:
                        violations.append(f"{rel}: matched forbidden 2-gram token")
                if i + 2 < len(words):
                    w3 = f"{words[i]} {words[i + 1]} {words[i + 2]}"
                    if sha256_hex(w3) in FORBIDDEN_TERM_HASHES:
                        violations.append(f"{rel}: matched forbidden 3-gram token")

        self.assertEqual(violations, [], "Privacy lint violations found:\n" + "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
