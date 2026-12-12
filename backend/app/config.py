"""Runtime configuration. Everything comes from environment variables (see .env.example)."""
import os
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = os.environ.get("FINFLOW_DB", str(BASE_DIR / "data" / "finflow.db"))
RISK_THRESHOLD_DEFAULT = int(os.environ.get("RISK_THRESHOLD", "70"))
APPROVAL_TIMEOUT_SECONDS = int(os.environ.get("APPROVAL_TIMEOUT_SECONDS", "900"))
OPERATOR_TOKEN = os.environ.get("OPERATOR_TOKEN", "demo-operator")  # demo-only shared secret
AGENT_MODE = os.environ.get("FINFLOW_AGENT_MODE", "mock")  # mock | bedrock
BEDROCK_MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")

# One id per OS process. Lets the audit log prove which process executed which activity,
# i.e. that work before the crash and work after recovery ran in different processes.
BOOT_ID = uuid.uuid4().hex[:8]
