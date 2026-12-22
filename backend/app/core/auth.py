"""Autenticação do painel via Supabase Auth (com modo dev opcional)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text

from app.core.config import obter_config
from app.core.db import obter_session_factory

logger = logging.getLogger(__name__)

_esquema_bearer = HTTPBearer(auto_error=False)

SQL_BUSCAR_USUARIO = text(
    """
    select id::text as id, nome, papel
    from usuarios
    where id = cast(:usuario_id as uuid)
    limit 1
    """
)


@dataclass(frozen=True, slots=True)
class UsuarioAtual:
    """Usuário autenticado que está chamando a API do painel."""

    id: str
    nome: str
    papel: str


async def _validar_token_supabase(token: str) -> str:
    """Valida o JWT junto ao Supabase Auth e retorna o UUID do usuário."""
    config = obter_config()
    if not config.supabase_url or not config.supabase_anon_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase Auth não configurado no servidor.",
        )

    url = f"{config.supabase_url.rstrip('/')}/auth/v1/user"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "apikey": config.supabase_anon_key,
                },
            )
    except httpx.HTTPError as exc:
        logger.warning("Erro ao consultar Supabase Auth: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Não foi possível validar a sessão no momento.",
        ) from exc

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de acesso inválido ou expirado.",
        )

    dados = resp.json()
    usuario_id = dados.get("id")
    if not usuario_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token sem identificador de usuário.",
        )
    return str(usuario_id)


async def obter_usuario_atual(
    credenciais: HTTPAuthorizationCredentials | None = Depends(_esquema_bearer),
) -> UsuarioAtual:
    """Retorna o usuário autenticado (ou usuário dev quando AUTH_DESABILITADA=true)."""
    config = obter_config()
    if config.auth_desabilitada:
        return UsuarioAtual(
            id="00000000-0000-0000-0000-000000000000",
            nome="Desenvolvimento (sem login)",
            papel="admin",
        )

    if credenciais is None or not credenciais.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticação obrigatória.",
        )

    usuario_id = await _validar_token_supabase(credenciais.credentials)

    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(SQL_BUSCAR_USUARIO, {"usuario_id": usuario_id})
        linha = res.mappings().first()

    if linha is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Usuário sem permissão cadastrada no painel.",
        )

    return UsuarioAtual(
        id=str(linha["id"]),
        nome=str(linha["nome"]),
        papel=str(linha["papel"]),
    )


async def exigir_admin(
    usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> UsuarioAtual:
    """Exige que o usuário autenticado tenha papel 'admin'."""
    if usuario.papel != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Ação restrita a administradores.",
        )
    return usuario
