"""Testes das rotas /clientes e /visitas e da tela clientes.html."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.config import Configuracoes
from app.main import criar_app


def _cfg_dev() -> Configuracoes:
    return Configuracoes(
        _env_file=None,
        auth_desabilitada=True,
        raio_padrao_m=5000,
        timezone="America/Fortaleza",
    )


def _factory_com_respostas(respostas: list[object]) -> tuple[MagicMock, AsyncMock]:
    sessao = AsyncMock()
    it = iter(respostas)

    async def execute_side_effect(*_args, **_kwargs):
        item = next(it)
        res = MagicMock()
        mapeamento = MagicMock()
        if isinstance(item, list):
            mapeamento.all.return_value = item
        elif isinstance(item, dict):
            mapeamento.one.return_value = item
            mapeamento.first.return_value = item
        else:
            mapeamento.first.return_value = item
        res.mappings.return_value = mapeamento
        return res

    sessao.execute.side_effect = execute_side_effect
    ctx = AsyncMock()
    ctx.__aenter__.return_value = sessao
    ctx.__aexit__.return_value = False
    return MagicMock(return_value=ctx), sessao


def test_listar_clientes_retorna_raio_padrao() -> None:
    """GET /clientes retorna raio_padrao_m e lista de clientes."""
    cli = {
        "id": str(uuid4()),
        "nome": "Mercado Teste",
        "endereco": "Rua A, 10",
        "latitude": -6.76,
        "longitude": -38.23,
        "raio_m": 5000,
        "ativo": True,
    }
    factory, _ = _factory_com_respostas([[cli]])
    app = criar_app()

    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.clientes.obter_config", return_value=_cfg_dev()),
        patch("app.routers.clientes.obter_session_factory", return_value=factory),
    ):
        with TestClient(app) as client:
            resp = client.get("/clientes")

    assert resp.status_code == 200
    dados = resp.json()
    assert dados["raio_padrao_m"] == 5000
    assert len(dados["clientes"]) == 1
    assert dados["clientes"][0]["nome"] == "Mercado Teste"


def test_criar_cliente_valida_raio_e_salva() -> None:
    """POST /clientes rejeita raio fora de 30..10000 e cria cliente válido."""
    app = criar_app()

    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.clientes.obter_config", return_value=_cfg_dev()),
    ):
        with TestClient(app) as client:
            resp_invalido = client.post(
                "/clientes",
                json={
                    "nome": "Raio Inválido",
                    "latitude": -6.76,
                    "longitude": -38.23,
                    "raio_m": 10,
                },
            )
    assert resp_invalido.status_code == 422

    criado = {
        "id": str(uuid4()),
        "nome": "Padaria Sol",
        "endereco": "Av. Brasil",
        "latitude": -6.76,
        "longitude": -38.23,
        "raio_m": 5000,
        "ativo": True,
    }
    factory, sessao = _factory_com_respostas([criado])

    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.clientes.obter_config", return_value=_cfg_dev()),
        patch("app.routers.clientes.obter_session_factory", return_value=factory),
    ):
        with TestClient(app) as client:
            resp = client.post(
                "/clientes",
                json={
                    "nome": "Padaria Sol",
                    "endereco": "Av. Brasil",
                    "latitude": -6.76,
                    "longitude": -38.23,
                },
            )

    assert resp.status_code == 201
    assert resp.json()["nome"] == "Padaria Sol"
    assert resp.json()["raio_m"] == 5000
    sessao.commit.assert_awaited_once()


def test_listar_visitas_formata_horarios() -> None:
    """GET /visitas retorna visitas com chegada, saída e duração em segundos."""
    visita = {
        "id": str(uuid4()),
        "dispositivo_id": str(uuid4()),
        "dispositivo_identificador": "simulador-01",
        "motorista_id": None,
        "motorista_nome": None,
        "cliente_id": str(uuid4()),
        "cliente_nome": "Padaria Sol",
        "entrega_id": None,
        "estado": "encerrada",
        "chegada": datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc),
        "saida": datetime(2026, 12, 21, 12, 5, 0, tzinfo=timezone.utc),
        "duracao_seg": 300,
    }
    factory, _ = _factory_com_respostas([[visita]])
    app = criar_app()

    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.visitas.obter_config", return_value=_cfg_dev()),
        patch("app.routers.visitas.obter_session_factory", return_value=factory),
    ):
        with TestClient(app) as client:
            resp = client.get("/visitas?estado=encerrada")

    assert resp.status_code == 200
    dados = resp.json()
    assert dados["timezone"] == "America/Fortaleza"
    assert len(dados["visitas"]) == 1
    assert dados["visitas"][0]["duracao_seg"] == 300


def test_frontend_clientes_existe_e_escapa_html() -> None:
    """Confere presença da tela clientes.html e escape de texto no JS."""
    raiz = Path(__file__).resolve().parents[2]
    assert (raiz / "frontend" / "clientes.html").is_file()
    js = (raiz / "frontend" / "assets" / "js" / "clientes.js").read_text(
        encoding="utf-8"
    )
    assert "escaparHtml" in js
    assert "/clientes" in js
