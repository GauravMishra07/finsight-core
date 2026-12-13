# config/settings.py
import os
from dotenv import load_dotenv

# Load environment variables from the .env file in the root directory
load_dotenv()

class Settings:
    """Centralized configuration for FinSight environment variables."""
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    pinecone_api_key: str = os.getenv("PINECONE_API_KEY", "")

    #huggingface_api_key: str = os.getenv("HUGGINGFACE_API_KEY", "")
    
    # Defaulting to finsight-enterprise as discussed, but falls back to .env if set
    pinecone_index_name: str = os.getenv("PINECONE_INDEX_NAME", "finsight-enterprise")
    
    # Primary Groq model; on 429 config/llm.py falls back to FALLBACK_MODELS
    default_model: str = os.getenv("DEFAULT_MODEL", "openai/gpt-oss-120b")
    
    # Upstash in production (rediss://...). Empty = in-process rate limits and caches (dev, tests).
    redis_url: str = os.getenv("REDIS_URL", "")

    # --- Accounts (src/auth) ---
    database_url: str = os.getenv("DATABASE_URL", "")  # Neon pooled connection string
    # Comma-separated signing secrets: the first signs, all verify, so a secret can be rotated without logging anyone out.
    jwt_secrets: list[str] = [s.strip() for s in (os.getenv("JWT_SECRETS") or os.getenv("JWT_SECRET") or os.getenv("JWT_SECRET_KEY") or "").split(",") if s.strip()]
    google_client_id: str = os.getenv("GOOGLE_CLIENT_ID", "")
    brevo_api_key: str = os.getenv("BREVO_API_KEY", "")
    mail_from: str = os.getenv("MAIL_FROM", "")
    app_url: str = os.getenv("APP_URL", "http://localhost:3000").rstrip("/")  # where reset links point
    production: bool = bool(os.getenv("RENDER"))  # Secure cookies, no dev fallbacks

    # SEC requires "Name email" as the User-Agent. Read here (not where it's used) so .env is loaded first.
    edgar_identity: str = os.getenv("EDGAR_IDENTITY", "FinSight Agentic RAG (admin@finsight.local)")

# Export a single instance to be used across the app
settings = Settings()