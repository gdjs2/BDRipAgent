"""Offline publication checks. Findings show locations, never matched values.

Not a comprehensive secret scanner: ignored runtime data, images, Git history,
semantic confidentiality and external link availability require separate review.
MkDocs --strict additionally validates rendered site links and anchors.
"""

import argparse
import re
import shlex
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "docs/site"
PATTERNS = {
    "private key": r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----",
    "provider token": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|sk-(?:proj-)?[A-Za-z0-9_-]{32,})",
    "personal home path": r"/(?:home|Users)/[A-Za-z0-9_.-]+/",
    "private network address": r"\b(?:10\.(?:\d{1,3}\.){2}\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b",
    "local job identifier": r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b",
    "credential in URL": r"https?://[^\s/<>`]+:[^\s/<>`]+@",
    "credential query value": r"[?&](?:passkey|api_key|authkey|token)=[A-Za-z0-9_-]{20,}",
}
LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^\s)]+)(?:\s+[^)]+)?\)")
REFERENCE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]+>|\S+)", re.M)


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in {"href", "src"} and value:
                self.targets.append((self.getpos()[0], value))


def without_fences(text):
    """Retain line numbers while excluding fenced code from link extraction."""
    result, fence = [], None
    for line in text.splitlines():
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            value = marker[1]
            if fence is None:
                fence = value
            elif value[0] == fence[0] and len(value) >= len(fence):
                fence = None
            result.append("")
        else:
            result.append(line if fence is None else "")
    return "\n".join(result)


def env_credentials():
    path = ROOT / ".env"
    result = []
    for line in path.read_text().splitlines() if path.is_file() else []:
        match = re.match(r"\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=(.*)", line)
        if not match or not re.search(r"TOKEN|PASSWORD|COOKIE|SECRET|KEY", match[1]):
            continue
        try:
            values = shlex.split(match[2], comments=True)
        except ValueError:
            continue
        if len(values) == 1 and len(values[0]) >= 12 and not values[0].startswith("replace-with-"):
            result.append(values[0])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare-env", action="store_true", help="Privately compare local credential values")
    args = parser.parse_args()
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT, check=True, capture_output=True,
    )
    docs = sorted({ROOT / name.decode() for name in result.stdout.split(b"\0") if name})
    docs = [p for p in docs if p.is_file() and p.suffix.lower() in {".md", ".html", ".svg"}]
    credentials = env_credentials() if args.compare_env else []
    errors = []
    for path in docs:
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(ROOT)
        for number, line in enumerate(text.splitlines(), 1):
            for category, pattern in PATTERNS.items():
                if re.search(pattern, line, re.I):
                    errors.append(f"{relative}:{number}: review {category} (value withheld)")
            if any(value in line for value in credentials):
                errors.append(f"{relative}:{number}: local credential match (value withheld)")
        if path.suffix.lower() == ".svg":
            continue
        content = without_fences(text)
        targets = [(content[:m.start()].count("\n") + 1, m[1])
                   for pattern in (LINK, REFERENCE) for m in pattern.finditer(content)] if path.suffix == ".md" else []
        html = Links()
        html.feed(content)
        for number, target in targets + html.targets:
            parts = urlsplit(target.strip("<>"))
            # Exclude external links, anchors and root-relative app mockup routes.
            if parts.scheme or parts.netloc or not parts.path or parts.path.startswith(("/", "{", "$")):
                continue
            if not (path.parent / unquote(parts.path)).resolve().exists():
                errors.append(f"{relative}:{number}: missing local link target (value withheld)")
    english = {p.relative_to(SITE / "en") for p in (SITE / "en").rglob("*.md")}
    chinese = {p.relative_to(SITE / "zh") for p in (SITE / "zh").rglob("*.md")}
    for missing in sorted(english ^ chinese):
        errors.append(f"docs/site: missing language counterpart for {missing}")
    if errors:
        print("\n".join(sorted(set(errors))))
        print(f"Documentation checks failed: {len(set(errors))} finding(s).")
        return 1
    print(f"Documentation checks passed: {len(docs)} text documents, {len(english)} bilingual page pairs.")
    if args.compare_env:
        print("Local credential comparison completed; no values printed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
