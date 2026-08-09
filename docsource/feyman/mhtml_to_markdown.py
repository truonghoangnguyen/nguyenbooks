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

from bs4 import BeautifulSoup, NavigableString, Tag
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

def read_input(input_path: Path) -> tuple[str, str]:
    """
    Read either a Chrome .mhtml file or a plain .html file.
    Returns (html, base_url).
    """

    suffix = input_path.suffix.lower()

    # Plain HTML
    if suffix in {".html", ".htm"}:
        html = input_path.read_text(encoding="utf-8", errors="replace")
        return html, ""

    # MHTML
    message = BytesParser(policy=policy.default).parsebytes(
        input_path.read_bytes()
    )

    html_part = next(
        (
            part
            for part in message.walk()
            if part.get_content_type() == "text/html"
        ),
        None,
    )

    if html_part is None:
        raise ValueError(f"No text/html part found in {input_path}")

    return decode_html_part(html_part)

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


# ---------------------------------------------------------------------------
# MathJax formula recovery
#
# Chrome saves MathJax's *rendered* output: a deeply nested pile of
# absolutely-positioned <span> elements meant purely for on-screen display.
# Feeding that straight through markdownify produces flattened, meaningless
# text (numerators, denominators, and stacked labels all run together with
# no structure). Instead we recover the real formula for each MathJax
# element, in order of preference:
#
#   1. The original TeX source, which MathJax leaves behind in a sibling
#      <script type="math/tex...​"> tag (present for MathJax v2's HTML-CSS
#      output, which is what these classes indicate).
#   2. A TeX <annotation> embedded in the formula's accessibility MathML,
#      if the page happened to include one.
#   3. Our own MathML -> LaTeX conversion of that accessibility MathML.
#
# The chosen LaTeX is stashed behind a plain alphanumeric placeholder token
# (no Markdown-significant characters) that is swapped into the tree in
# place of the whole rendered blob. markdownify then can't mangle it, and
# once we have the final Markdown text we substitute the real LaTeX back
# in, wrapped as "$$...$$" (display) or "$...$" (inline) for a standard
# KaTeX/MathJax Markdown renderer.
# ---------------------------------------------------------------------------

_KNOWN_FUNCTIONS = {
    "sin", "cos", "tan", "cot", "sec", "csc",
    "sinh", "cosh", "tanh",
    "log", "ln", "exp", "min", "max", "det", "dim",
    "gcd", "lim", "sup", "inf", "mod", "arg",
}

_MATH_SYMBOL_MAP = {
    "\u2212": "-",  # minus sign
    "\u00d7": r"\times",
    "\u22c5": r"\cdot",
    "\u2264": r"\le",
    "\u2265": r"\ge",
    "\u2260": r"\neq",
    "\u2248": r"\approx",
    "\u221e": r"\infty",
    "\u2192": r"\to",
    "\u21d2": r"\Rightarrow",
    "\u21d4": r"\Leftrightarrow",
    "\u2208": r"\in",
    "\u2209": r"\notin",
    "\u2211": r"\sum",
    "\u220f": r"\prod",
    "\u222b": r"\int",
    "\u2202": r"\partial",
    "\u2207": r"\nabla",
    "\u00b1": r"\pm",
    "\u2113": r"\ell",
    "\u2026": r"\ldots",
    "\u22ef": r"\cdots",
    "\u2032": "'",
    "\u00b0": r"^\circ",
    "\u2223": r"\mid",
    "\u2225": r"\parallel",
}

_TEXT_ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "%": r"\%",
    "#": r"\#",
    "&": r"\&",
    "_": r"\_",
    "^": r"\textasciicircum{}",
    "~": r"\textasciitilde{}",
}


def convert_math_symbols(text: str) -> str:
    """Render raw MathML text (an <mo>/<mn>/short <mi>) as math-mode LaTeX."""

    text = text.replace("\xa0", " ")
    out = []
    for ch in text:
        if ch in _MATH_SYMBOL_MAP:
            out.append(_MATH_SYMBOL_MAP[ch])
        elif ch in "%#&":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def escape_latex_text(text: str) -> str:
    """Escape prose text so it is safe inside a LaTeX \\text{...} block."""

    text = text.replace("\xa0", " ")
    return "".join(_TEXT_ESCAPES.get(ch, ch) for ch in text)


def _children(node: Tag) -> list[Tag]:
    return [c for c in node.find_all(True, recursive=False)]


def convert_mtable(table: Tag) -> tuple[str, str | None]:
    """Turn an <mtable> into an "aligned" block, preserving row labels."""

    rows_tags = table.find_all(["mtr", "mlabeledtr"], recursive=False)
    label: str | None = None
    anchor_id: str | None = None

    def make_anchor(label: str) -> str:
        return (
            "eq-"
            + label.lower()
                   .replace(" ", "-")
                   .replace(".", "-")
                   .replace(":", "-")
        )

    if len(rows_tags) == 1:
        row = rows_tags[0]
        cells = row.find_all("mtd", recursive=False)

        if row.name == "mlabeledtr" and cells:
            label_cell, *cells = cells
            text = label_cell.get_text(strip=True)

            if text:
                label = text.strip("() ")
                anchor_id = make_anchor(label)

        if len(cells) == 1:
            inner = mathml_to_latex(cells[0]).strip()

            if label:
                inner += f" \\tag{{{label}}}"

            return inner, anchor_id

    rows: list[str] = []

    for row in rows_tags:
        cells = row.find_all("mtd", recursive=False)

        if row.name == "mlabeledtr" and cells:
            label_cell, *cells = cells
            text = label_cell.get_text(strip=True)

            if text:
                label = text.strip("() ")
                anchor_id = make_anchor(label)

        rows.append(" & ".join(mathml_to_latex(cell) for cell in cells))

    is_nested = any(
        isinstance(p, Tag) and p.name.lower() == "mrow"
        for p in table.parents
    )

    if is_nested:
        latex = "\\begin{array}{c}\n" + " \\\\\n".join(rows) + "\n\\end{array}"
    else:
        latex = "\\begin{aligned}\n" + " \\\\\n".join(rows) + "\n\\end{aligned}"

    if label:
        latex += f" \\tag{{{label}}}"

    return latex, anchor_id


def mathml_to_latex(node: Tag | NavigableString) -> str:
    """Recursively convert a parsed MathML tree into a LaTeX string."""

    if isinstance(node, NavigableString):
        return convert_math_symbols(str(node))
    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()

    if name in ("math", "mstyle", "mpadded"):
        return "".join(mathml_to_latex(c) for c in node.children)

    if name == "mrow":
        children = _children(node)

        if len(children) >= 3:
            first = children[0]
            last = children[-1]

            if first.name == "mo" and last.name == "mo":
                left = first.get_text(strip=True)
                right = last.get_text(strip=True)

                pairs = {
                    "(": ")",
                    "[": "]",
                    "{": "}",
                    "|": "|",
                    "‖": "‖",
                }

                if pairs.get(left) == right:
                    body = "".join(
                        mathml_to_latex(c)
                        for c in children[1:-1]
                    )

                    stretchy = (
                        first.get("stretchy", "true") != "false"
                        and
                        last.get("stretchy", "true") != "false"
                    )

                    if stretchy:
                        return f"\\left{left}{body}\\right{right}"
                    else:
                        return f"{left}{body}{right}"

        return "".join(mathml_to_latex(c) for c in node.children)

###
    if name == "semantics":
        tex = node.find("annotation", attrs={"encoding": "application/x-tex"})
        if tex and tex.get_text(strip=True):
            return tex.get_text().strip()
        first = node.find(True, recursive=False)
        return mathml_to_latex(first) if first else ""

    if name in ("annotation", "annotation-xml"):
        return ""

    if name == "mi":
        text = node.get_text()
        if len(text) > 1 and text.strip().lower() in _KNOWN_FUNCTIONS:
            return "\\" + text.strip().lower()
        if len(text) > 1:
            return "\\mathrm{" + escape_latex_text(text) + "}"
        return convert_math_symbols(text)

    if name in ("mn", "mo"):
        return convert_math_symbols(node.get_text())

    if name == "mtext":
        return "\\text{" + escape_latex_text(node.get_text()) + "}"

    if name == "mspace":
        return " "

    if name == "mfrac":
        cells = _children(node)
        if len(cells) >= 2:
            return f"\\frac{{{mathml_to_latex(cells[0])}}}{{{mathml_to_latex(cells[1])}}}"

    if name == "msup":
        cells = _children(node)
        if len(cells) >= 2:
            return f"{{{mathml_to_latex(cells[0])}}}^{{{mathml_to_latex(cells[1])}}}"

    if name == "msub":
        cells = _children(node)
        if len(cells) >= 2:
            return f"{{{mathml_to_latex(cells[0])}}}_{{{mathml_to_latex(cells[1])}}}"

    if name == "msubsup":
        cells = _children(node)
        if len(cells) >= 3:
            return (
                f"{{{mathml_to_latex(cells[0])}}}_{{{mathml_to_latex(cells[1])}}}"
                f"^{{{mathml_to_latex(cells[2])}}}"
            )

    if name == "munder":
        cells = _children(node)
        if len(cells) >= 2:
            return f"\\underset{{{mathml_to_latex(cells[1])}}}{{{mathml_to_latex(cells[0])}}}"

    if name == "mover":
        cells = _children(node)
        if len(cells) >= 2:
            return f"\\overset{{{mathml_to_latex(cells[1])}}}{{{mathml_to_latex(cells[0])}}}"

    if name == "munderover":
        cells = _children(node)
        if len(cells) >= 3:
            base, under, over = cells
            return (
                f"\\overset{{{mathml_to_latex(over)}}}"
                f"{{\\underset{{{mathml_to_latex(under)}}}{{{mathml_to_latex(base)}}}}}"
            )

    if name == "msqrt":
        return "\\sqrt{" + "".join(mathml_to_latex(c) for c in node.children) + "}"

    if name == "mroot":
        cells = _children(node)
        if len(cells) >= 2:
            return f"\\sqrt[{mathml_to_latex(cells[1])}]{{{mathml_to_latex(cells[0])}}}"

    if name == "mfenced":
        open_ch = node.get("open", "(") or "."
        close_ch = node.get("close", ")") or "."
        seps = node.get("separators", ",")
        sep_char = seps[0] if seps else ","
        parts = [mathml_to_latex(c) for c in _children(node)]
        return f"\\left{open_ch} " + f" {sep_char} ".join(parts) + f" \\right{close_ch}"

    # if name == "mtable":
    #     return convert_mtable(node)

    if name == "mtable":
        latex, _ = convert_mtable(node)
        return latex

    if name == "mphantom":
        return "\\phantom{" + "".join(mathml_to_latex(c) for c in node.children) + "}"

    if name == "menclose":
        inner = "".join(mathml_to_latex(c) for c in node.children)
        return "\\boxed{" + inner + "}" if "box" in node.get("notation", "") else inner

    if name == "merror":
        return ""

    # Unknown/unsupported element: recurse into children rather than drop
    # the content entirely, and as a safety net for the sup/sub/frac/etc.
    # branches above when they didn't have the expected child count.
    return "".join(mathml_to_latex(c) for c in node.children)


def find_tex_script(frame: Tag) -> str | None:
    """Recover the original TeX MathJax left in a sibling <script> tag."""

    frame_id = frame.get("id", "")
    if not frame_id.endswith("-Frame"):
        return None

    script = frame.find_previous("script", id=frame_id[: -len("-Frame")])
    if script is None:
        return None
    if not (script.get("type") or "").startswith("math/tex"):
        return None

    text = script.get_text().strip()
    return text or None


def _has_class(node: object, class_name: str) -> bool:
    return isinstance(node, Tag) and class_name in (node.get("class") or [])


def extract_math(root: Tag) -> dict[str, str]:
    """Replace every rendered MathJax formula with a Markdown-safe placeholder.

    Returns a mapping of placeholder token -> the LaTeX text (already
    wrapped in "$$...$$" or "$...$") that should be substituted back into
    the Markdown output after conversion.
    """

    placeholders: dict[str, str] = {}

    for index, frame in enumerate(root.select("span.MathJax")):
        wrapper: Tag = frame.parent if _has_class(frame.parent, "MathJax_Display") else frame
        math_tag = frame.select_one(".MJX_Assistive_MathML math") or frame.find("math")

        latex = find_tex_script(frame)
        anchor_id = None

        if latex is None and math_tag is not None:
            latex = mathml_to_latex(math_tag).strip()
            anchor_id = None

            if math_tag is not None:
                mtable = math_tag.find("mtable")
                if mtable is not None:
                    _, anchor_id = convert_mtable(mtable)

            latex = latex.strip()
        if not latex:
            # Nothing recoverable; leave the original (messy) markup alone
            # rather than silently dropping the formula.
            continue

        is_display = wrapper is not frame or (
            math_tag is not None and math_tag.get("display") == "block"
        )

        placeholder = f"MATHJAXPLACEHOLDER{index:04d}X"
        if is_display:
            if anchor_id:
                placeholders[placeholder] = (
                    f'\n\n<div id="{anchor_id}">\n\n'
                    f'$$\n{latex}\n$$\n\n'
                    f'</div>\n\n'
                )
            else:
                placeholders[placeholder] = (
                    f"\n\n$$\n{latex}\n$$\n\n"
                )
        else:
            placeholders[placeholder] = f"${latex}$"
        wrapper.replace_with(placeholder)

    return placeholders


def prepare_document(
    html: str,
    base_url: str,
    references: dict[str, str],
    image_link_prefix: str,
) -> tuple[Tag, dict[str, str]]:
    """Keep the article body, remove page chrome, and make images local."""

    soup = BeautifulSoup(html, "html.parser")
    root = (
        soup.select_one("#Ch1")
        or soup.select_one("article, main, .document")
        or soup.body
        or soup
    )

    # Recover real formulas before any of the markup below gets stripped or
    # flattened into meaningless text (this must run first: it needs the
    # math/tex <script> tags that the next block deletes).
    math_placeholders = extract_math(root)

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

    # Rewrite equation links:
    # https://...#mjx-eqn-EqI41  ->  #eq-4-1
    for a in root.find_all("a", href=True):
        href = a["href"]

        m = re.search(r"#mjx-eqn-Eq([A-Za-z]?)(\d+)$", href)
        if not m:
            continue

        label = a.get_text(strip=True).strip("()")
        if not re.fullmatch(r"\d+(?:\.\d+)*", label):
            continue

        anchor = (
            "eq-"
            + label.lower()
                .replace(".", "-")
                .replace(":", "-")
                .replace(" ", "-")
        )

        a["href"] = f"#{anchor}"

    # Any MathJax markup extract_math() couldn't resolve a placeholder for
    # is left behind; its assistive/preview duplicates would otherwise make
    # plain-text Markdown repeat exponents and symbols.
    for node in root.select(".MJX_Assistive_MathML, .MathJax_Preview"):
        node.decompose()

    for image in root.find_all("img"):
        src = image.get("src", "")
        filename = find_asset(src, base_url, references)
        if filename:
            image["src"] = f"{image_link_prefix}/{filename}"
        image.attrs.pop("srcset", None)

    return root, math_placeholders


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
#######
    # message = BytesParser(policy=policy.default).parsebytes(input_path.read_bytes())
    # html_part = next(
    #     (part for part in message.walk() if part.get_content_type() == "text/html"),
    #     None,
    # )
    # if html_part is None:
    #     raise ValueError(f"No text/html part found in {input_path}")

    # html, base_url = decode_html_part(html_part)
    # title = title.strip() if title else extract_chapter_title(html)
    # references, image_count = extract_images(message, images_dir)
    html, base_url = read_input(input_path)

    title = title.strip() if title else extract_chapter_title(html)

    if input_path.suffix.lower() in {".mhtml", ".mht"}:
        message = BytesParser(policy=policy.default).parsebytes(
            input_path.read_bytes()
        )
        references, image_count = extract_images(message, images_dir)
    else:
        references = {}
        image_count = 0
#######
    image_link_prefix = Path(
        os.path.relpath(images_dir, output_path.parent)
    ).as_posix()
    root, math_placeholders = prepare_document(html, base_url, references, image_link_prefix)

    body = clean_markdown(
        markdownify(str(root), heading_style="ATX", bullets="-")
    )

    # Swap the real LaTeX back in now that Markdown conversion (and its
    # character-escaping) is done, so things like "_" and "\" in formulas
    # survive untouched.
    for placeholder, latex in math_placeholders.items():
        body = body.replace(placeholder, latex)
    if math_placeholders:
        body = clean_markdown(body)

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