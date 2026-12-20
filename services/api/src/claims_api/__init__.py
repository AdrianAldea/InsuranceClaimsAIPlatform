"""HTTP API of the claims platform (FastAPI).

Layers, from the outside in:

* ``main.py``    builds the app, like ``Program.cs`` in a .NET Minimal API.
* ``routes/``    endpoints. Like Minimal API route handlers or controllers.
* ``schemas.py`` request and response shapes (Pydantic). Like DTO records with validation.
* ``models.py``  database tables (SQLAlchemy). Like Entity Framework entities.
* ``db.py``      engine and session per request. Like ``DbContext`` registration.
* ``config.py``  settings from environment variables. Like ``IOptions<T>``.
"""
