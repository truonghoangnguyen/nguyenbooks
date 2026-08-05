#!/usr/bin/env python3
"""Convert a saved Chrome MHTML page to Markdown and extract its images.

Usage:
    python mhtml_to_markdown.py /path/to/page.mhtml

By default this writes the converted Markdown in an ``out`` directory and
puts image assets in an ``images`` directory next to the Markdown file.

Dependencies:
    pip install beautifulsoup4 markdownify
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import mimetypes
import os
import re
from email import policy
from email.message import Message
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup
from markdownify import markdownify


def normalize_reference(value: str | None) -> str:
    """Normalize a MIME URL or Content-ID for reliable lookup."""

    if not value:
        return ""
    value = value.strip()
    if value.startswith("<") and value.endswith(">"):
        value = value[1:-1]
    return value


def safe_filename(name: str) -> str:
    """Make a basename safe to use inside the output images directory."""

    name = unquote(name).strip()
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name)
    return name.strip(".-") or "image"


def unique_filename(name: str, data: bytes, used: set[str]) -> str:
    """Avoid collisions after flattening remote image paths into one folder."""

    candidate = safe_filename(name)
    if candidate.lower() not in used:
        used.add(candidate.lower())
        return candidate

    path = Path(candidate)
    digest = hashlib.sha1(data).hexdigest()[:8]
    candidate = f"{path.stem}-{digest}{path.suffix}"
    used.add(candidate.lower())
    return candidate


def decode_html_part(part: Message) -> tuple[str, str]:
    """Decode the HTML using the charset declared by the MIME part."""

    data = part.get_payload(decode=True) or b""
    charset = part.get_content_charset() or "utf-8"
    try:
        return data.decode(charset), part.get("Content-Location", "")
    except (LookupError, UnicodeDecodeError):
        return data.decode("utf-8", errors="replace"), part.get("Content-Location", "")


def extract_images(
    message: Message,
    images_dir: Path,
) -> tuple[dict[str, str], int]:
    """Save every image MIME part and return URL/CID -> filename mappings."""

    images_dir.mkdir(parents=True, exist_ok=True)
    references: dict[str, str] = {}
    used_names: set[str] = set()

    for index, part in enumerate(message.walk()):
        if part.get_content_maintype() != "image":
            continue

        data = part.get_payload(decode=True) or b""
        location = normalize_reference(part.get("Content-Location"))
        content_id = normalize_reference(part.get("Content-ID"))

        if location:
            original_name = Path(urlparse(location).path).name
        else:
            original_name = ""
        if not original_name:
            original_name = f"image-{index}"

        # Chrome sometimes stores plain SVG XML with a .svgz URL. If it is
        # actually gzip-compressed, decompress it too so Markdown viewers can
        # display it as a normal SVG file.
        suffix = Path(original_name).suffix.lower()
        if suffix == ".svgz":
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            original_name = f"{Path(original_name).stem}.svg"

        if not Path(original_name).suffix:
            guessed = mimetypes.guess_extension(part.get_content_type())
            original_name += guessed or ".bin"

        filename = unique_filename(original_name, data, used_names)
        (images_dir / filename).write_bytes(data)

        keys = {location, content_id}
        if location:
            keys.add(urljoin("https://placeholder.invalid/", location))
        if content_id:
            keys.add(f"cid:{content_id}")
        for key in keys:
            if key:
                references[key] = filename

    return references, len(used_names)


def find_asset(src: str, base_url: str, references: dict[str, str]) -> str | None:
    """Find the extracted filename corresponding to an HTML image source."""

    candidates = [src, normalize_reference(src)]
    if src.startswith("cid:"):
        candidates.append(normalize_reference(src[4:]))
    if base_url:
        candidates.append(urljoin(base_url, src))

    for candidate in candidates:
        if candidate in references:
            return references[candidate]
    return None


def extract_chapter_title(html: str) -> str:
    """Extract the Markdown title from the source chapter heading."""

    soup = BeautifulSoup(html, "html.parser")
    heading = soup.select_one("h2.chapter-title")
    if heading is None:
        raise ValueError("No h2.chapter-title found in the HTML part")

    # The chapter number is useful in the Markdown title. Photo links and
    # footnote markers are presentation details, not part of the title.
    for node in heading.select("a, sup"):
        node.decompose()

    title = heading.get_text(" ", strip=True)
    if not title:
        raise ValueError("The h2.chapter-title element is empty")
    return title


def prepare_document(
    html: str,
    base_url: str,
    references: dict[str, str],
    image_link_prefix: str,
) -> BeautifulSoup:
    """Keep the article body, remove page chrome, and make images local."""

    soup = BeautifulSoup(html, "html.parser")
    root = (
        soup.select_one("#Ch1")
        or soup.select_one("article, main, .document")
        or soup.body
        or soup
    )

    # These are browser controls, hidden popups, scripts, or duplicate page
    # chrome—not part of the chapter text.
    for node in root.select(
        ".floating-menu, .nodisplay, .jswarning, script, style, "
        "noscript, template, h2.chapter-title"
    ):
        node.decompose()

    # The summary is stored in a concealed popup by this site, but it is real
    # chapter content. Other concealed elements are navigation or controls.
    for node in root.select(".concealed"):
        if node.get("id") != "popupsumdiv":
            node.decompose()

    # The chapter title is handled separately. Keep section names, but drop the
    # source's 1–1 / 1–2 numbering prefix.
    for node in root.select("h3.section-title span.tag"):
        node.decompose()
    for node in root.select("h3.section-title"):
        node.name = "h2"

    # MathJax embeds a visible rendering and a second screen-reader rendering.
    # Keeping both makes plain-text Markdown duplicate exponents and symbols.
    for node in root.select(".MJX_Assistive_MathML, .MathJax_Preview"):
        node.decompose()

    for image in root.find_all("img"):
        src = image.get("src", "")
        filename = find_asset(src, base_url, references)
        if filename:
            image["src"] = f"{image_link_prefix}/{filename}"
        image.attrs.pop("srcset", None)

    return root


def clean_markdown(text: str) -> str:
    """Normalize whitespace without changing the article's wording."""

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def convert(
    input_path: Path,
    output_path: Path,
    images_dir: Path,
    title: str | None,
) -> tuple[Path, Path, int]:
    """Convert one MHTML file and return output paths plus image count."""

    message = BytesParser(policy=policy.default).parsebytes(input_path.read_bytes())
    html_part = next(
        (part for part in message.walk() if part.get_content_type() == "text/html"),
        None,
    )
    if html_part is None:
        raise ValueError(f"No text/html part found in {input_path}")

    html, base_url = decode_html_part(html_part)
    title = title.strip() if title else extract_chapter_title(html)
    references, image_count = extract_images(message, images_dir)

    image_link_prefix = Path(
        os.path.relpath(images_dir, output_path.parent)
    ).as_posix()
    root = prepare_document(html, base_url, references, image_link_prefix)

    body = clean_markdown(
        markdownify(str(root), heading_style="ATX", bullets="-")
    )
    output = f"# {title.strip()}\n\n{body}\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(output, encoding="utf-8")
    return output_path, images_dir, image_count


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Convert a Chrome-saved .mhtml page to Markdown and extract images."
    )
    parser.add_argument("input", type=Path, help="Input .mhtml file")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Output Markdown path (default: ./out/<input name>.md)",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        help="Image directory (default: images next to the Markdown file)",
    )
    parser.add_argument(
        "--title",
        help="Markdown H1 text (default: extracted from h2.chapter-title)",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    input_path = args.input.expanduser().resolve()
    output_path = (
        args.output.expanduser()
        if args.output
        else Path("out") / input_path.with_suffix(".md").name
    )
    if not output_path.is_absolute():
        output_path = (Path.cwd() / output_path).resolve()
    images_dir = args.images_dir or output_path.parent / "images"
    if not images_dir.is_absolute():
        images_dir = (Path.cwd() / images_dir).resolve()

    output, images, image_count = convert(
        input_path=input_path,
        output_path=output_path,
        images_dir=images_dir,
        title=args.title,
    )
    print(f"Markdown: {output}")
    print(f"Images:   {images} ({image_count} assets)")


if __name__ == "__main__":
    main()
# cd /Users/ng/projects/nguyenbooks; for file in docsource/feyman/src/*.mhtml; do python3 docsource/feyman/mhtml_to_markdown.py "$file" || exit 1; done