"""Rotas de consulta e leitura de alertas do painel."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import text

from app.core.auth import UsuarioAtual, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory

router = APIRouter(prefix="/alertas", tags=["alertas"])


class AlertaAtualizar(BaseModel):
    lido: bool = True


SQL_LISTAR_ALERTAS = text(
    """
    select
      a.id,
      a.tipo,
      a.dispositivo_id::text as dispositivo_id,
      d.identificador as dispositivo_identificador,
      m.nome as motorista_nome,
      a.visita_id::text as visita_id,
      a.mensagem,
      a.ocorrido_em,
      a.criado_em,
      a.lido
    from alertas a
    left join dispositivos d on d.id = a.dispositivo_id
    left join motoristas m on m.id = d.motorista_id
    where (:apenas_nao_lidos = false or a.lido = false)
    order by a.criado_em desc
    limit :limite
    """
)

SQL_MARCAR_ALERTA = text(
    """
    update alertas
    set lido = :lido
    where id = :alerta_id
    returning id, tipo, mensagem, ocorrido_em, criado_em, lido
    """
)

SQL_MARCAR_TODOS_LIDOS = text(
    """
    update alertas
    set lido = true
    where lido = false
    """
)


@router.get("")
async def listar_alertas(
    apenas_nao_lidos: bool = Query(default=False),
    limite: int = Query(default=50, ge=1, le=200),
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Retorna os alertas mais recentes do painel."""
    config = obter_config()
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_LISTAR_ALERTAS,
            {"apenas_nao_lidos": apenas_nao_lidos, "limite": limite},
        )
        linhas = res.mappings().all()

    alertas = []
    nao_lidos = 0
    for row in linhas:
        item = dict(row)
        item["ocorrido_em"] = (
            row["ocorrido_em"].isoformat() if row["ocorrido_em"] else None
        )
        item["criado_em"] = (
            row["criado_em"].isoformat() if row["criado_em"] else None
        )
        if not item["lido"]:
            nao_lidos += 1
        alertas.append(item)

    return {
        "timezone": config.timezone,
        "nao_lidos": nao_lidos,
        "alertas": alertas,
    }


@router.patch("/{alerta_id}")
async def atualizar_alerta(
    alerta_id: int,
    dados: AlertaAtualizar,
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, Any]:
    """Marca um alerta específico como lido ou não lido."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(
            SQL_MARCAR_ALERTA, {"alerta_id": alerta_id, "lido": dados.lido}
        )
        linha = res.mappings().first()
        if linha is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Alerta não encontrado.",
            )
        await sessao.commit()

    item = dict(linha)
    item["ocorrido_em"] = (
        linha["ocorrido_em"].isoformat() if linha["ocorrido_em"] else None
    )
    item["criado_em"] = (
        linha["criado_em"].isoformat() if linha["criado_em"] else None
    )
    return item


@router.post("/marcar-todos-lidos")
async def marcar_todos_lidos(
    _usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> dict[str, str]:
    """Marca todos os alertas pendentes como lidos."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        await sessao.execute(SQL_MARCAR_TODOS_LIDOS)
        await sessao.commit()
    return {"status": "ok"}
