"""Testes das rotas planejadas, base fixa da empresa e detecção de desvio de rota."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import obter_config
from app.main import app
from app.services.rotas import (
    CORES_ROTAS,
    avaliar_desvio_rota,
    coordenadas_para_wkt_linestring,
    distancia_ponto_rota_metros,
    escolher_cor_disponivel,
    geojson_para_coordenadas_lat_lon,
)

RAIZ = Path(__file__).resolve().parents[2]


def _sessao_falsa_sequencia(retornos: list):
    sessao = AsyncMock()
    resultados = []
    for item in retornos:
        res = MagicMock()
        mappings = MagicMock()
        if isinstance(item, list):
            mappings.all.return_value = item
            mappings.first.return_value = item[0] if item else None
        else:
            mappings.first.return_value = item
            mappings.one.return_value = item
            mappings.all.return_value = [item] if item is not None else []
        res.mappings.return_value = mappings
        resultados.append(res)
    sessao.execute.side_effect = resultados

    class _Ctx:
        async def __aenter__(self):
            return sessao

        async def __aexit__(self, *_args):
            return None

    return (lambda: _Ctx()), sessao


def test_migration_0002_rotas_e_empresa() -> None:
    """Migration 0002 deve criar empresa_config com RLS, colunas de rota e alerta desvio_rota."""
    sql = (
        RAIZ / "supabase" / "migrations" / "0002_rotas_e_empresa.sql"
    ).read_text(encoding="utf-8")

    assert "create table if not exists empresa_config" in sql
    assert "alter table empresa_config enable row level security" in sql
    assert "rota_geom geometry(linestring, 4326)" in sql
    assert "cor_rota text" in sql
    assert "tolerancia_desvio_m int not null default 300" in sql
    assert "'desvio_rota'" in sql


def test_distancia_e_desvio_rota_dois_pontos_sem_duplicar() -> None:
    """Exige 2 pontos seguidos > 300m para alertar, não repete e rearma ao voltar."""
    # Linha reta horizontal ao longo da latitude -6.760000
    rota = [[-6.760000, -38.240000], [-6.760000, -38.220000]]

    # Ponto sobre a rota (~0 m)
    d_na_rota = distancia_ponto_rota_metros(-6.760000, -38.230000, rota)
    assert d_na_rota < 5.0

    # Ponto a ~500 m ao norte da rota (~0.0045 grau de latitude)
    r1 = avaliar_desvio_rota(-6.755500, -38.230000, rota, tolerancia_m=300)
    assert r1.fora_da_rota is True
    assert r1.distancia_m > 400
    assert r1.pontos_fora == 1
    assert r1.em_desvio is False
    assert r1.disparar_alerta is False

    # 2º ponto seguido fora -> dispara alerta
    r2 = avaliar_desvio_rota(
        -6.755500,
        -38.229000,
        rota,
        tolerancia_m=300,
        pontos_fora_atual=r1.pontos_fora,
        em_desvio_atual=r1.em_desvio,
    )
    assert r2.pontos_fora == 2
    assert r2.em_desvio is True
    assert r2.disparar_alerta is True

    # 3º ponto seguido fora -> continua em desvio, mas NÃO repete alerta
    r3 = avaliar_desvio_rota(
        -6.755500,
        -38.228000,
        rota,
        tolerancia_m=300,
        pontos_fora_atual=r2.pontos_fora,
        em_desvio_atual=r2.em_desvio,
    )
    assert r3.em_desvio is True
    assert r3.disparar_alerta is False

    # Voltou para dentro da rota -> zera e rearma
    r4 = avaliar_desvio_rota(
        -6.760100,
        -38.227000,
        rota,
        tolerancia_m=300,
        pontos_fora_atual=r3.pontos_fora,
        em_desvio_atual=r3.em_desvio,
    )
    assert r4.fora_da_rota is False
    assert r4.pontos_fora == 0
    assert r4.em_desvio is False
    assert r4.disparar_alerta is False


def test_conversao_wkt_geojson_e_cores_distintas() -> None:
    """Converte [lat, lon] <-> PostGIS WKT/GeoJSON e escolhe cores não usadas."""
    wkt = coordenadas_para_wkt_linestring([[-6.76, -38.23], [-6.75, -38.22]])
    assert wkt == "LINESTRING(-38.230000 -6.760000, -38.220000 -6.750000)"

    coords = geojson_para_coordenadas_lat_lon(
        '{"type":"LineString","coordinates":[[-38.23,-6.76],[-38.22,-6.75]]}'
    )
    assert coords == [[-6.76, -38.23], [-6.75, -38.22]]

    with pytest.raises(ValueError):
        coordenadas_para_wkt_linestring([[-6.76, -38.23]])

    cor1 = escolher_cor_disponivel(set())
    cor2 = escolher_cor_disponivel({cor1})
    assert cor1 == CORES_ROTAS[0]
    assert cor2 == CORES_ROTAS[1]
    assert cor1 != cor2


def test_rotas_empresa_get_e_put(monkeypatch) -> None:
    """GET e PUT /empresa retornam e salvam a base fixa da empresa."""
    monkeypatch.setenv("AUTH_DESABILITADA", "true")
    obter_config.cache_clear()

    linha = {
        "nome": "Galpão Central",
        "endereco": "Av. Principal, 100",
        "latitude": -6.76,
        "longitude": -38.23,
        "atualizado_em": None,
    }
    factory, sessao = _sessao_falsa_sequencia([linha, linha])

    with patch("app.routers.empresa.obter_session_factory", return_value=factory):
        client = TestClient(app)
        resp_get = client.get("/empresa")
        resp_put = client.put(
            "/empresa",
            json={
                "nome": "Galpão Central",
                "endereco": "Av. Principal, 100",
                "latitude": -6.76,
                "longitude": -38.23,
            },
        )

    assert resp_get.status_code == 200
    assert resp_get.json()["empresa"]["nome"] == "Galpão Central"
    assert resp_put.status_code == 200
    assert resp_put.json()["empresa"]["latitude"] == -6.76
    sessao.commit.assert_awaited_once()


def test_calcular_rotas_usa_base_empresa_e_retorna_tres_opcoes(monkeypatch) -> None:
    """POST /entregas/calcular-rotas usa empresa_config quando origem não é informada."""
    monkeypatch.setenv("AUTH_DESABILITADA", "true")
    obter_config.cache_clear()

    cli_id = str(uuid4())
    cliente_row = {
        "id": cli_id,
        "nome": "Mercado Central",
        "latitude": -6.75,
        "longitude": -38.22,
    }
    empresa_row = {
        "nome": "Galpão Central",
        "endereco": "BR-230",
        "latitude": -6.76,
        "longitude": -38.23,
    }
    factory, _ = _sessao_falsa_sequencia([cliente_row, empresa_row])

    rotas_mock = [
        {
            "indice": 1,
            "nome": "Rota 1 (Principal)",
            "distancia_m": 2500,
            "duracao_seg": 300,
            "coordenadas": [[-6.76, -38.23], [-6.75, -38.22]],
        },
        {
            "indice": 2,
            "nome": "Rota 2 (Alternativa 1)",
            "distancia_m": 2900,
            "duracao_seg": 360,
            "coordenadas": [[-6.76, -38.23], [-6.755, -38.225], [-6.75, -38.22]],
        },
        {
            "indice": 3,
            "nome": "Rota 3 (Alternativa 2)",
            "distancia_m": 3200,
            "duracao_seg": 410,
            "coordenadas": [[-6.76, -38.23], [-6.752, -38.228], [-6.75, -38.22]],
        },
    ]

    with (
        patch("app.routers.entregas.obter_session_factory", return_value=factory),
        patch(
            "app.routers.entregas.calcular_alternativas_osrm",
            new=AsyncMock(return_value=rotas_mock),
        ),
    ):
        client = TestClient(app)
        resp = client.post("/entregas/calcular-rotas", json={"cliente_id": cli_id})

    assert resp.status_code == 200
    dados = resp.json()
    assert dados["origem"]["nome"] == "Galpão Central"
    assert dados["destino"]["nome"] == "Mercado Central"
    assert len(dados["rotas"]) == 3


def test_osrm_gera_alternativas_via_waypoints_quando_direta_retorna_uma() -> None:
    """Quando a consulta direta retorna só 1 rota, gera até 3 alternativas via waypoints."""
    import asyncio
    from app.services.rotas import calcular_alternativas_osrm

    rota_principal = [
        {
            "distancia_m": 4000,
            "duracao_seg": 360,
            "coordenadas": [[-6.76, -38.24], [-6.76, -38.22], [-6.76, -38.20]],
        }
    ]
    rota_norte = [
        {
            "distancia_m": 4600,
            "duracao_seg": 420,
            "coordenadas": [[-6.76, -38.24], [-6.754, -38.22], [-6.76, -38.20]],
        }
    ]
    rota_sul = [
        {
            "distancia_m": 4900,
            "duracao_seg": 450,
            "coordenadas": [[-6.76, -38.24], [-6.766, -38.22], [-6.76, -38.20]],
        }
    ]

    with patch(
        "app.services.rotas._consultar_osrm_raw",
        new=AsyncMock(side_effect=[rota_principal, rota_norte, rota_sul]),
    ):
        rotas = asyncio.run(
            calcular_alternativas_osrm(-6.76, -38.24, -6.76, -38.20, max_rotas=3)
        )

    assert len(rotas) == 3
    assert rotas[0]["nome"] == "Rota 1 (Principal)"
    assert rotas[1]["nome"] == "Rota 2 (Alternativa 1)"
    assert rotas[2]["nome"] == "Rota 3 (Alternativa 2)"
