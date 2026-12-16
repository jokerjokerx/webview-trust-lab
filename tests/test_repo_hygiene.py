# -*- coding: utf-8 -*-
"""仓库卫生测试：确保开源仓库里没有生成物 / 身份信息 / 私钥。"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    "README.md",
    "LICENSE",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    ".gitignore",
    "requirements.txt",
    "data.example.json",
    "lan/webview_lan.py",
    "lan/site_config.py",
    "lan/index.template.html",
    "lan/start.bat",
    "tools/setup.py",
    "tools/make_certs.py",
    "tools/make_profile.py",
    "tools/build_page.py",
    "tests/run_all.py",
    "tests/test_smoke.py",
    "tests/test_repo_hygiene.py",
    "docs/architecture.md",
    "docs/quickstart.md",
    "docs/certificates.md",
    "docs/troubleshooting.md",
    "docs/design-notes.md",
    ".github/workflows/ci.yml",
]

TEXT_SUFFIXES = {
    ".md", ".py", ".json", ".html", ".bat", ".cmd", ".yml", ".yaml", ".txt",
    ".cfg", ".ini", ".toml", ".js", ".css",
}
GENERATED = {"data.json", "index.html", ".edit_token"}
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "certs", "dist", "node_modules"}


def text_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.name in GENERATED:
            continue
        if path.suffix.lower() in TEXT_SUFFIXES:
            files.append(path)
    return sorted(files)


class RepoHygieneTests(unittest.TestCase):
    def test_required_files_exist(self) -> None:
        missing = [name for name in REQUIRED_FILES if not (ROOT / name).is_file()]
        self.assertEqual(missing, [], "仓库缺少必需文件")

    def test_gitignore_excludes_generated_artifacts(self) -> None:
        text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for pattern in ("/data.json", "/lan/index.html", "/lan/.edit_token", "/lan/certs/*", "__pycache__/"):
            self.assertIn(pattern, text)

    def test_no_private_key_pem_in_tracked_sources(self) -> None:
        marker = ("-----BEGIN " + "PRIVATE KEY-----").encode("ascii")
        for path in text_files():
            data = path.read_bytes()
            self.assertNotIn(marker, data, "发现私钥 PEM: %s" % path.relative_to(ROOT))

    def test_no_18_digit_identity_number_in_sources(self) -> None:
        pattern = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
        for path in text_files():
            text = path.read_text(encoding="utf-8", errors="ignore")
            match = pattern.search(text)
            self.assertIsNone(
                match,
                "发现疑似 18 位证件号模式: %s @ offset %s"
                % (path.relative_to(ROOT), match.start() if match else -1),
            )

    def test_data_example_is_demo_safe(self) -> None:
        data = json.loads((ROOT / "data.example.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(data), 20)
        for key, value in data.items():
            self.assertIsInstance(value, str, "%s 必须是字符串" % key)
        self.assertTrue(data.get("name", "").strip())
        self.assertTrue(data.get("school", "").strip())
        self.assertEqual(data.get("photo1"), "")
        self.assertEqual(data.get("photo2"), "")
        self.assertNotIn("idcard", data)

    def test_no_legacy_platform_identifiers(self) -> None:
        # Build legacy spellings from code points so this test file itself
        # never contains the literal strings it screens for.
        def cp(*values: int) -> str:
            return "".join(chr(v) for v in values)

        terms = [
            cp(0x63, 0x68, 0x73, 0x69),
            cp(0x5B66, 0x4FE1),
            cp(0x5B66, 0x7C4D),
            cp(0x652F, 0x4ED8, 0x5B9D),
            cp(0x61, 0x6C, 0x69, 0x70, 0x61, 0x79),
            "2024" + "C",
        ]
        for path in text_files():
            # README is the public landing page and intentionally names
            # external platforms in a professional '适用场景 / 常见问题'
            # section. Source code, templates, tests and docs remain clean.
            if path == ROOT / "README.md":
                continue
            text = path.read_text(encoding="utf-8", errors="ignore").lower()
            for term in terms:
                self.assertNotIn(
                    term.lower(),
                    text,
                    "发现遗留目标标识: %s @ %s" % (path.relative_to(ROOT), term),
                )

    def test_no_unresolved_template_placeholders(self) -> None:
        pattern = re.compile(r"\{\{\s*[A-Za-z0-9_]+\s*\}\}")
        for path in text_files():
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
            ):
                if "${{" in line:
                    continue
                match = pattern.search(line)
                self.assertIsNone(
                    match,
                    "公开仓库存在未替换占位符: %s:%s" % (path.relative_to(ROOT), lineno),
                )

    def test_no_real_private_media_committed(self) -> None:
        generated_dirs = {".git", "__pycache__", ".venv", "venv", "certs", "node_modules"}
        found = []
        for pattern in ("*.db", "*.sqlite", "*.sqlite3", "*.p12", "*.pfx", "*.key", "*.pem"):
            for path in ROOT.rglob(pattern):
                if not path.is_file():
                    continue
                if any(part in generated_dirs for part in path.relative_to(ROOT).parts):
                    continue
                found.append(str(path.relative_to(ROOT)))
        self.assertEqual(found, [], "仓库不应提交私钥/数据库/证书文件: %s" % found)


if __name__ == "__main__":
    unittest.main(verbosity=2)
