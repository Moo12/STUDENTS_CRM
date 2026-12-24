from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "sqlite+aiosqlite:///./data/crm.db"
    app_password: str = ""
    app_secret_key: str = ""
    session_max_age_seconds: int = 2592000
    webhook_secret: str = ""
    tymeslot_webhook_secret: str = ""
    gcal_webhook_secret: str = ""
    n8n_webhook_url_send_whatsapp: str = ""
    n8n_webhook_url_lead_created: str = ""
    allowed_origins: str = "http://localhost:8000"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
