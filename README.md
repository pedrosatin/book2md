# book2md

Turn a DRM-free ebook into Markdown files you can search, edit and link, with the images included. It converts EPUB, PDF and MOBI on your machine.

```bash
book2md ~/books/book.epub -o ~/notes/book
```

```text
book/
├── README.md
├── 01-frontmatter.md
├── 02-chapter-one.md
├── 03-chapter-two.md
└── images/
```

- **Keeps the book's order.** Each EPUB section becomes a numbered file, with an index in `README.md`.
- **Keeps links and images.** Internal links point to the new files, and images are saved next to them.
- **Needs only Python for EPUB.** PDF and MOBI use Poppler and Calibre.
- **Treats the book as untrusted.** Scripts, remote images and unsafe links are left out of the Markdown.
- **Never overwrites.** It refuses to write into an existing output directory.

> [!NOTE]
> book2md does not remove DRM and does not run OCR, so scanned PDFs fail with a clear message. Complex tables may need a manual cleanup.

## Install

You need Python 3.10 or newer.

```bash
python -m pip install git+https://github.com/pedrosatin/book2md.git
```

| Format | Also needs | Arch | Debian or Ubuntu |
| --- | --- | --- | --- |
| EPUB | nothing | | |
| PDF with selectable text | Poppler | `sudo pacman -S poppler` | `sudo apt install poppler-utils` |
| MOBI | Calibre | `sudo pacman -S calibre` | `sudo apt install calibre` |

## Use

```bash
book2md book.epub                 # creates book-markdown/ next to the file
book2md book.pdf -o notes/book
book2md book.mobi
```

<details>
<summary>What each format produces</summary>

**EPUB.** Creates one Markdown file for each item in the EPUB reading order, plus a `README.md` index and an `images/` directory.

**PDF.** Creates a `README.md` with extracted text and embedded images. Scanned PDFs fail with a clear message because they need OCR.

**MOBI.** Uses Calibre to create an EPUB, then uses the EPUB converter. The result has the same structure as EPUB output.

The EPUB converter handles prose, headings, lists, code blocks, links, and images. Complex tables and publisher-specific XHTML may need cleanup after conversion.

</details>

<details>
<summary>Size and time limits</summary>

EPUB archives are limited to 10,000 unique entries, 256 MiB of declared uncompressed data,
64 MiB per entry and a compression ratio of 200. Decompression streams enforce the entry
limit, and metadata rejects DTD/entity declarations and files larger than 2 MiB.
PDF and MOBI converters have a 120-second deadline. On POSIX, their process groups are
terminated on timeout; individual output files are limited to 64 MiB and address space
to 1 GiB. Captured output is written to temporary files. These limits do not replace
a filesystem quota for the total files produced by external converters.

PDF image extraction runs `pdfimages -list` first and refuses PDFs with more than 5,000
image occurrences or more than 4 GiB of estimated raw image data. Because `pdfimages`
writes one file per occurrence, extraction also stops when the `images/` directory passes
about 256 MiB. The size is checked every 0.2 seconds, so a fast writer can go past the cap
by what it writes in that interval. Byte-identical images are kept only once.

</details>

<details>
<summary>How book content is made safe in Markdown</summary>

Book content is treated as untrusted. In the Markdown output:

- Links keep only `http`, `https`, `mailto`, fragments and relative paths. A link with any
  other scheme (`javascript:`, `data:`, `file:`) or a protocol-relative URL is removed and
  its text is kept.
- Remote, `data:` and otherwise unresolved images are removed. Their alt text stays as
  plain text. Only images extracted from the EPUB into `images/` are embedded.
- Raw HTML from the book is not preserved. `\`, `<`, `>`, `[` and `]` in text are escaped,
  so text such as `[x](javascript:...)` stays text.
- Code blocks (`<pre>`) keep their text unescaped. A run of three backticks inside one gets
  a zero-width space so it cannot close the block.
- Inline code keeps its text unescaped, but backticks inside it become `'`. An inline code
  element that the book leaves open is closed at the end of its paragraph or block.
- PDF text is placed in one fenced code block, exactly as `pdftotext -layout` extracts it.
  The fence is longer than any run of backticks in the text.

</details>

<details>
<summary>Errors, and using it as a library</summary>

If a conversion fails, `book2md` removes the output directory it created and prints one
message. Corrupt archives, encrypted or unsupported archive entries, incomplete package
metadata and conflicting entry names (for example `images/a` and `images/a/b`) are
reported this way, without a traceback. Control and escape characters in error messages
and printed paths are replaced with spaces.

When `convert_epub`, `convert_mobi` or `convert_pdf` is called as a library, the output
directory must not exist or must be empty. A directory that already holds files is refused.

</details>

<details>
<summary>Tests</summary>

From a clone, with no network:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

</details>

## Contributing

Contributions and bug reports are welcome at https://github.com/pedrosatin/book2md/issues.

Made by [@pedrosatin](https://github.com/pedrosatin). MIT, see [LICENSE](LICENSE).
