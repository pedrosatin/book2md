import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from book2md.epub import XHTMLToMarkdown, convert_epub
from book2md.errors import ConversionError

CONTAINER = '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>'


def make_epub(path, href, entry, body='<p>Hello</p>', second=None):
    items = f'<item id="a" href="{href}" media-type="application/xhtml+xml"/>'
    spine = '<itemref idref="a"/>'
    if second:
        items += f'<item id="b" href="{second[0]}" media-type="application/xhtml+xml"/>'
        spine += '<itemref idref="b"/>'
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr(
            "book.opf",
            '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
            f'{items}</manifest><spine>{spine}</spine></package>',
        )
        archive.writestr(entry, f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>')
        if second:
            archive.writestr(
                second[1],
                f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{second[2]}</body></html>',
            )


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

    def test_missing_chapter_is_conversion_error(self):
        source = self.root / "missing.epub"
        make_epub(source, "gone.xhtml", "other.xhtml")
        with self.assertRaises(ConversionError) as raised:
            convert_epub(source, self.root / "out-missing")
        self.assertIn("missing a chapter", str(raised.exception))

    def test_internal_link_follows_encoded_manifest_href(self):
        source = self.root / "linked.epub"
        make_epub(
            source,
            "my%20book.xhtml",
            "my book.xhtml",
            body='<p><a href="next.xhtml#sec">Jump</a></p>',
            second=("next.xhtml", "next.xhtml", '<p id="sec">Next</p>'),
        )
        output = self.root / "out-linked"
        convert_epub(source, output)
        pages = {path.name: path.read_text() for path in output.glob("*.md")}
        first = next(text for name, text in pages.items() if name.startswith("01-"))
        second_name = next(name for name in pages if name.startswith("02-"))
        self.assertIn(f"]({second_name}#sec)", first)
        self.assertIn("Next", pages[second_name])

        source2 = self.root / "self-link.epub"
        make_epub(
            source2,
            "my%20book.xhtml",
            "my book.xhtml",
            body='<p><a href="my%20book.xhtml#sec">Jump</a><span id="sec">Here</span></p>',
        )
        output2 = self.root / "out-self"
        convert_epub(source2, output2)
        markdown = next(output2.glob("*.md")).read_text()
        self.assertIn("](", markdown)
        self.assertNotIn(".xhtml", markdown.split("](")[1].split(")")[0])

    def test_trailing_blanks_strip_in_linear_time(self):
        parser = XHTMLToMarkdown("a.xhtml", {}, {})
        parser.feed("<pre>" + (" " * 120_000) + "a</pre>")
        started = time.perf_counter()
        text = parser.markdown()
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 0.5)
        self.assertIn("a", text)
        self.assertNotRegex(text, r"[ \t]\n")
