"""Testes obrigatórios da máquina de estados de geofence e verificador periódico."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

from app.services.geofence import (
    ClienteCerca,
    EstadoVisita,
    PontoGps,
    avaliar_confirmacao_por_tempo,
    avaliar_posicao,
    distancia_metros,
)
from app.services.verificador import verificar_candidatas_pendentes

METROS_POR_GRAU_LAT = 111_320.0

CLIENTE = ClienteCerca(
    id="cli-1",
    nome="Mercado Central",
    latitude=-6.76,
    longitude=-38.23,
    raio_m=150,
)

T0 = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)


def _ponto_a_metros(metros_norte: float, segundos: int) -> PontoGps:
    """Cria um PontoGps deslocado ao norte do cliente por N metros."""
    return PontoGps(
        fix_time=T0 + timedelta(seconds=segundos),
        latitude=CLIENTE.latitude + (metros_norte / METROS_POR_GRAU_LAT),
        longitude=CLIENTE.longitude,
    )


def test_distancia_metros_haversine() -> None:
    """Confere precisão da função de distância em metros."""
    p = _ponto_a_metros(200, 0)
    dist = distancia_metros(
        p.latitude, p.longitude, CLIENTE.latitude, CLIENTE.longitude
    )
    assert 198.0 <= dist <= 202.0


def test_passagem_rapida_nao_gera_alerta() -> None:
    """Entrar e sair antes de MIN_PERMANENCIA_SEG apaga a candidata sem evento."""
    # Entra em t=0 (dentro de 150m)
    r1 = avaliar_posicao(None, CLIENTE, _ponto_a_metros(20, 0), 180, 50)
    assert r1.estado is not None
    assert r1.estado.estado == "candidata"
    assert r1.eventos == ()

    # Sai em t=60s (> 150m + 50m = 200m)
    r2 = avaliar_posicao(r1.estado, CLIENTE, _ponto_a_metros(300, 60), 180, 50)
    assert r2.estado is None
    assert r2.eventos == ()


def test_chegada_confirmada_e_saida_com_dois_pontos_fora() -> None:
    """Confirma chegada após tempo mínimo e encerra após 2 pontos seguidos fora."""
    # t=0: entrada
    r1 = avaliar_posicao(None, CLIENTE, _ponto_a_metros(10, 0), 180, 50)
    assert r1.estado is not None and r1.estado.estado == "candidata"

    # t=120s: ainda dentro, ainda candidata
    r2 = avaliar_posicao(r1.estado, CLIENTE, _ponto_a_metros(15, 120), 180, 50)
    assert r2.estado is not None and r2.estado.estado == "candidata"
    assert r2.eventos == ()

    # t=180s: continua dentro -> confirmada + evento de chegada
    r3 = avaliar_posicao(r2.estado, CLIENTE, _ponto_a_metros(5, 180), 180, 50)
    assert r3.estado is not None and r3.estado.estado == "confirmada"
    assert len(r3.eventos) == 1
    assert r3.eventos[0].tipo == "chegada"
    assert r3.eventos[0].chegada == T0

    # t=240s: 1º ponto fora (> 200m) -> ainda confirmada com pontos_fora=1
    r4 = avaliar_posicao(r3.estado, CLIENTE, _ponto_a_metros(250, 240), 180, 50)
    assert r4.estado is not None and r4.estado.estado == "confirmada"
    assert r4.estado.pontos_fora == 1
    assert r4.estado.primeiro_fora == T0 + timedelta(seconds=240)
    assert r4.eventos == ()

    # t=270s: 2º ponto seguido fora -> encerrada com saida = primeiro_fora (t=240s)
    r5 = avaliar_posicao(r4.estado, CLIENTE, _ponto_a_metros(400, 270), 180, 50)
    assert r5.estado is not None and r5.estado.estado == "encerrada"
    assert r5.estado.saida == T0 + timedelta(seconds=240)
    assert len(r5.eventos) == 1
    assert r5.eventos[0].tipo == "saida"
    assert r5.eventos[0].saida == T0 + timedelta(seconds=240)


def test_gps_oscilando_na_borda_nao_gera_saida_falsa() -> None:
    """Oscilações na faixa de histerese ou 1 ponto fora seguido de volta zeram contagem."""
    confirmada = EstadoVisita(
        cliente_id=CLIENTE.id,
        estado="confirmada",
        chegada=T0,
    )

    # Ponto na faixa de borda (175m: entre 150m e 200m) -> não conta como fora
    r1 = avaliar_posicao(confirmada, CLIENTE, _ponto_a_metros(175, 200), 180, 50)
    assert r1.estado is not None and r1.estado.pontos_fora == 0
    assert r1.eventos == ()

    # 1 ponto fora (230m)
    r2 = avaliar_posicao(r1.estado, CLIENTE, _ponto_a_metros(230, 230), 180, 50)
    assert r2.estado is not None and r2.estado.pontos_fora == 1
    assert r2.eventos == ()

    # Volta para dentro (100m) -> zera pontos_fora e primeiro_fora
    r3 = avaliar_posicao(r2.estado, CLIENTE, _ponto_a_metros(100, 260), 180, 50)
    assert r3.estado is not None
    assert r3.estado.estado == "confirmada"
    assert r3.estado.pontos_fora == 0
    assert r3.estado.primeiro_fora is None
    assert r3.eventos == ()


def test_sem_pontos_por_muito_tempo_confirma_e_encerra_aproximado() -> None:
    """Se o ponto seguinte já está fora após o tempo mínimo, confirma e encerra."""
    r1 = avaliar_posicao(None, CLIENTE, _ponto_a_metros(10, 0), 180, 50)
    assert r1.estado is not None and r1.estado.estado == "candidata"

    # Próximo ponto chega 10 minutos depois já longe (500m)
    r2 = avaliar_posicao(r1.estado, CLIENTE, _ponto_a_metros(500, 600), 180, 50)
    assert r2.estado is not None and r2.estado.estado == "encerrada"
    assert r2.estado.chegada == T0
    assert r2.estado.saida == T0 + timedelta(seconds=600)
    assert [e.tipo for e in r2.eventos] == ["chegada", "saida"]
    assert all(e.aproximado for e in r2.eventos)


def test_parado_sem_novos_pontos_confirmado_por_tempo() -> None:
    """Função pura e verificador periódico confirmam candidata antiga parada no raio."""
    candidata = EstadoVisita(
        cliente_id=CLIENTE.id,
        estado="candidata",
        chegada=T0,
    )

    # Ainda não atingiu 180s
    r_cedo = avaliar_confirmacao_por_tempo(
        candidata, T0 + timedelta(seconds=120), 180
    )
    assert r_cedo.estado is not None and r_cedo.estado.estado == "candidata"
    assert r_cedo.eventos == ()

    # Atingiu 180s -> confirmada
    r_ok = avaliar_confirmacao_por_tempo(
        candidata, T0 + timedelta(seconds=185), 180
    )
    assert r_ok.estado is not None and r_ok.estado.estado == "confirmada"
    assert len(r_ok.eventos) == 1 and r_ok.eventos[0].tipo == "chegada"

    # Testa o verificador periódico com sessão simulada
    sessao = AsyncMock()
    res_lista = MagicMock()
    mapeamento = MagicMock()
    mapeamento.all.return_value = [
        {
            "visita_id": "vis-1",
            "dispositivo_id": "disp-1",
            "motorista_id": None,
            "cliente_id": CLIENTE.id,
            "entrega_id": None,
            "chegada": T0,
        }
    ]
    res_lista.mappings.return_value = mapeamento
    res_alerta = MagicMock()
    res_alerta.scalar_one_or_none.return_value = None
    sessao.execute.side_effect = [res_lista, MagicMock(), res_alerta]

    confirmadas = asyncio.run(
        verificar_candidatas_pendentes(
            sessao=sessao,
            min_permanencia_seg=180,
            agora=T0 + timedelta(seconds=200),
        )
    )
    assert confirmadas == 1
    sessao.commit.assert_awaited_once()


def test_lote_atrasado_ordenado_detecta_visita_corretamente() -> None:
    """Lote atrasado processado em ordem de fix_time gera chegada e saída exatas."""
    pontos_fora_de_ordem = [
        _ponto_a_metros(400, 300),
        _ponto_a_metros(10, 0),
        _ponto_a_metros(260, 270),
        _ponto_a_metros(15, 200),
        _ponto_a_metros(12, 90),
    ]
    pontos_ordenados = sorted(pontos_fora_de_ordem, key=lambda p: p.fix_time)

    estado: EstadoVisita | None = None
    eventos = []
    for ponto in pontos_ordenados:
        res = avaliar_posicao(estado, CLIENTE, ponto, 180, 50)
        estado = res.estado
        eventos.extend(res.eventos)

    assert estado is not None and estado.estado == "encerrada"
    assert [e.tipo for e in eventos] == ["chegada", "saida"]
    assert estado.chegada == T0
    assert estado.saida == T0 + timedelta(seconds=270)
