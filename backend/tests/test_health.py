"""Testes da Fase 1: configurações, logs, migration inicial e endpoint /health."""

import logging
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Configuracoes
from app.core.logging import FiltroMascararToken
from app.main import criar_app


def test_configuracoes_padrao() -> None:
    """Confere valores padrão e conversão de CORS_ORIGINS em lista."""
    cfg = Configuracoes(
        _env_file=None,
        cors_origins="http://localhost:5500, https://painel.netlify.app",
    )
    assert cfg.timezone == "America/Fortaleza"
    assert cfg.raio_padrao_m == 5000
    assert cfg.min_permanencia_seg == 180
    assert cfg.margem_saida_m == 50
    assert cfg.precisao_maxima_m == 100
    assert cfg.retencao_dias == 90
    assert cfg.lista_cors_origins == [
        "http://localhost:5500",
        "https://painel.netlify.app",
    ]


def test_configuracoes_timezone_invalido() -> None:
    """Rejeita fuso horário inexistente."""
    with pytest.raises(ValidationError):
        Configuracoes(_env_file=None, timezone="Continente/CidadeInexistente")


def test_filtro_mascarar_token() -> None:
    """Garante que o token de ingestão é mascarado em mensagens e argumentos de log."""
    filtro = FiltroMascararToken("segredo-super-longo")

    registro_msg = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="POST /ingest/segredo-super-longo HTTP/1.1",
        args=(),
        exc_info=None,
    )
    assert filtro.filter(registro_msg) is True
    assert "segredo-super-longo" not in registro_msg.getMessage()
    assert "/ingest/***" in registro_msg.getMessage()

    registro_args = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1", "POST", "/ingest/segredo-super-longo", "1.1", 200),
        exc_info=None,
    )
    assert filtro.filter(registro_args) is True
    assert "segredo-super-longo" not in registro_args.getMessage()
    assert "/ingest/***" in registro_args.getMessage()


def test_health_banco_conectado() -> None:
    """Retorna 200 quando o banco responde normalmente."""
    app = criar_app()
    with patch(
        "app.main.verificar_conexao_banco", new=AsyncMock(return_value=True)
    ):
        with TestClient(app) as client:
            resposta = client.get("/health")

    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["status"] == "ok"
    assert dados["banco"] == "conectado"
    assert "timezone" in dados


def test_health_banco_indisponivel() -> None:
    """Retorna 503 quando o banco está indisponível."""
    app = criar_app()
    with patch(
        "app.main.verificar_conexao_banco", new=AsyncMock(return_value=False)
    ):
        with TestClient(app) as client:
            resposta = client.get("/health")

    assert resposta.status_code == 503
    dados = resposta.json()
    assert dados["status"] == "degradado"
    assert dados["banco"] == "indisponivel"


def test_migration_inicial_completa_e_com_rls() -> None:
    """Valida se a migration inicial cria PostGIS, todas as tabelas e ativa RLS."""
    raiz = Path(__file__).resolve().parents[2]
    migration = raiz / "supabase" / "migrations" / "0001_estrutura_inicial.sql"
    assert migration.is_file(), "Migration inicial não encontrada."

    conteudo = migration.read_text(encoding="utf-8").lower()
    assert "create extension if not exists postgis;" in conteudo

    tabelas = (
        "usuarios",
        "motoristas",
        "dispositivos",
        "clientes",
        "entregas",
        "posicoes",
        "visitas",
        "alertas",
    )
    for tabela in tabelas:
        assert f"create table {tabela}" in conteudo
        assert f"alter table {tabela} enable row level security;" in conteudo

    assert "create policy" not in conteudo
