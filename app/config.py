import os
import certifi
from dotenv import load_dotenv

## --- AUTHOMATICAL SSL FIX  FOR CONDA/PYTHON ENVIRONMENTS ---
ssl_cert =  os.environ.get("SSL_CERT_FILE")
if ssl_cert and not os.path.exists(ssl_cert):
    os.environ["SSL_CERT_FILE"] = certifi.where()
elif not ssl_cert:
    os.environ["SSL_CERT_FILE"] = certifi.where()

load_dotenv()

from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")
    
    openai_api_key: str = ''
    pinecone_api_key: str = ''
    tavily_api_key: str = ''
    pinecone_index_name: str = "medical-assistant"
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_vision_model: str = "gpt-4.1-vision-preview"
    api_token: str = ''
    allowed_origins: str = 'http://localhost:3000'
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()