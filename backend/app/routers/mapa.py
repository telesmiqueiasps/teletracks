"""Rotas do mapa em tempo real."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text

from app.core.auth import UsuarioAtual, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory

router = APIRouter(prefix="/mapa", tags=["mapa"])

MINUTOS_SEM_SINAL = 15

SQL_MAPA_ATUAL = text(
    """
    select
      d.id::text as dispositivo_id,
      d.identificador,
      d.motorista_id::text as motorista_id,
      m.nome as motorista_nome,
      m.telefone as motorista_telefone,
      ST_Y(d.ultima_posicao::geometry) as latitude,
      ST_X(d.ultima_posicao::geometry) as longitude,
      d.ultimo_fix,
      d.ultimo_recebimento,
      d.bateria,
      p.velocidade_kmh,
      p.direcao,
      p.precisao_m
    from dispositivos d
    left join motoristas m on m.id = d.motorista_id
    left join lateral (
      select velocidade_kmh, direcao, precisao_m
      from posicoes
      where dispositivo_id = d.id
      order by fix_time desc
      limit 1
    ) p on true
    order by coalesce(m.nome, d.identificador) asc
    """
)


def _formatar_dispositivo_mapa(
    linha: dict[str, Any], agora_utc: datetime
) -> dict[str, Any]:
    """Calcula tempo sem sinal e normaliza o item retornado em /mapa/atual."""
    ultimo_recebimento: datetime | None = linha.get("ultimo_recebimento")
    ultimo_fix: datetime | None = linha.get("ultimo_fix")

    referencia = ultimo_recebimento or ultimo_fix
    if referencia is not None:
        if referencia.tzinfo is None:
            referencia = referencia.replace(tzinfo=timezone.utc)
        minutos_sem_sinal: int | None = max(
            0, int((agora_utc - referencia).total_seconds() // 60)
        )
        sem_sinal = minutos_sem_sinal >= MINUTOS_SEM_SINAL
    else:
        minutos_sem_sinal = None
        sem_sinal = True

    return {
        "dispositivo_id": linha["dispositivo_id"],
        "identificador": linha["identificador"],
        "motorista_id": linha.get("motorista_id"),
        "motorista_nome": linha.get("motorista_nome"),
        "motorista_telefone": linha.get("motorista_telefone"),
        "latitude": linha.get("latitude"),
        "longitude": linha.get("longitude"),
        "ultimo_fix": ultimo_fix.isoformat() if ultimo_fix else None,
        "ultimo_recebimento": (
            ultimo_recebimento.isoformat() if ultimo_recebimento else None
        ),
        "bateria": linha.get("bateria"),
        "velocidade_kmh": (
            round(float(linha["velocidade_kmh"]), 1)
            if linha.get("velocidade_kmh") is not None
            else None
        ),
        "direcao": linha.get("direcao"),
        "precisao_m": (
            round(float(linha["precisao_m"]), 1)
            if linha.get("precisao_m") is not None
            else None
        ),
        "minutos_sem_sinal": minutos_sem_sinal,
        "sem_sinal": sem_sinal,
    }


@router.get("/atual")
async def mapa_atual(
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Retorna a última posição conhecida de cada aparelho cadastrado."""
    config = obter_config()
    agora_utc = datetime.now(timezone.utc)

    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        resultado = await sessao.execute(SQL_MAPA_ATUAL)
        linhas = [dict(row) for row in resultado.mappings().all()]

    dispositivos = [
        _formatar_dispositivo_mapa(linha, agora_utc) for linha in linhas
    ]

    return {
        "timezone": config.timezone,
        "atualizado_em": agora_utc.isoformat(),
        "dispositivos": dispositivos,
    }
