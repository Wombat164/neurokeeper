# Third-party licenses

neurokeeper itself is released under the MIT License (see [LICENSE](LICENSE)).
This file lists the licenses of the third-party components that neurokeeper
depends on or uses.

## Runtime dependencies

- **PyYAML** (>=6.0), MIT License. Used to parse and emit note frontmatter.

## Optional extras (not installed by default, not vendored)

Installed only when you ask for an extra in `pyproject.toml`; the engines import them lazily and
work without them. Licences as declared by each package (checked 2026-11-29):

- **python-docx**, **openpyxl**, **python-pptx**, **beautifulsoup4**, **quotequail**, **markitdown**:
  MIT License.
- **xlrd**, **olefile**: BSD License. **lxml**, **dateparser**: BSD-3-Clause.
- **Pillow**: MIT-CMU (HPND).
- **magika**: Apache-2.0.
- **PyMuPDF**: GNU AGPL-3.0, or a commercial licence from Artifex. Copyleft: if you distribute or
  serve software that includes it, the AGPL's terms apply to that combination.
- **extract-msg**: GNU GPL (v3). Copyleft: distributing a combined work brings the GPL's terms.

neurokeeper's own code stays MIT; nothing from these packages is copied into this repository.

## Development dependencies

These are needed only to develop and test neurokeeper, not to run it.

- **pytest** (>=8.0), MIT License. Test runner.
- **ruff** (>=0.6), MIT License. Linter.

## Documentation site

The documentation site (published at
https://wombat164.github.io/neurokeeper/) is built with **Quartz**
(jackyzha0/quartz), MIT License. Quartz is fetched at build time from a pinned
commit and is not vendored in this repository.
