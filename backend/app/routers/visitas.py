"""Rotas de consulta de visitas detectadas nas cercas dos clientes."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from app.core.auth import UsuarioAtual, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory

router = APIRouter(prefix="/visitas", tags=["visitas"])

SQL_LISTAR_VISITAS = text(
    """
    select
      v.id::text as id,
      v.dispositivo_id::text as dispositivo_id,
      d.identificador as dispositivo_identificador,
      v.motorista_id::text as motorista_id,
      m.nome as motorista_nome,
      v.cliente_id::text as cliente_id,
      c.nome as cliente_nome,
      v.entrega_id::text as entrega_id,
      v.estado,
      v.chegada,
      v.saida,
      v.duracao_seg
    from visitas v
    join dispositivos d on d.id = v.dispositivo_id
    join clientes c on c.id = v.cliente_id
    left join motoristas m on m.id = v.motorista_id
    where (cast(:inicio as timestamptz) is null or v.chegada >= cast(:inicio as timestamptz))
      and (cast(:fim as timestamptz) is null or v.chegada <= cast(:fim as timestamptz))
      and (cast(:cliente_id as uuid) is null or v.cliente_id = cast(:cliente_id as uuid))
      and (cast(:motorista_id as uuid) is null or v.motorista_id = cast(:motorista_id as uuid))
      and (cast(:estado as text) is null or v.estado = cast(:estado as text))
    order by v.chegada desc
    limit :limite
    """
)


@router.get("")
async def listar_visitas(
    inicio: datetime | None = Query(default=None),
    fim: datetime | None = Query(default=None),
    cliente_id: UUID | None = Query(default=None),
    motorista_id: UUID | None = Query(default=None),
    estado: str | None = Query(
        default=None, pattern="^(candidata|confirmada|encerrada)$"
    ),
    limite: int = Query(default=100, ge=1, le=500),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Lista visitas e durações com filtros opcionais por período, cliente e motorista."""
    config = obter_config()
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_LISTAR_VISITAS,
            {
                "inicio": inicio,
                "fim": fim,
                "cliente_id": str(cliente_id) if cliente_id else None,
                "motorista_id": str(motorista_id) if motorista_id else None,
                "estado": estado,
                "limite": limite,
            },
        )
        linhas = res.mappings().all()

    visitas = []
    for row in linhas:
        item = dict(row)
        item["chegada"] = row["chegada"].isoformat() if row["chegada"] else None
        item["saida"] = row["saida"].isoformat() if row["saida"] else None
        visitas.append(item)

    return {
        "timezone": config.timezone,
        "visitas": visitas,
    }
