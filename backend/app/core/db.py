"""Conexão assíncrona com PostgreSQL/Supabase via SQLAlchemy 2 + asyncpg."""

import logging
from collections.abc import AsyncGenerator
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import obter_config

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Classe base para os modelos ORM."""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def obter_engine() -> AsyncEngine:
    """Cria (sob demanda) e retorna o engine assíncrono do banco."""
    global _engine
    if _engine is None:
        config = obter_config()
        if not config.database_url:
            raise RuntimeError("DATABASE_URL não configurada.")
        _engine = create_async_engine(
            config.database_url,
            pool_pre_ping=True,
            connect_args={
                "statement_cache_size": 0,
                "prepared_statement_cache_size": 0,
                "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4().hex}__",
            },
        )
    return _engine


def obter_session_factory() -> async_sessionmaker[AsyncSession]:
    """Retorna a fábrica de sessões assíncronas."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=obter_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


async def obter_sessao() -> AsyncGenerator[AsyncSession, None]:
    """Dependência do FastAPI que fornece uma sessão de banco por requisição."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        yield sessao


async def verificar_conexao_banco() -> bool:
    """Executa uma consulta simples para validar a conexão com o banco."""
    try:
        engine = obter_engine()
        async with engine.connect() as conexao:
            await conexao.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.exception("Falha ao verificar conexão com o banco de dados.")
        return False


async def encerrar_conexao_banco() -> None:
    """Fecha o pool de conexões ao encerrar a aplicação."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
