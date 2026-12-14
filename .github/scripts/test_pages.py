"""Regression tests for the publication boundary. No network or personal data."""
import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pages


class PagesChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parents[2]
        cls.files = {name: (cls.root / name).read_bytes() for name in pages.SITE}

    def inject(self, text, name="support/index.html"):
        changed = dict(self.files)
        changed[name] += text.encode()
        with self.assertRaises(ValueError):
            pages.validate(changed)

    def test_build_has_only_public_files_and_rejects_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            (Path(tmp) / "untracked.zip").touch()
            pages.build(self.files, out)
            actual = {str(f.relative_to(out)): f.read_bytes() for f in out.rglob("*") if f.is_file()}
            self.assertEqual(set(actual), set(pages.SITE))
            self.assertTrue(all(actual[k] == self.files[k] for k in actual))
            with self.assertRaises(FileExistsError):
                pages.build(self.files, out)

    def test_extra_missing_or_modified_files(self):
        for extra in ("draft.dmg", ".env", "notes.docx", ".DS_Store", "assets/photo.jpg"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                pages.validate({**self.files, extra: b""})
        for name in ("CNAME", "assets/icon.png", "privacy/index.html"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                pages.validate({**self.files, name: b"changed"})
        with self.assertRaises(ValueError):
            pages.validate({k: v for k, v in self.files.items() if k != "en/privacy/index.html"})

    def test_symlinks_and_staged_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                subprocess.run(["git", *args], check=True, cwd=root, capture_output=True)
            git("init", "--quiet")
            pages.build(self.files, root / "copy")
            for child in (root / "copy").iterdir():
                child.rename(root / child.name)
            git("add", "--all")
            pages.load(root, staged=True)
            # A local edit must not conceal a separate staged change.
            f = root / "index.html"
            f.write_bytes(self.files["index.html"] + b"/Users/example/private")
            git("add", "index.html")
            f.write_bytes(self.files["index.html"])
            with self.assertRaises(ValueError):
                pages.load(root, staged=True)
            f.rename(root / "old")
            f.symlink_to("old")
            with self.assertRaises(ValueError):
                pages.load(root)
            git("add", "index.html")
            with self.assertRaises(ValueError):
                pages.load(root, staged=True)
            f.unlink()
            (root / "old").rename(f)
            (root / "hidden.zip").touch()
            git("add", "-f", "index.html", "hidden.zip")
            with self.assertRaises(ValueError):
                pages.load(root, staged=True)

    def test_private_text_and_encoded_document_references(self):
        for value in ("person@example.org", "key.dmg", "notes.ipa", "/Users/example/notes",
                      "&#47;home/example/notes", "file%253A%252F%252F%252Fexample",
                      "token=example", "API key: example", "A"*32, "http://localhost:8080/"):
            with self.subTest(case=value[:5]):
                self.inject(f"<!-- {value} -->")

    def test_no_active_content_or_hidden_download(self):
        for text in ('<script>alert(0)</script>', '<img src="data:image/png;base64,AAAA">',
                     '<a download href="./">link</a>', '<div onclick="example()">click</div>',
                     '<meta http-equiv="refresh" content="0;url=elsewhere">',
                     '<style>div{background:url(//example.org)}</style>',
                     '<iframe src="about:blank"></iframe>', '<a href="javascript:void(0)">X</a>'):
            self.inject(text)
        self.inject('@import "https://example.org";', "assets/site.css")

    def test_link_destinations_and_fragments(self):
        for link in ("#unknown", "../privacy/#unknown", "../missing/", "//example.org/",
                     "https://example.org/", "https://github.com/example/private", "ftp://example.org/",
                     "mailto:person@example.org", "../private%2Epdf", "?key=example"):
            self.inject(f'<a href="{link}">link</a>')
        self.inject('<a href="../privacy/">external</a>', "nextgen/index.html")

    def test_live_check_rejects_bad_redirect_status_and_stale_content(self):
        def answer(path, redirect=False):
            if redirect:
                return f"301 {pages.ORIGIN}/".encode()
            name = path[1:] + ("index.html" if path.endswith("/") else "")
            return self.files[name] + b"\n200"
        with contextlib.redirect_stdout(io.StringIO()), patch.object(pages, "fetch") as fetch:
            fetch.side_effect = answer
            pages.verify(self.files, attempts=1)
            for path, response in (('http', b'301 https://example.org/'), ('/privacy/', b'stale\n200'),
                                   ('/en/support/', b'missing\n404'), ('/assets/icon.png', b'\n301')):
                def changed(url, redirect=False):
                    if ('http' if redirect else url) == path:
                        return response
                    return answer(url, redirect)
                fetch.side_effect = changed
                with self.assertRaises(ValueError):
                    pages.verify(self.files, attempts=1)


if __name__ == "__main__":
    unittest.main()
