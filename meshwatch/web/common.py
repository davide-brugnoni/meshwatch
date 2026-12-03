"""Costanti condivise dalle rotte della pagina web."""
import re
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent.parent.parent / "web"
COOKIE = "meshwatch_session"
GUEST = {"username": "ospite", "role": "guest"}
ROLES = {"guest": 0, "viewer": 1, "admin": 2}
HOURS_RE = re.compile(r"^$|^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")
