from sdyt_common.database import Base, Database

from .config import DATABASE_URL

database = Database(DATABASE_URL)
SessionLocal = database.SessionLocal
get_db = database.get_db

__all__ = ["Base", "database", "SessionLocal", "get_db"]
