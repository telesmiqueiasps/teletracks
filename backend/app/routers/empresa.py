"""Rotas de configuração do endereço fixo da empresa (ponto de partida padrão das entregas)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.auth import UsuarioAtual, exigir_admin, obter_usuario_atual
from app.core.db import obter_session_factory

router = APIRouter(prefix="/empresa", tags=["empresa"])


class EmpresaConfigSalvar(BaseModel):
    """Payload para salvar o endereço fixo da base/empresa."""

    nome: str = Field(min_length=2, max_length=200)
    endereco: str | None = Field(default=None, max_length=400)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


SQL_BUSCAR_EMPRESA = text(
    """
    select
      nome,
      endereco,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude,
      atualizado_em
    from empresa_config
    where id = 1
    limit 1
    """
)

SQL_SALVAR_EMPRESA = text(
    """
    insert into empresa_config (id, nome, endereco, local, atualizado_em)
    values (
      1,
      :nome,
      :endereco,
      ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326)::geography,
      now()
    )
    on conflict (id) do update
    set
      nome = excluded.nome,
      endereco = excluded.endereco,
      local = excluded.local,
      atualizado_em = now()
    returning
      nome,
      endereco,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude,
      atualizado_em
    """
)


def _serializar_empresa(linha: dict[str, Any] | None) -> dict[str, Any] | None:
    if linha is None:
        return None
    return {
        "nome": linha["nome"],
        "endereco": linha.get("endereco"),
        "latitude": float(linha["latitude"]),
        "longitude": float(linha["longitude"]),
        "atualizado_em": (
            linha["atualizado_em"].isoformat()
            if linha.get("atualizado_em")
            else None
        ),
    }


@router.get("")
async def obter_empresa(
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Retorna o endereço fixo da empresa (ou null se ainda não configurado)."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(SQL_BUSCAR_EMPRESA)
        linha = res.mappings().first()

    return {"empresa": _serializar_empresa(dict(linha) if linha else None)}


@router.put("")
async def salvar_empresa(
    dados: EmpresaConfigSalvar,
    _admin: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Cadastra ou atualiza o endereço fixo da empresa (somente admin)."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_SALVAR_EMPRESA,
            {
                "nome": dados.nome.strip(),
                "endereco": dados.endereco.strip() if dados.endereco else None,
                "latitude": dados.latitude,
                "longitude": dados.longitude,
            },
        )
        linha = dict(res.mappings().one())
        await sessao.commit()

    return {"empresa": _serializar_empresa(linha)}
