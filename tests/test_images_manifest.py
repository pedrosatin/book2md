import tempfile
import unittest
import zipfile
from pathlib import Path

from book2md.epub import convert_epub


class ManifestImages(unittest.TestCase):
    def test_relative_image_in_nested_package(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "map.epub"
            output = source.with_suffix("")
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("META-INF/container.xml", '<container><rootfile full-path="OPS/book.opf"/></container>')
                archive.writestr("OPS/book.opf", """
                    <package xmlns="http://www.idpf.org/2007/opf"><manifest>
                    <item id="a" href="text/a.xhtml" media-type="application/xhtml+xml"/>
                    <item id="i" href="Images/my%20map.png" media-type="image/png"/>
                    </manifest><spine><itemref idref="a"/></spine></package>""")
                archive.writestr("OPS/text/a.xhtml", '<body><img src="../Images/my%20map.png" alt="Map"/></body>')
                archive.writestr("OPS/Images/my map.png", b"map")
            convert_epub(source, output)
            self.assertIn("![Map](images/OPS/Images/my%20map.png)", (output / "01-a.md").read_text())
            self.assertEqual((output / "images/OPS/Images/my map.png").read_bytes(), b"map")
