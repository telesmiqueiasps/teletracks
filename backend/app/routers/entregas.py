"""Rotas de cadastro e acompanhamento de entregas do dia."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.auth import UsuarioAtual, exigir_admin, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory

router = APIRouter(prefix="/entregas", tags=["entregas"])

StatusEntrega = Literal["pendente", "no_local", "concluida", "cancelada"]


class EntregaCriar(BaseModel):
    cliente_id: UUID
    motorista_id: UUID
    data: date
    nota: str | None = Field(default=None, max_length=500)
    ordem: int | None = Field(default=None, ge=1)


class EntregaAtualizar(BaseModel):
    motorista_id: UUID | None = None
    data: date | None = None
    nota: str | None = Field(default=None, max_length=500)
    ordem: int | None = Field(default=None, ge=1)
    status: StatusEntrega | None = None


SQL_LISTAR_ENTREGAS = text(
    """
    select
      e.id::text as id,
      e.cliente_id::text as cliente_id,
      c.nome as cliente_nome,
      c.endereco as cliente_endereco,
      e.motorista_id::text as motorista_id,
      m.nome as motorista_nome,
      e.data,
      e.nota,
      e.ordem,
      e.status,
      v.chegada,
      v.saida,
      v.duracao_seg
    from entregas e
    join clientes c on c.id = e.cliente_id
    join motoristas m on m.id = e.motorista_id
    left join lateral (
      select chegada, saida, duracao_seg
      from visitas
      where entrega_id = e.id
      order by chegada desc
      limit 1
    ) v on true
    where e.data = :data_ref
      and (cast(:motorista_id as uuid) is null or e.motorista_id = cast(:motorista_id as uuid))
      and (cast(:status_filtro as text) is null or e.status = cast(:status_filtro as text))
    order by e.ordem asc nulls last, m.nome asc, c.nome asc
    """
)

SQL_INSERIR_ENTREGA = text(
    """
    insert into entregas (cliente_id, motorista_id, data, nota, ordem)
    values (
      cast(:cliente_id as uuid),
      cast(:motorista_id as uuid),
      :data,
      :nota,
      :ordem
    )
    returning
      id::text as id,
      cliente_id::text as cliente_id,
      motorista_id::text as motorista_id,
      data,
      nota,
      ordem,
      status
    """
)

SQL_BUSCAR_ENTREGA = text(
    """
    select
      id::text as id,
      cliente_id::text as cliente_id,
      motorista_id::text as motorista_id,
      data,
      nota,
      ordem,
      status
    from entregas
    where id = cast(:entrega_id as uuid)
    limit 1
    """
)

SQL_ATUALIZAR_ENTREGA = text(
    """
    update entregas
    set
      motorista_id = cast(:motorista_id as uuid),
      data = :data,
      nota = :nota,
      ordem = :ordem,
      status = :status
    where id = cast(:entrega_id as uuid)
    returning
      id::text as id,
      cliente_id::text as cliente_id,
      motorista_id::text as motorista_id,
      data,
      nota,
      ordem,
      status
    """
)


def _serializar_entrega(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["data"] = row["data"].isoformat() if row.get("data") else None
    if "chegada" in item:
        item["chegada"] = row["chegada"].isoformat() if row["chegada"] else None
    if "saida" in item:
        item["saida"] = row["saida"].isoformat() if row["saida"] else None
    return item


@router.get("")
async def listar_entregas(
    data: date | None = Query(default=None),
    motorista_id: UUID | None = Query(default=None),
    status_filtro: StatusEntrega | None = Query(default=None, alias="status"),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Lista entregas do dia com linha do tempo (chegada, saída e duração)."""
    config = obter_config()
    data_ref = data or datetime.now(timezone.utc).astimezone(
        ZoneInfo(config.timezone)
    ).date()

    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_LISTAR_ENTREGAS,
            {
                "data_ref": data_ref,
                "motorista_id": str(motorista_id) if motorista_id else None,
                "status_filtro": status_filtro,
            },
        )
        entregas = [
            _serializar_entrega(dict(row)) for row in res.mappings().all()
        ]

    return {
        "data": data_ref.isoformat(),
        "timezone": config.timezone,
        "entregas": entregas,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def criar_entrega(
    dados: EntregaCriar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Cadastra uma nova entrega para um cliente e motorista."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        try:
            res = await sessao.execute(
                SQL_INSERIR_ENTREGA,
                {
                    "cliente_id": str(dados.cliente_id),
                    "motorista_id": str(dados.motorista_id),
                    "data": dados.data,
                    "nota": dados.nota.strip() if dados.nota else None,
                    "ordem": dados.ordem,
                },
            )
            criada = _serializar_entrega(dict(res.mappings().one()))
            await sessao.commit()
        except IntegrityError as exc:
            await sessao.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cliente ou motorista informado não existe.",
            ) from exc
    return criada


@router.patch("/{entrega_id}")
async def atualizar_entrega(
    entrega_id: UUID,
    dados: EntregaAtualizar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Atualiza status, nota, ordem, motorista ou data de uma entrega."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res_atual = await sessao.execute(
            SQL_BUSCAR_ENTREGA, {"entrega_id": str(entrega_id)}
        )
        atual = res_atual.mappings().first()
        if atual is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Entrega não encontrada.",
            )

        motorista_id = (
            str(dados.motorista_id)
            if dados.motorista_id is not None
            else atual["motorista_id"]
        )
        data_entrega = dados.data if dados.data is not None else atual["data"]
        nota = dados.nota.strip() if dados.nota is not None else atual["nota"]
        ordem = dados.ordem if dados.ordem is not None else atual["ordem"]
        status_novo = dados.status if dados.status is not None else atual["status"]

        res_upd = await sessao.execute(
            SQL_ATUALIZAR_ENTREGA,
            {
                "entrega_id": str(entrega_id),
                "motorista_id": motorista_id,
                "data": data_entrega,
                "nota": nota,
                "ordem": ordem,
                "status": status_novo,
            },
        )
        atualizada = _serializar_entrega(dict(res_upd.mappings().one()))
        await sessao.commit()
    return atualizada
