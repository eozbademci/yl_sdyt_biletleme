import os

SERVICE_NAME = os.environ.get("SERVICE_NAME", "auth-service")
DATABASE_URL = os.environ["DATABASE_URL"]
JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ISSUER = os.environ.get("JWT_ISSUER", "sdyt-auth-service")
JWT_TTL_SECONDS = int(os.environ.get("JWT_TTL_SECONDS", "3600"))
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@kampus.edu.tr")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin123!")
