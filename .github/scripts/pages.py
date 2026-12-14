"""Build the static site from an explicit file list and check the deployed copy."""
import argparse
import hashlib
import html
import re
import stat
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

DOMAIN = "support.tickertwister.com"
ORIGIN = "https://" + DOMAIN
PAGES = ("index.html",) + tuple(
    f"{lang}{page}/index.html" for lang in ("", "en/") for page in ("support", "privacy", "nextgen")
)
SITE = (*PAGES, "assets/icon.png", "assets/site.css", "CNAME")
MAINTENANCE = {
    ".gitignore", ".nojekyll", ".github/dependabot.yml", ".github/workflows/pages.yml",
    ".github/scripts/pages.py", ".github/scripts/test_pages.py", ".github/MAINTENANCE.md",
}
ICON_SHA256 = "bac68bcd800d8bd5d1e14b24b51a4a4405be8909623be075448d9a9d03863aec"
PROJECT = "https://github.com/BobCeulemans/tickertwister-desktop/"
EXTERNAL = {
    "mailto:support@tickertwister.com",
    "https://aistudio.google.com/docs/terms",
    "https://developers.openai.com/api/docs/guides/your-data",
    "https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection",
    "https://legal.yahoo.com/ie/en/yahoo/privacy/index.html",
    "https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data",
    PROJECT + "issues", PROJECT + "tree/v1.3.0#user-guides", PROJECT + "releases/tag/v1.3.0",
} | {
    PROJECT + f"releases/download/v1.3.0/{guide}-{lang}.pdf"
    for guide in ("Quick-Guide", "User-Guide", "Tickertwister-Desktop-v1.3.0")
    for lang in ("NL", "EN")
}
# Do not echo rejected input, including names of unexpected files, into public logs.
PRIVATE = re.compile(
    r"file\s*:/{1,3}|(?:^|[\s'\"(=])~/|(?:/Users/|/home/|/private/|/Volumes/|/tmp/|\b[A-Z]:[\\/])"
    r"|(?:localhost|127\.0\.0\.1|0\.0\.0\.0)\b|data\s*:\s*[\w+-]+/|;\s*base64\s*,"
    r"|\.(?:dmg|ipa|zip|pkg|p12|pem|keychain|mobileprovision|tickertwister(?!\.com)|env|xlsx?|csv|docx?)\b"
    r"|[\w.%+-]+@[\w.-]+\.[a-z]{2,}|-----BEGIN [\w ]*PRIVATE KEY"
    r"|(?:api[-_ ]?key|token|password|secret|authorization)[\"']?\s*[:=]\s*\S+"
    r"|(?<![\w-])(?:gh[pousr]_|github_pat_|sk-)[a-z0-9_-]{12,}|[a-z0-9_+]{32,}",
    re.I,
)
TAGS = set(("html head body title meta link style main section header footer nav div span a img "
            "p h1 h2 h3 b i strong em small ol ul li time code details summary aside dl dt dd svg path br").split())
ATTRS = set(("lang charset name content http-equiv rel href hreflang class src alt width height "
             "aria-label aria-current id datetime aria-labelledby type viewbox fill d stroke stroke-width "
             "open data-caption").split())


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_text(raw):
    text = raw.decode("utf-8")
    decoded = text
    for _ in range(3):
        decoded = unquote(html.unescape(decoded))
    decoded = decoded.replace("support@tickertwister.com", "")
    require(not PRIVATE.search(decoded), "possible private data or unapproved document")
    require(not re.search(r"@import|url\s*\(|\\|javascript\s*:|\x00", decoded, re.I),
            "unsupported resource or active content")
    return text


def route(name):
    return "/" + name.removesuffix("index.html")


class Page(HTMLParser):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.ids = set()
        self.references = []
        self.tags = set()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        require(tag in TAGS and values.keys() <= ATTRS and len(attrs) == len(values),
                "unapproved element or attribute")
        self.tags.add(tag)
        if "id" in values:
            require(values["id"] and values["id"] not in self.ids, "missing or duplicate identifier")
            self.ids.add(values["id"])
        for attr in ("href", "src"):
            if attr in values:
                require((attr == "href" and tag in ("a", "link")) or (attr == "src" and tag == "img"),
                        "unexpected reference")
                self.add_reference(values[attr])
        if "http-equiv" in values:
            kind = (values["http-equiv"] or "").lower()
            require(tag == "meta" and kind in ("refresh", "content-security-policy"), "unexpected metadata")
            if kind == "refresh":
                require(self.name == "index.html" and values.get("content") == "0; url=support/",
                        "unexpected redirect")
                self.add_reference("support/")

    def add_reference(self, target):
        require(target and not re.search(r"[\s\\%?]", target) and not target.startswith("//"),
                "unapproved link format")
        if self.name.endswith("nextgen/index.html"):
            require(target.startswith("#"), "report must be self-contained")
        if target in EXTERNAL:
            return
        dest = urlsplit(urljoin(ORIGIN + route(self.name), target))
        require(dest.scheme == "https" and dest.netloc == DOMAIN and not dest.query,
                "destination outside the public site")
        self.references.append((dest.path, dest.fragment))


def validate(files):
    require(set(files) == set(SITE), "unexpected or missing public file")
    require(files["CNAME"].strip() == DOMAIN.encode(), "unexpected Pages domain")
    require(hashlib.sha256(files["assets/icon.png"]).hexdigest() == ICON_SHA256,
            "icon changed, review file and metadata")
    check_text(files["assets/site.css"])
    anchors = {route(name): set() for name in SITE if name != "CNAME"}
    pages = []
    for name in PAGES:
        try:
            page = Page(name)
            page.feed(check_text(files[name]))
            page.close()
            require({"html", "head", "title", "body"} <= page.tags, "incomplete page")
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from None
        anchors[route(name)] = page.ids
        pages.append(page)
    for page in pages:
        for path, anchor in page.references:
            require(path in anchors and (not anchor or anchor in anchors[path]),
                    f"{page.name}: missing page, resource or fragment")


def load(root, staged=False):
    listing = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=root)
    files = {}
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.decode().split("\t", 1)
        mode, _, stage = meta.split()
        require(mode in ("100644", "100755") and stage == "0", "unsupported Git entry")
        if name in MAINTENANCE:
            continue
        require(name in SITE, "unapproved tracked file, review git status locally")
        if staged:
            files[name] = subprocess.check_output(["git", "show", ":" + name], cwd=root)
        else:
            source = root / name
            require(source.resolve() == root.resolve() / name, "symbolic link in site path")
            info = source.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unsupported linked file")
            files[name] = source.read_bytes()
    validate(files)
    return files


def build(files, target):
    validate(files)
    target.mkdir()  # A pre-existing directory might contain files left by another build.
    for name, raw in files.items():
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)


def fetch(path, redirect=False):
    # No redirect following or insecure certificate overrides. Paths come only from SITE.
    url = ("http://" + DOMAIN if redirect else ORIGIN) + path
    args = ["curl", "-q", "--silent", "--fail", "--max-time", "12", "--header", "Cache-Control: no-cache"]
    if redirect:
        args += ["--output", "/dev/null", "--write-out", "%{http_code} %{redirect_url}"]
    else:
        args += ["--proto", "=https", "--write-out", "\n%{http_code}"]
    return subprocess.check_output([*args, url])


def verify(files, attempts=8):
    pending = {route(name): files[name] for name in SITE if name != "CNAME"}
    redirect_ok = False
    for attempt in range(attempts):
        if attempt:
            time.sleep(15)
        if not redirect_ok:
            try:
                redirect_ok = fetch("/", True) in {
                    f"{code} {ORIGIN}/".encode() for code in (301, 308)
                }
            except subprocess.CalledProcessError:
                pass
        for path in list(pending):
            try:
                if fetch(path) == pending[path] + b"\n200":
                    del pending[path]
                    print("HTTPS 200, exact content:", path, flush=True)
            except subprocess.CalledProcessError:
                pass
        if redirect_ok and not pending:
            print("HTTP redirects to the HTTPS custom domain.")
            return
        print("Awaiting the correct deployment. Remaining paths:", list(pending), flush=True)
    require(redirect_ok, "HTTP must redirect to HTTPS on the original domain")
    require(not pending, "site unavailable or content differs from this commit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "staged", "build", "verify"])
    command = parser.parse_args().command
    root = Path(__file__).resolve().parents[2]
    files = load(root, staged=command == "staged")
    print(f"Checked {len(files)} public files including {len(PAGES)} pages.")
    if command == "build":
        build(files, root / "_site")
    elif command == "verify":
        verify(files)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else "Cannot read or prepare site files.")
