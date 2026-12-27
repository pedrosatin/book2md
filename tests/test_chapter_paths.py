import tempfile
import unittest
import zipfile
from pathlib import Path

from book2md.epub import convert_epub
from book2md.errors import ConversionError

CONTAINER = '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>'
CHAPTER = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Hello</p></body></html>'


def make_epub(path, href, entry):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr(
            "book.opf",
            '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
            f'<item id="a" href="{href}" media-type="application/xhtml+xml"/>'
            '</manifest><spine><itemref idref="a"/></spine></package>',
        )
        if entry:
            archive.writestr(entry, CHAPTER)


class ChapterPathTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_percent_encoded_and_literal_names(self):
        for index, entry in enumerate(("my book.xhtml", "my%20book.xhtml")):
            source = self.root / f"{index}.epub"
            make_epub(source, "my%20book.xhtml", entry)
            output = self.root / f"out{index}"
            convert_epub(source, output)
            self.assertTrue(any("Hello" in page.read_text() for page in output.glob("*.md")))

    def test_missing_chapter_is_a_conversion_error(self):
        source = self.root / "missing.epub"
        make_epub(source, "gone.xhtml", None)
        with self.assertRaises(ConversionError):
            convert_epub(source, self.root / "out")
