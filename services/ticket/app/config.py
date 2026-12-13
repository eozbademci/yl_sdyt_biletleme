import os

SERVICE_NAME = os.environ.get("SERVICE_NAME", "ticket-service")
DATABASE_URL = os.environ["DATABASE_URL"]
EVENT_SERVICE_URL = os.environ.get("EVENT_SERVICE_URL", "http://event-service:8000")
