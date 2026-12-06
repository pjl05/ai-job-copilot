"""API v1 package.

Routers in this package are registered individually in `app.main.create_app()`.
This file is intentionally empty — it exists only to mark the directory as
a Python package, so that `from app.api.v1 import auth, ...` keeps working.
Do NOT add a `api_router` aggregator here: it has been a source of drift
(e.g. `job_recommendations` was missing from it before being deleted in P0-4).
"""
