"""HTTP API of the claims platform (FastAPI).

Layers, from the outside in:

* ``main.py``          builds the app, like ``Program.cs`` in a .NET Minimal API.
* ``routes/``          endpoints, one file per subject. Like controllers.
* ``auth.py``          who is asking and which role they have. Like an authentication handler
  with ``[Authorize(Roles = ...)]``.
* ``claim_service.py`` what the claim endpoints share. Like an application service.
* ``schemas.py``       request and response shapes (Pydantic). Like DTO records with validation.
* ``models.py``        database tables (SQLAlchemy). Like Entity Framework entities.
* ``db.py``            engine and session per request. Like ``DbContext`` registration.
* ``config.py``        settings from environment variables. Like ``IOptions<T>``.

Uploaded files are read by the shared package ``claims_documents`` (services/documents).
"""
