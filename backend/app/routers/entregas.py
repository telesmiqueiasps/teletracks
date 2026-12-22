"""Rotas de cadastro, roteirização (até 3 alternativas) e acompanhamento de entregas."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.auth import UsuarioAtual, exigir_admin, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory
from app.services.rotas import (
    CORES_ROTAS,
    TOLERANCIA_DESVIO_PADRAO_M,
    ErroCalculoRota,
    calcular_alternativas_osrm,
    coordenadas_para_wkt_linestring,
    escolher_cor_disponivel,
    geojson_para_coordenadas_lat_lon,
)

router = APIRouter(prefix="/entregas", tags=["entregas"])

StatusEntrega = Literal["pendente", "no_local", "concluida", "cancelada"]
_REGEX_COR_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class CalcularRotasEntrada(BaseModel):
    """Parâmetros para solicitar até 3 rotas alternativas até o cliente."""

    cliente_id: UUID
    origem_lat: float | None = Field(default=None, ge=-90, le=90)
    origem_lon: float | None = Field(default=None, ge=-180, le=180)


class EntregaCriar(BaseModel):
    cliente_id: UUID
    motorista_id: UUID
    data: date
    nota: str | None = Field(default=None, max_length=500)
    ordem: int | None = Field(default=None, ge=1)
    origem_nome: str | None = Field(default=None, max_length=200)
    origem_lat: float | None = Field(default=None, ge=-90, le=90)
    origem_lon: float | None = Field(default=None, ge=-180, le=180)
    rota_nome: str | None = Field(default=None, max_length=200)
    rota_distancia_m: int | None = Field(default=None, ge=0)
    rota_duracao_seg: int | None = Field(default=None, ge=0)
    rota_coordenadas: list[list[float]] | None = None
    cor_rota: str | None = None
    tolerancia_desvio_m: int = Field(default=TOLERANCIA_DESVIO_PADRAO_M, ge=50, le=5000)

    @field_validator("cor_rota")
    @classmethod
    def validar_cor(cls, valor: str | None) -> str | None:
        if valor is None or valor == "":
            return None
        if not _REGEX_COR_HEX.match(valor):
            raise ValueError("cor_rota deve estar no formato hexadecimal #RRGGBB.")
        return valor.upper()


class EntregaAtualizar(BaseModel):
    motorista_id: UUID | None = None
    data: date | None = None
    nota: str | None = Field(default=None, max_length=500)
    ordem: int | None = Field(default=None, ge=1)
    status: StatusEntrega | None = None
    origem_nome: str | None = Field(default=None, max_length=200)
    origem_lat: float | None = Field(default=None, ge=-90, le=90)
    origem_lon: float | None = Field(default=None, ge=-180, le=180)
    rota_nome: str | None = Field(default=None, max_length=200)
    rota_distancia_m: int | None = Field(default=None, ge=0)
    rota_duracao_seg: int | None = Field(default=None, ge=0)
    rota_coordenadas: list[list[float]] | None = None
    cor_rota: str | None = None
    tolerancia_desvio_m: int | None = Field(default=None, ge=50, le=5000)

    @field_validator("cor_rota")
    @classmethod
    def validar_cor(cls, valor: str | None) -> str | None:
        if valor is None or valor == "":
            return None
        if not _REGEX_COR_HEX.match(valor):
            raise ValueError("cor_rota deve estar no formato hexadecimal #RRGGBB.")
        return valor.upper()


SQL_LISTAR_ENTREGAS = text(
    """
    select
      e.id::text as id,
      e.cliente_id::text as cliente_id,
      c.nome as cliente_nome,
      c.endereco as cliente_endereco,
      ST_Y(c.local::geometry) as cliente_latitude,
      ST_X(c.local::geometry) as cliente_longitude,
      e.motorista_id::text as motorista_id,
      m.nome as motorista_nome,
      e.data,
      e.nota,
      e.ordem,
      e.status,
      e.origem_nome,
      ST_Y(e.origem_local::geometry) as origem_lat,
      ST_X(e.origem_local::geometry) as origem_lon,
      e.rota_nome,
      e.rota_distancia_m,
      e.rota_duracao_seg,
      ST_AsGeoJSON(e.rota_geom) as rota_geojson,
      e.cor_rota,
      e.tolerancia_desvio_m,
      e.em_desvio_rota,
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

SQL_CORES_EM_USO_DIA = text(
    """
    select cor_rota
    from entregas
    where data = :data_ref
      and status in ('pendente', 'no_local')
      and cor_rota is not null
    """
)

SQL_BUSCAR_CLIENTE_COORDS = text(
    """
    select
      id::text as id,
      nome,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude
    from clientes
    where id = cast(:cliente_id as uuid)
    limit 1
    """
)

SQL_BUSCAR_BASE_EMPRESA = text(
    """
    select
      nome,
      endereco,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude
    from empresa_config
    where id = 1
    limit 1
    """
)

SQL_INSERIR_ENTREGA = text(
    """
    insert into entregas (
      cliente_id,
      motorista_id,
      data,
      nota,
      ordem,
      origem_nome,
      origem_local,
      rota_nome,
      rota_distancia_m,
      rota_duracao_seg,
      rota_geom,
      cor_rota,
      tolerancia_desvio_m
    )
    values (
      cast(:cliente_id as uuid),
      cast(:motorista_id as uuid),
      :data,
      :nota,
      :ordem,
      :origem_nome,
      case
        when cast(:origem_lat as double precision) is not null
          and cast(:origem_lon as double precision) is not null
        then ST_SetSRID(
          ST_MakePoint(
            cast(:origem_lon as double precision),
            cast(:origem_lat as double precision)
          ),
          4326
        )::geography
        else null
      end,
      :rota_nome,
      :rota_distancia_m,
      :rota_duracao_seg,
      case
        when cast(:rota_wkt as text) is not null
        then ST_GeomFromText(cast(:rota_wkt as text), 4326)
        else null
      end,
      :cor_rota,
      :tolerancia_desvio_m
    )
    returning
      id::text as id,
      cliente_id::text as cliente_id,
      motorista_id::text as motorista_id,
      data,
      nota,
      ordem,
      status,
      origem_nome,
      ST_Y(origem_local::geometry) as origem_lat,
      ST_X(origem_local::geometry) as origem_lon,
      rota_nome,
      rota_distancia_m,
      rota_duracao_seg,
      ST_AsGeoJSON(rota_geom) as rota_geojson,
      cor_rota,
      tolerancia_desvio_m,
      em_desvio_rota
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
      status,
      origem_nome,
      ST_Y(origem_local::geometry) as origem_lat,
      ST_X(origem_local::geometry) as origem_lon,
      rota_nome,
      rota_distancia_m,
      rota_duracao_seg,
      ST_AsText(rota_geom) as rota_wkt,
      cor_rota,
      tolerancia_desvio_m,
      em_desvio_rota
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
      status = :status,
      origem_nome = :origem_nome,
      origem_local = case
        when cast(:origem_lat as double precision) is not null
          and cast(:origem_lon as double precision) is not null
        then ST_SetSRID(
          ST_MakePoint(
            cast(:origem_lon as double precision),
            cast(:origem_lat as double precision)
          ),
          4326
        )::geography
        else null
      end,
      rota_nome = :rota_nome,
      rota_distancia_m = :rota_distancia_m,
      rota_duracao_seg = :rota_duracao_seg,
      rota_geom = case
        when cast(:rota_wkt as text) is not null
        then ST_GeomFromText(cast(:rota_wkt as text), 4326)
        else null
      end,
      cor_rota = :cor_rota,
      tolerancia_desvio_m = :tolerancia_desvio_m,
      pontos_fora_rota = case when :resetar_desvio then 0 else pontos_fora_rota end,
      em_desvio_rota = case when :resetar_desvio then false else em_desvio_rota end
    where id = cast(:entrega_id as uuid)
    returning
      id::text as id,
      cliente_id::text as cliente_id,
      motorista_id::text as motorista_id,
      data,
      nota,
      ordem,
      status,
      origem_nome,
      ST_Y(origem_local::geometry) as origem_lat,
      ST_X(origem_local::geometry) as origem_lon,
      rota_nome,
      rota_distancia_m,
      rota_duracao_seg,
      ST_AsGeoJSON(rota_geom) as rota_geojson,
      cor_rota,
      tolerancia_desvio_m,
      em_desvio_rota
    """
)


def _serializar_entrega(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["data"] = row["data"].isoformat() if row.get("data") else None
    if "chegada" in item:
        item["chegada"] = row["chegada"].isoformat() if row["chegada"] else None
    if "saida" in item:
        item["saida"] = row["saida"].isoformat() if row["saida"] else None
    if "rota_geojson" in item:
        geojson = item.pop("rota_geojson")
        item["rota_coordenadas"] = geojson_para_coordenadas_lat_lon(geojson)
    return item


def _converter_wkt_ou_400(coordenadas: list[list[float]] | None) -> str | None:
    if coordenadas is None:
        return None
    try:
        return coordenadas_para_wkt_linestring(coordenadas)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get("")
async def listar_entregas(
    data: date | None = Query(default=None),
    motorista_id: UUID | None = Query(default=None),
    status_filtro: StatusEntrega | None = Query(default=None, alias="status"),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Lista entregas do dia com linha do tempo e rota planejada."""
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
        "cores_paleta": list(CORES_ROTAS),
        "entregas": entregas,
    }


@router.post("/calcular-rotas")
async def calcular_rotas_entrega(
    dados: CalcularRotasEntrada,
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Calcula até 3 rotas alternativas (OSRM) entre a origem (ou base da empresa) e o cliente."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res_cli = await sessao.execute(
            SQL_BUSCAR_CLIENTE_COORDS, {"cliente_id": str(dados.cliente_id)}
        )
        cliente = res_cli.mappings().first()
        if cliente is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cliente não encontrado.",
            )

        origem_lat = dados.origem_lat
        origem_lon = dados.origem_lon
        origem_nome = "Ponto personalizado"

        if origem_lat is None or origem_lon is None:
            res_emp = await sessao.execute(SQL_BUSCAR_BASE_EMPRESA)
            emp = res_emp.mappings().first()
            if emp is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cadastre o endereço fixo da empresa ou informe o ponto de partida.",
                )
            origem_lat = float(emp["latitude"])
            origem_lon = float(emp["longitude"])
            origem_nome = str(emp["nome"])

    try:
        rotas = await calcular_alternativas_osrm(
            origem_lat=float(origem_lat),
            origem_lon=float(origem_lon),
            destino_lat=float(cliente["latitude"]),
            destino_lon=float(cliente["longitude"]),
            max_rotas=3,
        )
    except ErroCalculoRota as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return {
        "origem": {
            "nome": origem_nome,
            "latitude": float(origem_lat),
            "longitude": float(origem_lon),
        },
        "destino": {
            "cliente_id": str(cliente["id"]),
            "nome": str(cliente["nome"]),
            "latitude": float(cliente["latitude"]),
            "longitude": float(cliente["longitude"]),
        },
        "rotas": rotas,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def criar_entrega(
    dados: EntregaCriar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Cadastra uma nova entrega para um cliente e motorista (com rota planejada opcional)."""
    rota_wkt = _converter_wkt_ou_400(dados.rota_coordenadas)

    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        cor_rota = dados.cor_rota
        if rota_wkt and not cor_rota:
            res_cores = await sessao.execute(
                SQL_CORES_EM_USO_DIA, {"data_ref": dados.data}
            )
            cores_usadas = {row["cor_rota"] for row in res_cores.mappings().all()}
            cor_rota = escolher_cor_disponivel(cores_usadas)

        try:
            res = await sessao.execute(
                SQL_INSERIR_ENTREGA,
                {
                    "cliente_id": str(dados.cliente_id),
                    "motorista_id": str(dados.motorista_id),
                    "data": dados.data,
                    "nota": dados.nota.strip() if dados.nota else None,
                    "ordem": dados.ordem,
                    "origem_nome": (
                        dados.origem_nome.strip() if dados.origem_nome else None
                    ),
                    "origem_lat": dados.origem_lat,
                    "origem_lon": dados.origem_lon,
                    "rota_nome": dados.rota_nome.strip() if dados.rota_nome else None,
                    "rota_distancia_m": dados.rota_distancia_m,
                    "rota_duracao_seg": dados.rota_duracao_seg,
                    "rota_wkt": rota_wkt,
                    "cor_rota": cor_rota,
                    "tolerancia_desvio_m": dados.tolerancia_desvio_m,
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
    """Atualiza status, dados ou rota planejada de uma entrega."""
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

        origem_nome = (
            dados.origem_nome.strip()
            if dados.origem_nome is not None
            else atual.get("origem_nome")
        )
        origem_lat = (
            dados.origem_lat
            if dados.origem_lat is not None
            else atual.get("origem_lat")
        )
        origem_lon = (
            dados.origem_lon
            if dados.origem_lon is not None
            else atual.get("origem_lon")
        )
        rota_nome = (
            dados.rota_nome.strip()
            if dados.rota_nome is not None
            else atual.get("rota_nome")
        )
        rota_distancia_m = (
            dados.rota_distancia_m
            if dados.rota_distancia_m is not None
            else atual.get("rota_distancia_m")
        )
        rota_duracao_seg = (
            dados.rota_duracao_seg
            if dados.rota_duracao_seg is not None
            else atual.get("rota_duracao_seg")
        )

        trocou_rota = dados.rota_coordenadas is not None
        rota_wkt = (
            _converter_wkt_ou_400(dados.rota_coordenadas)
            if trocou_rota
            else atual.get("rota_wkt")
        )
        cor_rota = dados.cor_rota if dados.cor_rota is not None else atual.get("cor_rota")
        if rota_wkt and not cor_rota:
            res_cores = await sessao.execute(
                SQL_CORES_EM_USO_DIA, {"data_ref": data_entrega}
            )
            cores_usadas = {row["cor_rota"] for row in res_cores.mappings().all()}
            cor_rota = escolher_cor_disponivel(cores_usadas)

        tolerancia = (
            dados.tolerancia_desvio_m
            if dados.tolerancia_desvio_m is not None
            else (atual.get("tolerancia_desvio_m") or TOLERANCIA_DESVIO_PADRAO_M)
        )
        resetar_desvio = trocou_rota or status_novo in ("concluida", "cancelada")

        res_upd = await sessao.execute(
            SQL_ATUALIZAR_ENTREGA,
            {
                "entrega_id": str(entrega_id),
                "motorista_id": motorista_id,
                "data": data_entrega,
                "nota": nota,
                "ordem": ordem,
                "status": status_novo,
                "origem_nome": origem_nome,
                "origem_lat": origem_lat,
                "origem_lon": origem_lon,
                "rota_nome": rota_nome,
                "rota_distancia_m": rota_distancia_m,
                "rota_duracao_seg": rota_duracao_seg,
                "rota_wkt": rota_wkt,
                "cor_rota": cor_rota,
                "tolerancia_desvio_m": tolerancia,
                "resetar_desvio": resetar_desvio,
            },
        )
        atualizada = _serializar_entrega(dict(res_upd.mappings().one()))
        await sessao.commit()
    return atualizada
