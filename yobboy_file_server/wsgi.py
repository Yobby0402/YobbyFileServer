"""WSGI entry point for the single-worker production container."""
from .main import create_app

app = create_app()
