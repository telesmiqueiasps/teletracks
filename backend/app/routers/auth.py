"""Rotas de autenticação do painel (login, renovação de token e usuário atual)."""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.auth import SQL_BUSCAR_USUARIO, UsuarioAtual, obter_usuario_atual
from app.core.config import obter_config
from app.core.db import obter_session_factory

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["autenticacao"])


class LoginEntrada(BaseModel):
    """Credenciais enviadas pela tela de login."""

    email: str = Field(min_length=3, max_length=254)
    senha: str = Field(min_length=1, max_length=256)


class RefreshEntrada(BaseModel):
    """Token de renovação de sessão."""

    refresh_token: str = Field(min_length=1, max_length=2048)


class UsuarioResposta(BaseModel):
    """Dados básicos do usuário autenticado."""

    id: str
    nome: str
    papel: str
    auth_desabilitada: bool = False


class SessaoResposta(BaseModel):
    """Resposta de login ou renovação de sessão."""

    access_token: str
    refresh_token: str | None = None
    expires_in: int | None = None
    usuario: UsuarioResposta


async def _buscar_usuario_painel(usuario_id: str) -> UsuarioResposta:
    """Busca o usuário cadastrado na tabela usuarios; rejeita se não tiver permissão."""
    session_factory = obter_session_factory()
    async with session_factory() as sessao:
        res = await sessao.execute(SQL_BUSCAR_USUARIO, {"usuario_id": usuario_id})
        linha = res.mappings().first()

    if linha is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Usuário autenticado, mas sem permissão cadastrada no painel.",
        )

    return UsuarioResposta(
        id=str(linha["id"]),
        nome=str(linha["nome"]),
        papel=str(linha["papel"]),
        auth_desabilitada=False,
    )


async def _chamar_supabase_token(grant_type: str, payload: dict[str, str]) -> dict:
    """Envia requisição ao endpoint de token do Supabase Auth."""
    config = obter_config()
    if not config.supabase_url or not config.supabase_anon_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase Auth não configurado no servidor.",
        )

    url = f"{config.supabase_url.rstrip('/')}/auth/v1/token"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                url,
                params={"grant_type": grant_type},
                headers={
                    "apikey": config.supabase_anon_key,
                    "Content-Type": "application/json",
                },
                json=payload,
            )
    except httpx.HTTPError as exc:
        logger.warning("Erro ao comunicar com Supabase Auth: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Não foi possível conectar ao serviço de autenticação.",
        ) from exc

    if resp.status_code != 200:
        detalhe = (
            "E-mail ou senha inválidos."
            if grant_type == "password"
            else "Sessão expirada. Faça login novamente."
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detalhe)

    return resp.json()


@router.post("/login", response_model=SessaoResposta)
async def fazer_login(entrada: LoginEntrada) -> SessaoResposta:
    """Autentica o usuário via Supabase Auth e valida o papel no painel."""
    config = obter_config()
    if config.auth_desabilitada:
        return SessaoResposta(
            access_token="dev-sem-auth",
            refresh_token=None,
            expires_in=3600,
            usuario=UsuarioResposta(
                id="00000000-0000-0000-0000-000000000000",
                nome="Desenvolvimento (sem login)",
                papel="admin",
                auth_desabilitada=True,
            ),
        )

    dados = await _chamar_supabase_token(
        "password",
        {"email": entrada.email.strip(), "password": entrada.senha},
    )

    access_token = dados.get("access_token")
    user_info = dados.get("user") or {}
    usuario_id = user_info.get("id")
    if not access_token or not usuario_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Resposta inválida do serviço de autenticação.",
        )

    usuario = await _buscar_usuario_painel(str(usuario_id))
    return SessaoResposta(
        access_token=str(access_token),
        refresh_token=dados.get("refresh_token"),
        expires_in=dados.get("expires_in"),
        usuario=usuario,
    )


@router.post("/refresh", response_model=SessaoResposta)
async def renovar_sessao(entrada: RefreshEntrada) -> SessaoResposta:
    """Renova o access_token usando o refresh_token do Supabase Auth."""
    config = obter_config()
    if config.auth_desabilitada:
        return SessaoResposta(
            access_token="dev-sem-auth",
            refresh_token=None,
            expires_in=3600,
            usuario=UsuarioResposta(
                id="00000000-0000-0000-0000-000000000000",
                nome="Desenvolvimento (sem login)",
                papel="admin",
                auth_desabilitada=True,
            ),
        )

    dados = await _chamar_supabase_token(
        "refresh_token",
        {"refresh_token": entrada.refresh_token.strip()},
    )

    access_token = dados.get("access_token")
    user_info = dados.get("user") or {}
    usuario_id = user_info.get("id")
    if not access_token or not usuario_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão expirada. Faça login novamente.",
        )

    usuario = await _buscar_usuario_painel(str(usuario_id))
    return SessaoResposta(
        access_token=str(access_token),
        refresh_token=dados.get("refresh_token"),
        expires_in=dados.get("expires_in"),
        usuario=usuario,
    )


@router.get("/me", response_model=UsuarioResposta)
async def usuario_logado(
    usuario: UsuarioAtual = Depends(obter_usuario_atual),
) -> UsuarioResposta:
    """Retorna os dados do usuário atualmente autenticado."""
    config = obter_config()
    return UsuarioResposta(
        id=usuario.id,
        nome=usuario.nome,
        papel=usuario.papel,
        auth_desabilitada=config.auth_desabilitada,
    )
