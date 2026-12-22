"""Testes unitários do parser do Traccar Client (formatos A e B)."""

from datetime import datetime, timezone

import pytest

from app.services.traccar_parser import (
    ErroParsePosicao,
    parse_formato_a,
    parse_formato_b,
)


def test_parse_formato_a_completo_unix_segundos() -> None:
    """Converte speed de nós para km/h e aceita timestamp Unix em segundos."""
    posicoes = parse_formato_a(
        {
            "id": "cel-001",
            "lat": "-6.7612",
            "lon": "-38.2315",
            "timestamp": "1766318400",
            "speed": "10",
            "bearing": "180.5",
            "accuracy": "12.4",
            "batt": "82",
        }
    )

    assert len(posicoes) == 1
    pos = posicoes[0]
    assert pos.identificador == "cel-001"
    assert pos.latitude == pytest.approx(-6.7612)
    assert pos.longitude == pytest.approx(-38.2315)
    assert pos.fix_time == datetime.fromtimestamp(1766318400, tz=timezone.utc)
    assert pos.velocidade_kmh == pytest.approx(18.52)
    assert pos.direcao == pytest.approx(180.5)
    assert pos.precisao_m == pytest.approx(12.4)
    assert pos.bateria == 82


def test_parse_formato_a_aliases_e_unix_ms() -> None:
    """Aceita deviceid, heading e timestamp em milissegundos."""
    posicoes = parse_formato_a(
        {
            "deviceid": "cel-002",
            "lat": -6.76,
            "lon": -38.23,
            "timestamp": 1766318400000,
            "heading": "90",
        }
    )

    pos = posicoes[0]
    assert pos.identificador == "cel-002"
    assert pos.fix_time == datetime.fromtimestamp(1766318400, tz=timezone.utc)
    assert pos.direcao == pytest.approx(90.0)
    assert pos.velocidade_kmh is None
    assert pos.bateria is None


def test_parse_formato_a_iso8601_com_fuso() -> None:
    """Converte timestamp ISO 8601 com offset para UTC."""
    posicoes = parse_formato_a(
        {
            "id": "cel-003",
            "lat": "-6.76",
            "lon": "-38.23",
            "timestamp": "2026-12-21T09:00:00-03:00",
        }
    )

    assert posicoes[0].fix_time == datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)


def test_parse_formato_b_objeto_unico() -> None:
    """Converte speed de m/s para km/h e bateria de 0..1 para %."""
    payload = {
        "device_id": "123456",
        "location": {
            "timestamp": "2026-12-21T12:00:00Z",
            "coords": {
                "latitude": -6.76,
                "longitude": -38.23,
                "speed": 3.2,
                "heading": 90,
                "accuracy": 12,
            },
            "battery": {"level": 0.82},
        },
    }

    posicoes = parse_formato_b(payload)
    assert len(posicoes) == 1
    pos = posicoes[0]
    assert pos.identificador == "123456"
    assert pos.fix_time == datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
    assert pos.latitude == pytest.approx(-6.76)
    assert pos.longitude == pytest.approx(-38.23)
    assert pos.velocidade_kmh == pytest.approx(11.52)
    assert pos.direcao == pytest.approx(90.0)
    assert pos.precisao_m == pytest.approx(12.0)
    assert pos.bateria == 82


def test_parse_formato_b_lista_ordenada_por_fix_time() -> None:
    """Aceita lista em `location` e ordena cronologicamente por `fix_time`."""
    payload = {
        "device_id": "123456",
        "location": [
            {
                "timestamp": "2026-12-21T12:05:00Z",
                "coords": {"latitude": -6.77, "longitude": -38.24, "speed": 5.0},
                "battery": {"level": 0.75},
            },
            {
                "timestamp": "2026-12-21T12:00:00Z",
                "coords": {"latitude": -6.76, "longitude": -38.23, "speed": 0.0},
                "battery": {"level": 0.80},
            },
        ],
    }

    posicoes = parse_formato_b(payload)
    assert len(posicoes) == 2
    assert posicoes[0].fix_time < posicoes[1].fix_time
    assert posicoes[0].bateria == 80
    assert posicoes[1].velocidade_kmh == pytest.approx(18.0)


def test_parse_campos_opcionais_negativos_viram_none() -> None:
    """Valores negativos enviados por alguns celulares em campos opcionais viram None."""
    pos = parse_formato_a(
        {
            "id": "cel-neg",
            "lat": "-6.76",
            "lon": "-38.23",
            "timestamp": "2026-12-21T12:00:00Z",
            "speed": "-1",
            "bearing": "-1",
            "accuracy": "-1",
            "batt": "-1",
        }
    )[0]

    assert pos.velocidade_kmh is None
    assert pos.direcao is None
    assert pos.precisao_m is None
    assert pos.bateria is None


@pytest.mark.parametrize(
    "dados",
    [
        {"lat": "-6.76", "lon": "-38.23", "timestamp": "2026-12-21T12:00:00Z"},
        {"id": "1", "lat": "95", "lon": "-38.23", "timestamp": "2026-12-21T12:00:00Z"},
        {"id": "1", "lat": "-6.76", "lon": "200", "timestamp": "2026-12-21T12:00:00Z"},
        {"id": "1", "lat": "-6.76", "lon": "-38.23", "timestamp": "invalido"},
        {"id": "1", "lat": "abc", "lon": "-38.23", "timestamp": "2026-12-21T12:00:00Z"},
    ],
)
def test_parse_formato_a_rejeita_dados_invalidos(dados: dict[str, str]) -> None:
    """Lança ErroParsePosicao para entradas inválidas."""
    with pytest.raises(ErroParsePosicao):
        parse_formato_a(dados)


def test_parse_formato_b_rejeita_lista_vazia() -> None:
    """Lança ErroParsePosicao quando `location` é lista vazia."""
    with pytest.raises(ErroParsePosicao):
        parse_formato_b({"device_id": "123", "location": []})
