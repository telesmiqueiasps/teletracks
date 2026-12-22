"""Rotas de cadastro de aparelhos (Traccar Client) e vínculo com motorista."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.auth import UsuarioAtual, exigir_admin, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory

router = APIRouter(prefix="/dispositivos", tags=["dispositivos"])


class DispositivoCriar(BaseModel):
    identificador: str = Field(min_length=1, max_length=120)
    motorista_id: UUID | None = None


class DispositivoAtualizar(BaseModel):
    identificador: str | None = Field(default=None, min_length=1, max_length=120)
    motorista_id: UUID | None = None
    desvincular_motorista: bool = False


SQL_LISTAR_DISPOSITIVOS = text(
    """
    select
      d.id::text as id,
      d.identificador,
      d.motorista_id::text as motorista_id,
      m.nome as motorista_nome,
      d.ultimo_fix,
      d.ultimo_recebimento,
      d.bateria
    from dispositivos d
    left join motoristas m on m.id = d.motorista_id
    order by d.identificador asc
    """
)

SQL_INSERIR_DISPOSITIVO = text(
    """
    insert into dispositivos (identificador, motorista_id)
    values (:identificador, cast(:motorista_id as uuid))
    returning
      id::text as id,
      identificador,
      motorista_id::text as motorista_id,
      ultimo_fix,
      ultimo_recebimento,
      bateria
    """
)

SQL_BUSCAR_DISPOSITIVO = text(
    """
    select id::text as id, identificador, motorista_id::text as motorista_id
    from dispositivos
    where id = cast(:dispositivo_id as uuid)
    limit 1
    """
)

SQL_ATUALIZAR_DISPOSITIVO = text(
    """
    update dispositivos
    set
      identificador = :identificador,
      motorista_id = cast(:motorista_id as uuid)
    where id = cast(:dispositivo_id as uuid)
    returning
      id::text as id,
      identificador,
      motorista_id::text as motorista_id,
      ultimo_fix,
      ultimo_recebimento,
      bateria
    """
)

SQL_TRAJETO_DIA = text(
    """
    select
      fix_time,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude,
      velocidade_kmh,
      precisao_m,
      direcao,
      bateria
    from posicoes
    where dispositivo_id = cast(:dispositivo_id as uuid)
      and fix_time >= cast(:inicio_utc as timestamptz)
      and fix_time < cast(:fim_utc as timestamptz)
    order by fix_time asc
    """
)


def _serializar_dispositivo(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["ultimo_fix"] = (
        row["ultimo_fix"].isoformat() if row.get("ultimo_fix") else None
    )
    item["ultimo_recebimento"] = (
        row["ultimo_recebimento"].isoformat()
        if row.get("ultimo_recebimento")
        else None
    )
    return item


@router.get("")
async def listar_dispositivos(
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Lista aparelhos cadastrados e o motorista vinculado a cada um."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(SQL_LISTAR_DISPOSITIVOS)
        dispositivos = [
            _serializar_dispositivo(dict(row)) for row in res.mappings().all()
        ]
    return {"dispositivos": dispositivos}


@router.post("", status_code=status.HTTP_201_CREATED)
async def criar_dispositivo(
    dados: DispositivoCriar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Cadastra um novo identificador do Traccar Client."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        try:
            res = await sessao.execute(
                SQL_INSERIR_DISPOSITIVO,
                {
                    "identificador": dados.identificador.strip(),
                    "motorista_id": (
                        str(dados.motorista_id) if dados.motorista_id else None
                    ),
                },
            )
            criado = _serializar_dispositivo(dict(res.mappings().one()))
            await sessao.commit()
        except IntegrityError as exc:
            await sessao.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Identificador de aparelho já cadastrado ou motorista inválido.",
            ) from exc
    return criado


@router.patch("/{dispositivo_id}")
async def atualizar_dispositivo(
    dispositivo_id: UUID,
    dados: DispositivoAtualizar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Atualiza o identificador ou o motorista vinculado ao aparelho."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res_atual = await sessao.execute(
            SQL_BUSCAR_DISPOSITIVO, {"dispositivo_id": str(dispositivo_id)}
        )
        atual = res_atual.mappings().first()
        if atual is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Dispositivo não encontrado.",
            )

        identificador = (
            dados.identificador.strip()
            if dados.identificador is not None
            else atual["identificador"]
        )
        if dados.desvincular_motorista:
            motorista_id = None
        elif dados.motorista_id is not None:
            motorista_id = str(dados.motorista_id)
        else:
            motorista_id = atual["motorista_id"]

        try:
            res_upd = await sessao.execute(
                SQL_ATUALIZAR_DISPOSITIVO,
                {
                    "dispositivo_id": str(dispositivo_id),
                    "identificador": identificador,
                    "motorista_id": motorista_id,
                },
            )
            atualizado = _serializar_dispositivo(dict(res_upd.mappings().one()))
            await sessao.commit()
        except IntegrityError as exc:
            await sessao.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Identificador já em uso ou motorista inválido.",
            ) from exc
    return atualizado


@router.get("/{dispositivo_id}/trajeto")
async def trajeto_do_dia(
    dispositivo_id: UUID,
    data: date | None = Query(default=None),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Retorna os pontos GPS do dispositivo na data local informada (caminho do dia)."""
    config = obter_config()
    tz = ZoneInfo(config.timezone)
    data_ref = data or datetime.now(timezone.utc).astimezone(tz).date()

    inicio_local = datetime.combine(data_ref, time.min, tzinfo=tz)
    fim_local = inicio_local + timedelta(days=1)

    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res_disp = await sessao.execute(
            SQL_BUSCAR_DISPOSITIVO, {"dispositivo_id": str(dispositivo_id)}
        )
        disp = res_disp.mappings().first()
        if disp is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Dispositivo não encontrado.",
            )

        res_pts = await sessao.execute(
            SQL_TRAJETO_DIA,
            {
                "dispositivo_id": str(dispositivo_id),
                "inicio_utc": inicio_local.astimezone(timezone.utc),
                "fim_utc": fim_local.astimezone(timezone.utc),
            },
        )
        pontos = [
            {
                "fix_time": row["fix_time"].isoformat(),
                "latitude": float(row["latitude"]),
                "longitude": float(row["longitude"]),
                "velocidade_kmh": (
                    round(float(row["velocidade_kmh"]), 1)
                    if row["velocidade_kmh"] is not None
                    else None
                ),
                "precisao_m": (
                    round(float(row["precisao_m"]), 1)
                    if row["precisao_m"] is not None
                    else None
                ),
                "direcao": row["direcao"],
                "bateria": row["bateria"],
            }
            for row in res_pts.mappings().all()
        ]

    return {
        "dispositivo_id": str(dispositivo_id),
        "identificador": disp["identificador"],
        "data": data_ref.isoformat(),
        "timezone": config.timezone,
        "total_pontos": len(pontos),
        "pontos": pontos,
    }
