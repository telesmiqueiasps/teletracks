"""Testes da Fase 3: autenticação opcional e rota GET /mapa/atual."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.core.config import Configuracoes
from app.main import criar_app


def _criar_factory_com_linhas(linhas: list[dict]) -> MagicMock:
    """Cria um session_factory simulado que retorna as linhas fornecidas."""
    sessao = AsyncMock()
    resultado = MagicMock()
    mapeamento = MagicMock()
    mapeamento.all.return_value = linhas
    resultado.mappings.return_value = mapeamento
    sessao.execute.return_value = resultado

    contexto = AsyncMock()
    contexto.__aenter__.return_value = sessao
    contexto.__aexit__.return_value = False
    return MagicMock(return_value=contexto)


def test_mapa_atual_exige_autenticacao_quando_habilitada() -> None:
    """Sem AUTH_DESABILITADA, GET /mapa/atual deve exigir Bearer token (401)."""
    cfg = Configuracoes(_env_file=None, auth_desabilitada=False)
    app = criar_app()

    with patch("app.core.auth.obter_config", return_value=cfg):
        with TestClient(app) as client:
            resp = client.get("/mapa/atual")

    assert resp.status_code == 401


def test_mapa_atual_retorna_dispositivos_online_sem_sinal_e_sem_posicao() -> None:
    """Retorna dispositivos formatados com cálculo correto de sem_sinal (>= 15 min)."""
    agora = datetime.now(timezone.utc)
    linhas = [
        {
            "dispositivo_id": "11111111-1111-1111-1111-111111111111",
            "identificador": "cel-online",
            "motorista_id": "22222222-2222-2222-2222-222222222222",
            "motorista_nome": "João Silva",
            "motorista_telefone": "83999990000",
            "latitude": -6.76,
            "longitude": -38.23,
            "ultimo_fix": agora - timedelta(minutes=3),
            "ultimo_recebimento": agora - timedelta(minutes=3),
            "bateria": 82,
            "velocidade_kmh": 34.56,
            "direcao": 180.0,
            "precisao_m": 9.4,
        },
        {
            "dispositivo_id": "33333333-3333-3333-3333-333333333333",
            "identificador": "cel-offline",
            "motorista_id": None,
            "motorista_nome": None,
            "motorista_telefone": None,
            "latitude": -6.77,
            "longitude": -38.24,
            "ultimo_fix": agora - timedelta(minutes=25),
            "ultimo_recebimento": agora - timedelta(minutes=25),
            "bateria": 12,
            "velocidade_kmh": 0.0,
            "direcao": 0.0,
            "precisao_m": 15.0,
        },
        {
            "dispositivo_id": "44444444-4444-4444-4444-444444444444",
            "identificador": "cel-novo",
            "motorista_id": None,
            "motorista_nome": None,
            "motorista_telefone": None,
            "latitude": None,
            "longitude": None,
            "ultimo_fix": None,
            "ultimo_recebimento": None,
            "bateria": None,
            "velocidade_kmh": None,
            "direcao": None,
            "precisao_m": None,
        },
    ]

    cfg = Configuracoes(
        _env_file=None,
        auth_desabilitada=True,
        timezone="America/Fortaleza",
    )
    factory = _criar_factory_com_linhas(linhas)
    app = criar_app()

    with (
        patch("app.core.auth.obter_config", return_value=cfg),
        patch("app.routers.mapa.obter_config", return_value=cfg),
        patch("app.routers.mapa.obter_session_factory", return_value=factory),
    ):
        with TestClient(app) as client:
            resp = client.get("/mapa/atual")

    assert resp.status_code == 200
    dados = resp.json()
    assert dados["timezone"] == "America/Fortaleza"
    assert len(dados["dispositivos"]) == 3

    online, offline, novo = dados["dispositivos"]
    assert online["motorista_nome"] == "João Silva"
    assert online["sem_sinal"] is False
    assert online["minutos_sem_sinal"] == 3
    assert online["velocidade_kmh"] == 34.6
    assert online["bateria"] == 82

    assert offline["sem_sinal"] is True
    assert offline["minutos_sem_sinal"] == 25
    assert offline["bateria"] == 12

    assert novo["sem_sinal"] is True
    assert novo["minutos_sem_sinal"] is None
    assert novo["latitude"] is None


def test_arquivos_frontend_mapa_existem_e_escapam_html() -> None:
    """Confere presença das telas da Fase 3 e uso de escape contra XSS."""
    raiz = Path(__file__).resolve().parents[2]
    assert (raiz / "frontend" / "index.html").is_file()
    assert (raiz / "frontend" / "mapa.html").is_file()
    mapa_js = (raiz / "frontend" / "assets" / "js" / "mapa.js").read_text(
        encoding="utf-8"
    )
    assert "escaparHtml" in mapa_js
    assert "/mapa/atual" in mapa_js
