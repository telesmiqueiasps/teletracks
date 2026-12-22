"""Configurações da aplicação carregadas a partir de variáveis de ambiente."""

from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Configuracoes(BaseSettings):
    """Variáveis de ambiente do backend (ver backend/.env.example)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = ""
    supabase_url: str = ""
    supabase_anon_key: str = ""
    ingest_token: str = ""
    cors_origins: str = "http://localhost:5500"
    timezone: str = "America/Fortaleza"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    raio_padrao_m: int = Field(default=5000, ge=30, le=10000)
    min_permanencia_seg: int = Field(default=180, ge=1)
    margem_saida_m: int = Field(default=50, ge=0)
    precisao_maxima_m: int = Field(default=100, ge=1)
    retencao_dias: int = Field(default=90, ge=1)
    debug: bool = False
    auth_desabilitada: bool = False

    @field_validator("timezone")
    @classmethod
    def validar_timezone(cls, valor: str) -> str:
        """Garante que o fuso horário configurado é válido."""
        try:
            ZoneInfo(valor)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Timezone inválido: {valor}") from exc
        return valor

    @property
    def lista_cors_origins(self) -> list[str]:
        """Retorna a lista de origens permitidas no CORS."""
        return [
            origem.strip()
            for origem in self.cors_origins.split(",")
            if origem.strip()
        ]


@lru_cache
def obter_config() -> Configuracoes:
    """Retorna a instância em cache das configurações."""
    return Configuracoes()
