"""Reading a claim's files before the agents start: the ``read_files`` step.

* ``read_files.py``  goes through the files: scan, photo, facts, warnings.
* ``docling.py``     reads scans: text recognition with positions, in its own container.
* ``guard.py``       looks for instructions that are hidden in a text.
* ``store.py``       the SQL for files, estimate lines and facts.

The model calls are in ``agents/documents.py`` and ``agents/photos.py``; the comparison of
photos, documents and estimate is plain code in ``rules/documents.py``.
"""
