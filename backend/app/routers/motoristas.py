"""Rotas de cadastro e consulta de motoristas."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.auth import UsuarioAtual, exigir_admin, obter_usuario_atual
from app.core.db import obter_session_factory

router = APIRouter(prefix="/motoristas", tags=["motoristas"])


class MotoristaCriar(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    telefone: str | None = Field(default=None, max_length=40)
    ativo: bool = True


class MotoristaAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=200)
    telefone: str | None = Field(default=None, max_length=40)
    ativo: bool | None = None


SQL_LISTAR_MOTORISTAS = text(
    """
    select id::text as id, nome, telefone, ativo
    from motoristas
    where (:apenas_ativos = false or ativo = true)
    order by ativo desc, nome asc
    """
)

SQL_INSERIR_MOTORISTA = text(
    """
    insert into motoristas (nome, telefone, ativo)
    values (:nome, :telefone, :ativo)
    returning id::text as id, nome, telefone, ativo
    """
)

SQL_BUSCAR_MOTORISTA = text(
    """
    select id::text as id, nome, telefone, ativo
    from motoristas
    where id = cast(:motorista_id as uuid)
    limit 1
    """
)

SQL_ATUALIZAR_MOTORISTA = text(
    """
    update motoristas
    set nome = :nome, telefone = :telefone, ativo = :ativo
    where id = cast(:motorista_id as uuid)
    returning id::text as id, nome, telefone, ativo
    """
)


@router.get("")
async def listar_motoristas(
    apenas_ativos: bool = Query(default=False),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Lista motoristas cadastrados."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_LISTAR_MOTORISTAS, {"apenas_ativos": apenas_ativos}
        )
        motoristas = [dict(row) for row in res.mappings().all()]
    return {"motoristas": motoristas}


@router.post("", status_code=status.HTTP_201_CREATED)
async def criar_motorista(
    dados: MotoristaCriar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Cadastra um novo motorista."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_INSERIR_MOTORISTA,
            {
                "nome": dados.nome.strip(),
                "telefone": dados.telefone.strip() if dados.telefone else None,
                "ativo": dados.ativo,
            },
        )
        criado = dict(res.mappings().one())
        await sessao.commit()
    return criado


@router.patch("/{motorista_id}")
async def atualizar_motorista(
    motorista_id: UUID,
    dados: MotoristaAtualizar,
    _usuario: UsuarioAtual = Depends(exigir_admin),
) -> dict[str, Any]:
    """Atualiza os dados de um motorista existente."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res_atual = await sessao.execute(
            SQL_BUSCAR_MOTORISTA, {"motorista_id": str(motorista_id)}
        )
        atual = res_atual.mappings().first()
        if atual is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Motorista não encontrado.",
            )

        nome = dados.nome.strip() if dados.nome is not None else atual["nome"]
        telefone = (
            dados.telefone.strip()
            if dados.telefone is not None
            else atual["telefone"]
        )
        ativo = dados.ativo if dados.ativo is not None else bool(atual["ativo"])

        res_upd = await sessao.execute(
            SQL_ATUALIZAR_MOTORISTA,
            {
                "motorista_id": str(motorista_id),
                "nome": nome,
                "telefone": telefone,
                "ativo": ativo,
            },
        )
        atualizado = dict(res_upd.mappings().one())
        await sessao.commit()
    return atualizado
