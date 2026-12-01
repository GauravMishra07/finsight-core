# Offline tests use stubbed clients; keep their fake runs (and deliberate errors) out of the LangSmith project.
# Runs before load_dotenv, which never overrides an existing variable.
import os

os.environ["LANGSMITH_TRACING"] = "false"
