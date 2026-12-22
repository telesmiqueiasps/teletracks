"""Testes da rota /ingest/{token} e do simulador de rotas."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.config import Configuracoes
from app.main import criar_app
from app.services.traccar_parser import parse_formato_a

TOKEN_TESTE = "token-secreto-de-teste-123"


def _config_teste() -> Configuracoes:
    return Configuracoes(
        _env_file=None,
        ingest_token=TOKEN_TESTE,
        precisao_maxima_m=100,
        debug=True,
    )


def _criar_sessao_falsa(respostas_execute: list[object]) -> tuple[MagicMock, AsyncMock]:
    """Cria um session_factory falso que devolve uma AsyncSession simulada."""
    sessao = AsyncMock()
    iter_respostas = iter(respostas_execute)

    async def execute_side_effect(*_args, **_kwargs):
        valor = next(iter_respostas)
        if isinstance(valor, Exception):
            raise valor
        resultado = MagicMock()
        resultado.scalar_one_or_none.return_value = valor
        mapeamento = MagicMock()
        if isinstance(valor, dict):
            mapeamento.first.return_value = valor
        elif valor is None:
            mapeamento.first.return_value = None
        else:
            mapeamento.first.return_value = {
                "id": valor,
                "motorista_id": None,
                "ultimo_fix": None,
            }
        resultado.mappings.return_value = mapeamento
        return resultado

    sessao.execute.side_effect = execute_side_effect

    contexto = AsyncMock()
    contexto.__aenter__.return_value = sessao
    contexto.__aexit__.return_value = False

    factory = MagicMock(return_value=contexto)
    return factory, sessao


def test_ingest_token_errado_retorna_401() -> None:
    """Token inválido deve responder 401 sem acessar o banco."""
    app = criar_app()
    with patch("app.routers.ingest.obter_config", return_value=_config_teste()):
        with TestClient(app) as client:
            resp = client.post(
                "/ingest/token-errado",
                data={
                    "id": "cel-1",
                    "lat": "-6.76",
                    "lon": "-38.23",
                    "timestamp": "1766318400",
                },
            )
    assert resp.status_code == 401


def test_ingest_dado_invalido_retorna_200_ignorado() -> None:
    """Payload inválido deve ser logado e responder 200 para não travar a fila."""
    app = criar_app()
    with patch("app.routers.ingest.obter_config", return_value=_config_teste()):
        with TestClient(app) as client:
            resp = client.post(
                f"/ingest/{TOKEN_TESTE}",
                data={"id": "cel-1", "lat": "999", "lon": "-38.23"},
            )
    assert resp.status_code == 200
    assert resp.json() == {"status": "ignorado", "motivo": "dado_invalido"}


def test_ingest_aparelho_desconhecido_retorna_200_ignorado() -> None:
    """Aparelho não cadastrado responde 200 e não tenta inserir posição."""
    factory, sessao = _criar_sessao_falsa([None])
    app = criar_app()

    with (
        patch("app.routers.ingest.obter_config", return_value=_config_teste()),
        patch("app.routers.ingest.obter_session_factory", return_value=factory),
    ):
        with TestClient(app) as client:
            resp = client.get(
                f"/ingest/{TOKEN_TESTE}",
                params={
                    "id": "desconhecido",
                    "lat": "-6.76",
                    "lon": "-38.23",
                    "timestamp": "1766318400",
                },
            )

    assert resp.status_code == 200
    assert resp.json() == {"status": "ignorado", "motivo": "aparelho_desconhecido"}
    sessao.commit.assert_not_awaited()


def test_ingest_aceita_barra_final_sem_redirect_307() -> None:
    """POST /ingest/{token}/ (com barra final enviada pelo Traccar Client) responde 200 sem 307."""
    factory, _ = _criar_sessao_falsa([None])
    app = criar_app()

    with (
        patch("app.routers.ingest.obter_config", return_value=_config_teste()),
        patch("app.routers.ingest.obter_session_factory", return_value=factory),
    ):
        with TestClient(app) as client:
            resp = client.post(
                f"/ingest/{TOKEN_TESTE}/",
                data={
                    "id": "38852296",
                    "lat": "-6.7516723",
                    "lon": "-38.2469546",
                    "timestamp": "1766318400",
                },
                follow_redirects=False,
            )

    assert resp.status_code == 200


def test_ingest_formato_a_post_e_get_grava_posicao() -> None:
    """POST form-urlencoded e GET query string gravam a posição e fazem commit."""
    disp_id = uuid4()
    factory, sessao = _criar_sessao_falsa([disp_id, 101, None])
    app = criar_app()

    with (
        patch("app.routers.ingest.obter_config", return_value=_config_teste()),
        patch("app.routers.ingest.obter_session_factory", return_value=factory),
        patch(
            "app.routers.ingest.processar_geofence_dispositivo",
            new=AsyncMock(return_value=[]),
        ),
    ):
        with TestClient(app) as client:
            resp = client.post(
                f"/ingest/{TOKEN_TESTE}",
                data={
                    "id": "cel-1",
                    "lat": "-6.76",
                    "lon": "-38.23",
                    "timestamp": "1766318400",
                    "speed": "10",
                    "accuracy": "15",
                    "batt": "80",
                },
            )

    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "recebidas": 1,
        "inseridas": 1,
        "duplicadas": 0,
        "imprecisas": 0,
    }
    sessao.commit.assert_awaited_once()


def test_ingest_posicao_repetida_ignorada_sem_erro() -> None:
    """Reenvio com mesmo (dispositivo_id, fix_time) não duplica e responde 200."""
    disp_id = uuid4()
    # insert ... on conflict do nothing returning id -> retorna None
    factory, sessao = _criar_sessao_falsa([disp_id, None, None])
    app = criar_app()

    with (
        patch("app.routers.ingest.obter_config", return_value=_config_teste()),
        patch("app.routers.ingest.obter_session_factory", return_value=factory),
    ):
        with TestClient(app) as client:
            resp = client.post(
                f"/ingest/{TOKEN_TESTE}",
                data={
                    "id": "cel-1",
                    "lat": "-6.76",
                    "lon": "-38.23",
                    "timestamp": "1766318400",
                },
            )

    assert resp.status_code == 200
    assert resp.json()["inseridas"] == 0
    assert resp.json()["duplicadas"] == 1
    sessao.commit.assert_awaited_once()


def test_ingest_precisao_ruim_ainda_e_gravada() -> None:
    """Posição com precisão acima do limite é salva no banco e sinalizada como imprecisa."""
    disp_id = uuid4()
    factory, sessao = _criar_sessao_falsa([disp_id, 202, None])
    app = criar_app()

    with (
        patch("app.routers.ingest.obter_config", return_value=_config_teste()),
        patch("app.routers.ingest.obter_session_factory", return_value=factory),
        patch(
            "app.routers.ingest.processar_geofence_dispositivo",
            new=AsyncMock(return_value=[]),
        ),
    ):
        with TestClient(app) as client:
            resp = client.post(
                f"/ingest/{TOKEN_TESTE}",
                json={
                    "device_id": "cel-1",
                    "location": {
                        "timestamp": "2026-12-21T12:00:00Z",
                        "coords": {
                            "latitude": -6.76,
                            "longitude": -38.23,
                            "speed": 2.0,
                            "heading": 45,
                            "accuracy": 250,
                        },
                        "battery": {"level": 0.5},
                    },
                },
            )

    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "recebidas": 1,
        "inseridas": 1,
        "duplicadas": 0,
        "imprecisas": 1,
    }
    sessao.commit.assert_awaited_once()


def test_ingest_erro_banco_retorna_503_e_faz_rollback() -> None:
    """Falha no banco retorna 5xx para o Traccar Client tentar reenviar depois."""
    factory, sessao = _criar_sessao_falsa([RuntimeError("conexão perdida")])
    app = criar_app()

    with (
        patch("app.routers.ingest.obter_config", return_value=_config_teste()),
        patch("app.routers.ingest.obter_session_factory", return_value=factory),
    ):
        with TestClient(app) as client:
            resp = client.post(
                f"/ingest/{TOKEN_TESTE}",
                data={
                    "id": "cel-1",
                    "lat": "-6.76",
                    "lon": "-38.23",
                    "timestamp": "1766318400",
                },
            )

    assert resp.status_code == 503
    sessao.rollback.assert_awaited_once()
    sessao.commit.assert_not_awaited()


def test_simulador_gera_rota_valida_no_formato_a() -> None:
    """Confere se tools/simulador.py gera rota (aproximar, parar, sair) válida no formato A."""
    caminho = Path(__file__).resolve().parents[2] / "tools" / "simulador.py"
    spec = importlib.util.spec_from_file_location("simulador", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["simulador"] = modulo
    spec.loader.exec_module(modulo)

    rota = modulo.gerar_rota(
        device_id="sim-01", lat_destino=-6.76, lon_destino=-38.23
    )
    fases = {ponto.fase for ponto in rota}
    assert fases == {"aproximando", "parado", "saindo"}

    for ponto in rota:
        convertidas = parse_formato_a(ponto.params)
        assert len(convertidas) == 1
        assert convertidas[0].identificador == "sim-01"
