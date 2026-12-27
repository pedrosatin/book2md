import posixpath
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from .errors import ConversionError
from .markdown import escape_text, quote_target, safe_url
from .output import prepare_output

MAX_ENTRY_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_ENTRIES = 10000
MAX_COMPRESSION_RATIO = 200


def validate_archive(archive: zipfile.ZipFile) -> None:
    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES or sum(item.file_size for item in entries) > MAX_ARCHIVE_BYTES:
        raise ConversionError("The EPUB exceeds the archive size or entry-count limit.")
    names = set()
    for item in entries:
        if item.filename in names:
            raise ConversionError("The EPUB contains duplicate archive entries.")
        names.add(item.filename)
        if (item.file_size > MAX_ENTRY_BYTES or
                item.file_size / max(1, item.compress_size) > MAX_COMPRESSION_RATIO):
            raise ConversionError("The EPUB contains an oversized or excessively compressed entry.")


def read_entry(archive: zipfile.ZipFile, name: str) -> bytes:
    """Bound decompression independently of the untrusted ZIP metadata."""
    data = bytearray()
    with archive.open(name) as entry:
        while block := entry.read(64 * 1024):
            if len(data) + len(block) > MAX_ENTRY_BYTES:
                raise ConversionError("The EPUB entry exceeds the decompression limit.")
            data.extend(block)
    return bytes(data)


def read_metadata(archive: zipfile.ZipFile, name: str) -> ET.Element:
    data = read_entry(archive, name)
    if len(data) > 2 * 1024 * 1024:
        raise ConversionError("The EPUB metadata exceeds the XML size limit.")
    # ASCII markup in UTF-16/32 contains NUL bytes between characters.
    markup = data.replace(b"\x00", b"").upper()
    if b"<!DOCTYPE" in markup or b"<!ENTITY" in markup:
        raise ConversionError("The EPUB metadata exceeds the limit or declares XML entities.")
    return ET.fromstring(data)


class XHTMLToMarkdown(HTMLParser):
    block_tags = {"p", "div", "section", "article", "figure", "figcaption", "dl", "dt", "dd"}
    skip_tags = {"head", "style", "script", "title", "svg"}

    def __init__(self, source_path: str, file_map: dict[str, str], image_map: dict[str, str]):
        super().__init__(convert_charrefs=True)
        self.source_path = source_path
        self.file_map = file_map
        self.image_map = image_map
        self.output: list[str] = []
        self.skip_depth = 0
        self.pre_depth = 0
        self.code_depth = 0
        self.list_depth = 0
        self.pending_link = ""

    def write(self, text: str) -> None:
        self.output.append(text)

    def close_code(self) -> None:
        """End an inline code span that the book left open, so escaping resumes."""
        if self.code_depth:
            self.write("`")
            self.code_depth = 0

    def blank(self) -> None:
        self.close_code()
        if not self.output or not self.output[-1].endswith("\n\n"):
            self.write("\n\n")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag in self.skip_tags:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return

        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.blank()
            self.write("#" * int(tag[1]) + " ")
        elif tag in self.block_tags:
            self.blank()
        elif tag == "br":
            self.write("\n")
        elif tag in {"strong", "b"}:
            self.write("**")
        elif tag in {"em", "i"}:
            self.write("*")
        elif tag == "code" and not self.pre_depth:
            self.code_depth += 1
            self.write("`")
        elif tag == "pre":
            self.blank()
            self.write("```\n")
            self.pre_depth += 1
        elif tag in {"ul", "ol"}:
            self.blank()
            self.list_depth += 1
        elif tag == "li":
            self.blank()
            self.write("  " * max(0, self.list_depth - 1) + "- ")
        elif tag == "blockquote":
            self.blank()
            self.write("> ")
        elif tag == "a":
            href = attributes.get("href")
            target = self.rewrite_link(href) if href else None
            if target is not None:
                self.write("[")
                self.pending_link = f"]({target})"
        elif tag == "img":
            source = attributes.get("src")
            if source:
                target = posixpath.normpath(
                    posixpath.join(posixpath.dirname(self.source_path), source)
                )
                alt = re.sub(r"\s+", " ", attributes.get("alt", "") or "")
                if target not in self.image_map:
                    target = posixpath.normpath(
                        posixpath.join(posixpath.dirname(self.source_path), unquote(source))
                    )
                if target in self.image_map:
                    self.write(f"![{escape_text(alt)}]({quote_target(self.image_map[target])})")
                else:
                    # Remote, data: and unmapped images are never emitted; keep the alt text.
                    self.write(escape_text(alt))
        elif tag == "hr":
            self.blank()
            self.write("---\n\n")

    def rewrite_link(self, href: str) -> str | None:
        safe = safe_url(href)
        if safe is None:
            return None
        if href.startswith(("http://", "https://", "mailto:")):
            return safe
        target, separator, fragment = href.partition("#")
        base = posixpath.dirname(self.source_path)
        resolved = self.source_path if not target else posixpath.normpath(posixpath.join(base, target))
        rewritten = self.file_map.get(resolved)
        if rewritten is None and target:
            decoded = posixpath.normpath(posixpath.join(base, unquote(target)))
            rewritten = self.file_map.get(decoded)
        if rewritten is None:
            rewritten = target
        result = f"{rewritten}{separator}{fragment}" if separator else rewritten
        return quote_target(result)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.skip_tags:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return

        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} | self.block_tags | {"li", "blockquote"}:
            self.blank()
        elif tag in {"strong", "b"}:
            self.write("**")
        elif tag in {"em", "i"}:
            self.write("*")
        elif tag == "code" and not self.pre_depth:
            if self.code_depth:
                self.code_depth -= 1
                self.write("`")
        elif tag == "pre":
            self.write("\n```\n\n")
            self.pre_depth = max(0, self.pre_depth - 1)
        elif tag in {"ul", "ol"}:
            self.list_depth = max(0, self.list_depth - 1)
            self.blank()
        elif tag == "a":
            self.write(self.pending_link)
            self.pending_link = ""

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if self.pre_depth:
            self.write(data.replace("```", "``\u200b`"))
        elif self.code_depth:
            self.write(re.sub(r"\s+", " ", data).replace("`", "'"))
        else:
            self.write(escape_text(re.sub(r"\s+", " ", data)))

    def markdown(self) -> str:
        self.close_code()
        if self.pre_depth:
            self.write("\n```\n")
            self.pre_depth = 0
        text = "".join(self.output)
        # A regex for trailing blanks backtracks quadratically on long space runs.
        text = "\n".join(line.rstrip(" \t") for line in text.split("\n"))
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip() + "\n"


def convert_epub(source: Path, output: Path) -> None:
    try:
        convert_archive(source, output)
    except RuntimeError as error:
        # zipfile raises RuntimeError for encrypted entries and NotImplementedError
        # (a subclass) for unsupported compression methods.
        raise ConversionError(f"The EPUB could not be read: {error}") from error


def convert_archive(source: Path, output: Path) -> None:
    try:
        archive = zipfile.ZipFile(source)
    except zipfile.BadZipFile as error:
        raise ConversionError(f"{source.name} is not a valid EPUB archive.") from error

    with archive:
        validate_archive(archive)
        try:
            container = read_metadata(archive, "META-INF/container.xml")
            rootfile = next(
                element.attrib["full-path"]
                for element in container.iter()
                if element.tag.endswith("rootfile")
            )
            package = read_metadata(archive, rootfile)
        except (KeyError, ET.ParseError, StopIteration) as error:
            raise ConversionError("The EPUB package metadata is missing or malformed.") from error

        ns = {
            "opf": "http://www.idpf.org/2007/opf",
            "dc": "http://purl.org/dc/elements/1.1/",
        }
        title = package.findtext("opf:metadata/dc:title", namespaces=ns) or source.stem
        creator = package.findtext("opf:metadata/dc:creator", namespaces=ns)
        try:
            manifest = {
                item.attrib["id"]: item.attrib
                for item in package.findall("opf:manifest/opf:item", ns)
            }
            opf_dir = posixpath.dirname(rootfile)
            names = set(archive.namelist())
            documents = []
            for itemref in package.findall("opf:spine/opf:itemref", ns):
                item = manifest.get(itemref.attrib["idref"])
                if item and item.get("media-type") in {"application/xhtml+xml", "text/html"}:
                    document = posixpath.normpath(posixpath.join(opf_dir, item["href"]))
                    if document not in names:
                        document = posixpath.normpath(posixpath.join(opf_dir, unquote(item["href"])))
                    if document not in names:
                        raise ConversionError(f"The EPUB is missing a chapter: {item['href']}")
                    documents.append(document)
        except KeyError as error:
            raise ConversionError(
                f"The EPUB package has a manifest or spine item without {error}."
            ) from error
        if not documents:
            raise ConversionError("The EPUB reading order does not contain XHTML documents.")
        if len(documents) > MAX_ENTRIES or len(set(documents)) != len(documents):
            raise ConversionError("The EPUB reading order repeats documents or exceeds the entry limit.")

        file_map = {
            document: f"{index:02d}-{re.sub(r'[^A-Za-z0-9._-]+', '-', Path(document).stem).strip('-')}.md"
            for index, document in enumerate(documents, 1)
        }
        prepare_output(output)
        image_map = {}
        declared = set()
        for item in manifest.values():
            if item.get("media-type", "").startswith("image/") and item.get("href"):
                name = posixpath.normpath(posixpath.join(opf_dir, item["href"]))
                if name not in names:
                    name = posixpath.normpath(posixpath.join(opf_dir, unquote(item["href"])))
                declared.add(name)
        for name in archive.namelist():
            legacy = name.startswith("OEBPS/images/")
            if (legacy or name in declared) and not name.endswith("/"):
                relative = Path(name).relative_to("OEBPS/images") if legacy else Path(name)
                images_dir = (output / ("images" if legacy else "assets")).resolve()
                destination = (images_dir / relative).resolve()
                if not destination.is_relative_to(images_dir):
                    raise ConversionError(f"Insecure image path in EPUB archive: {name}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as image, destination.open("wb") as target:
                    copied = 0
                    while block := image.read(64 * 1024):
                        copied += len(block)
                        if copied > MAX_ENTRY_BYTES:
                            raise ConversionError("The EPUB image exceeds the decompression limit.")
                        target.write(block)
                image_map[name] = destination.relative_to(output.resolve()).as_posix()

        sections = []
        for document in documents:
            parser = XHTMLToMarkdown(document, file_map, image_map)
            parser.feed(read_entry(archive, document).decode("utf-8", errors="replace"))
            content = parser.markdown()
            destination = output / file_map[document]
            destination.write_text(content, encoding="utf-8")
            heading = next(
                (line[2:].strip() for line in content.splitlines() if line.startswith("# ")),
                destination.stem,
            )
            sections.append((heading, destination.name))

    title_text = escape_text(re.sub(r"\s+", " ", title))
    readme = [f"# {title_text}"]
    if creator:
        creator_text = escape_text(re.sub(r"\s+", " ", creator))
        readme.extend(["", f"Author: {creator_text}"])
    readme.extend(["", "## Sections", ""])
    readme.extend(f"- [{heading}]({filename})" for heading, filename in sections)
    (output / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
