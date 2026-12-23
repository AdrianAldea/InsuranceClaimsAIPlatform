"""Reading uploaded files. Used by the API and by the worker, so it knows neither.

* ``layout.py``   rows of text with their place on the page, whoever read them.
* ``pdf.py``      digital PDFs: checks, visible text, hidden text, pictures of the pages.
* ``apart.py``    the same readers in a process of their own, for a file just uploaded.
* ``scan_lines.py`` the lines of a scanned paragraph, for a mark on the right line.
* ``images.py``   photos: checks, the date in the file, a fingerprint, smaller copies.
* ``estimate.py`` the lines of a repair estimate, from rows of text.
* ``storage.py``  the folder (a Docker volume) that holds the files.

No model runs here: everything in this package gives the same answer every time.
"""

from claims_documents.layout import Box, ReadText, TextRow


class DocumentError(ValueError):
    """The file is not something we can read. The message is shown to the customer."""


__all__ = ["Box", "DocumentError", "ReadText", "TextRow"]
