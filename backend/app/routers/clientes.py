"""Rotas de cadastro e consulta de clientes (pontos de entrega e cercas)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.auth import UsuarioAtual, exigir_admin, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory

router = APIRouter(prefix="/clientes", tags=["clientes"])


class ClienteCriar(BaseModel):
    """Dados para cadastrar um novo cliente."""

    nome: str = Field(min_length=1, max_length=200)
    endereco: str | None = Field(default=None, max_length=400)
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    raio_m: int | None = Field(default=None, ge=30, le=10000)
    ativo: bool = True


class ClienteAtualizar(BaseModel):
    """Dados parciais para atualizar um cliente existente."""

    nome: str | None = Field(default=None, min_length=1, max_length=200)
    endereco: str | None = Field(default=None, max_length=400)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    raio_m: int | None = Field(default=None, ge=30, le=10000)
    ativo: bool | None = None


SQL_LISTAR_CLIENTES = text(
    """
    select
      id::text as id,
      nome,
      endereco,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude,
      raio_m,
      ativo
    from clientes
    where (:apenas_ativos = false or ativo = true)
    order by ativo desc, nome asc
    """
)

SQL_INSERIR_CLIENTE = text(
    """
    insert into clientes (nome, endereco, local, raio_m, ativo)
    values (
      :nome,
      :endereco,
      ST_SetSRID(
        ST_MakePoint(
          cast(:longitude as double precision),
          cast(:latitude as double precision)
        ),
        4326
      )::geography,
      :raio_m,
      :ativo
    )
    returning
      id::text as id,
      nome,
      endereco,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude,
      raio_m,
      ativo
    """
)

SQL_BUSCAR_CLIENTE = text(
    """
    select
      id::text as id,
      nome,
      endereco,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude,
      raio_m,
      ativo
    from clientes
    where id = cast(:cliente_id as uuid)
    limit 1
    """
)

SQL_ATUALIZAR_CLIENTE = text(
    """
    update clientes
    set
      nome = :nome,
      endereco = :endereco,
      local = ST_SetSRID(
        ST_MakePoint(
          cast(:longitude as double precision),
          cast(:latitude as double precision)
        ),
        4326
      )::geography,
      raio_m = :raio_m,
      ativo = :ativo
    where id = cast(:cliente_id as uuid)
    returning
      id::text as id,
      nome,
      endereco,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude,
      raio_m,
      ativo
    """
)


@router.get("")
async def listar_clientes(
    apenas_ativos: bool = Query(default=False),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Lista os clientes cadastrados com coordenadas e raio da cerca."""
    config = obter_config()
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_LISTAR_CLIENTES, {"apenas_ativos": apenas_ativos}
        )
        clientes = [dict(row) for row in res.mappings().all()]

    return {
        "raio_padrao_m": config.raio_padrao_m,
        "clientes": clientes,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def criar_cliente(
    dados: ClienteCriar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Cadastra um novo cliente com ponto geográfico e raio de cerca."""
    config = obter_config()
    raio_m = dados.raio_m if dados.raio_m is not None else config.raio_padrao_m

    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_INSERIR_CLIENTE,
            {
                "nome": dados.nome.strip(),
                "endereco": dados.endereco.strip() if dados.endereco else None,
                "latitude": dados.latitude,
                "longitude": dados.longitude,
                "raio_m": raio_m,
                "ativo": dados.ativo,
            },
        )
        criado = dict(res.mappings().one())
        await sessao.commit()

    return criado


@router.patch("/{cliente_id}")
async def atualizar_cliente(
    cliente_id: UUID,
    dados: ClienteAtualizar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Atualiza nome, endereço, coordenadas, raio ou status ativo de um cliente."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res_atual = await sessao.execute(
            SQL_BUSCAR_CLIENTE, {"cliente_id": str(cliente_id)}
        )
        atual = res_atual.mappings().first()
        if atual is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cliente não encontrado.",
            )

        nome = dados.nome.strip() if dados.nome is not None else atual["nome"]
        endereco = (
            dados.endereco.strip()
            if dados.endereco is not None
            else atual["endereco"]
        )
        latitude = (
            dados.latitude
            if dados.latitude is not None
            else float(atual["latitude"])
        )
        longitude = (
            dados.longitude
            if dados.longitude is not None
            else float(atual["longitude"])
        )
        raio_m = dados.raio_m if dados.raio_m is not None else int(atual["raio_m"])
        ativo = dados.ativo if dados.ativo is not None else bool(atual["ativo"])

        res_upd = await sessao.execute(
            SQL_ATUALIZAR_CLIENTE,
            {
                "cliente_id": str(cliente_id),
                "nome": nome,
                "endereco": endereco,
                "latitude": latitude,
                "longitude": longitude,
                "raio_m": raio_m,
                "ativo": ativo,
            },
        )
        atualizado = dict(res_upd.mappings().one())
        await sessao.commit()

    return atualizado
