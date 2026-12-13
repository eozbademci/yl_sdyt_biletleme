import os

SERVICE_NAME = os.environ.get("SERVICE_NAME", "event-service")
DATABASE_URL = os.environ["DATABASE_URL"]
SEED_DEMO_EVENTS = os.environ.get("SEED_DEMO_EVENTS", "true").lower() == "true"
