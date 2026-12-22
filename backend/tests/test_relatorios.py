"""Testes da Fase 6: trajeto do dia, relatório de permanência (JSON e CSV) e retenção LGPD."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.config import Configuracoes
from app.main import criar_app
from app.services.verificador import limpar_posicoes_antigas


def _cfg_dev() -> Configuracoes:
    return Configuracoes(
        _env_file=None,
        auth_desabilitada=True,
        timezone="America/Fortaleza",
        retencao_dias=90,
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
        else:
            mapeamento.first.return_value = item
        res.mappings.return_value = mapeamento
        return res

    sessao.execute.side_effect = execute_side_effect
    ctx = AsyncMock()
    ctx.__aenter__.return_value = sessao
    ctx.__aexit__.return_value = False
    return MagicMock(return_value=ctx), sessao


def test_trajeto_do_dia_retorna_pontos_ordenados() -> None:
    """GET /dispositivos/{id}/trajeto retorna pontos do dia no fuso configurado."""
    disp_id = str(uuid4())
    disp = {"id": disp_id, "identificador": "simulador-01", "motorista_id": None}
    pontos = [
        {
            "fix_time": datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
            "latitude": -6.75,
            "longitude": -38.23,
            "velocidade_kmh": 30.0,
            "precisao_m": 8.0,
            "direcao": 180.0,
            "bateria": 90,
        },
        {
            "fix_time": datetime(2026, 12, 21, 12, 5, tzinfo=timezone.utc),
            "latitude": -6.76,
            "longitude": -38.23,
            "velocidade_kmh": 0.0,
            "precisao_m": 6.0,
            "direcao": 180.0,
            "bateria": 89,
        },
    ]
    factory, _ = _factory_com_respostas([disp, pontos])
    app = criar_app()

    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.dispositivos.obter_config", return_value=_cfg_dev()),
        patch(
            "app.routers.dispositivos.obter_session_factory",
            return_value=factory,
        ),
    ):
        with TestClient(app) as client:
            resp = client.get(f"/dispositivos/{disp_id}/trajeto?data=2026-12-21")

    assert resp.status_code == 200
    dados = resp.json()
    assert dados["total_pontos"] == 2
    assert dados["pontos"][0]["latitude"] == -6.75
    assert dados["pontos"][1]["velocidade_kmh"] == 0.0


def test_relatorio_permanencia_json_e_csv() -> None:
    """Exporta permanência em JSON com resumo e em CSV UTF-8 com horário local."""
    linha = {
        "visita_id": str(uuid4()),
        "cliente_id": str(uuid4()),
        "cliente_nome": "Mercado Central",
        "motorista_id": str(uuid4()),
        "motorista_nome": "João Silva",
        "dispositivo_identificador": "simulador-01",
        "estado": "encerrada",
        "chegada": datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc),
        "saida": datetime(2026, 12, 21, 15, 30, tzinfo=timezone.utc),
        "duracao_seg": 1800,
    }
    factory_json, _ = _factory_com_respostas([[linha]])
    app = criar_app()

    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.relatorios.obter_config", return_value=_cfg_dev()),
        patch(
            "app.routers.relatorios.obter_session_factory",
            return_value=factory_json,
        ),
    ):
        with TestClient(app) as client:
            resp_json = client.get(
                "/relatorios/permanencia?inicio=2026-12-21&fim=2026-12-21"
            )

    assert resp_json.status_code == 200
    dados = resp_json.json()
    assert dados["resumo"]["total_visitas"] == 1
    assert dados["resumo"]["tempo_total_seg"] == 1800
    assert dados["resumo"]["tempo_medio_seg"] == 1800

    factory_csv, _ = _factory_com_respostas([[linha]])
    with (
        patch("app.core.auth.obter_config", return_value=_cfg_dev()),
        patch("app.routers.relatorios.obter_config", return_value=_cfg_dev()),
        patch(
            "app.routers.relatorios.obter_session_factory",
            return_value=factory_csv,
        ),
    ):
        with TestClient(app) as client:
            resp_csv = client.get(
                "/relatorios/permanencia.csv?inicio=2026-12-21&fim=2026-12-21"
            )

    assert resp_csv.status_code == 200
    assert "text/csv" in resp_csv.headers["content-type"]
    texto = resp_csv.content.decode("utf-8-sig")
    assert "Cliente;Motorista;Aparelho;Chegada;Saida;Duracao (min);Estado" in texto
    # 15:00 UTC em America/Fortaleza (-03:00) = 12:00:00
    assert "Mercado Central;João Silva;simulador-01;21/12/2026 12:00:00;21/12/2026 12:30:00;30.0;encerrada" in texto


def test_limpar_posicoes_antigas_lgpd() -> None:
    """Rotina diária de retenção remove posições antigas e faz commit."""
    sessao = AsyncMock()
    res = MagicMock()
    res.rowcount = 42
    sessao.execute.return_value = res

    removidas = asyncio.run(
        limpar_posicoes_antigas(
            sessao=sessao,
            retencao_dias=90,
            agora=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
        )
    )
    assert removidas == 42
    sessao.commit.assert_awaited_once()


def test_frontend_relatorios_existe_e_escapa_html() -> None:
    """Confere presença de relatorios.html e escape de texto em relatorios.js."""
    raiz = Path(__file__).resolve().parents[2]
    assert (raiz / "frontend" / "relatorios.html").is_file()
    js = (raiz / "frontend" / "assets" / "js" / "relatorios.js").read_text(
        encoding="utf-8"
    )
    assert "escaparHtml" in js
    assert "/relatorios/permanencia.csv" in js
