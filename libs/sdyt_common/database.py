"""Servis başına bir veritabanı: her servis kendi DATABASE_URL'i ile bir Database nesnesi oluşturur."""
import logging
import time

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

log = logging.getLogger("db")


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, url: str):
        self.engine = create_engine(url, pool_pre_ping=True)
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)

    def get_db(self):
        """FastAPI bağımlılığı: istek başına bir oturum."""
        db = self.SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def wait(self, attempts: int = 30, delay: float = 1.0) -> None:
        for i in range(1, attempts + 1):
            try:
                with self.engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                return
            except Exception:
                log.warning("database not ready", extra={"fields": {"attempt": i}})
                time.sleep(delay)
        raise RuntimeError("Veritabanına bağlanılamadı")

    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)
