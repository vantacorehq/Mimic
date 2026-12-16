from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from re import compile as compile_pattern
from sys import stderr
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
MARKDOWN_IMAGE = compile_pattern(r"!\[[^\]]*\]\(([^)]+)\)")


class ImageSources(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.sources: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "img":
            return
        for key, value in attrs:
            if key.lower() == "src" and value:
                self.sources.append(value)


def local_path(source: str) -> Path | None:
    value = source.strip().strip("<>")
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or value.startswith(("data:", "#")):
        return None
    path = unquote(parsed.path)
    if not path:
        return None
    return (ROOT / path.lstrip("/")).resolve()


def validate() -> int:
    markdown = README.read_text(encoding="utf-8")
    parser = ImageSources()
    parser.feed(markdown)
    sources = parser.sources + MARKDOWN_IMAGE.findall(markdown)
    failures: list[str] = []
    checked = 0

    for source in sources:
        target = local_path(source)
        if target is None:
            continue
        checked += 1
        if ROOT not in target.parents and target != ROOT:
            failures.append(f"{source}: path escapes repository")
        elif not target.is_file():
            failures.append(f"{source}: file does not exist")

    if failures:
        for failure in failures:
            print(f"README asset error: {failure}", file=stderr)
        return 1

    print(f"README assets: {checked} local image reference(s) verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(validate())
