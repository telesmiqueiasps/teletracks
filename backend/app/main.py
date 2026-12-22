"""Ponto de entrada da API FastAPI do Rastreio de Entregas."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import obter_config
from app.core.db import encerrar_conexao_banco, verificar_conexao_banco
from app.core.logging import configurar_logs
from app.routers.alertas import router as alertas_router
from app.routers.auth import router as auth_router
from app.routers.clientes import router as clientes_router
from app.routers.dispositivos import router as dispositivos_router
from app.routers.empresa import router as empresa_router
from app.routers.entregas import router as entregas_router
from app.routers.ingest import router as ingest_router
from app.routers.mapa import router as mapa_router
from app.routers.motoristas import router as motoristas_router
from app.routers.relatorios import router as relatorios_router
from app.routers.visitas import router as visitas_router
from app.services.verificador import loop_verificador


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Gerencia inicialização e encerramento dos recursos da aplicação."""
    configurar_logs()
    parar_verificador = asyncio.Event()
    tarefa_verificador = asyncio.create_task(loop_verificador(parar_verificador))
    try:
        yield
    finally:
        parar_verificador.set()
        tarefa_verificador.cancel()
        try:
            await tarefa_verificador
        except asyncio.CancelledError:
            pass
        await encerrar_conexao_banco()


def criar_app() -> FastAPI:
    """Cria e configura a instância da aplicação FastAPI."""
    config = obter_config()

    aplicacao = FastAPI(
        title="Rastreio de Entregas",
        version="0.1.0",
        lifespan=lifespan,
    )

    aplicacao.add_middleware(
        CORSMiddleware,
        allow_origins=config.lista_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @aplicacao.get("/health", tags=["sistema"])
    async def health() -> JSONResponse:
        """Verifica se a API está ativa e se o banco de dados responde."""
        banco_ok = await verificar_conexao_banco()
        status_code = 200 if banco_ok else 503
        conteudo = {
            "status": "ok" if banco_ok else "degradado",
            "banco": "conectado" if banco_ok else "indisponivel",
            "timezone": config.timezone,
        }
        return JSONResponse(status_code=status_code, content=conteudo)

    aplicacao.include_router(auth_router)
    aplicacao.include_router(ingest_router)
    aplicacao.include_router(mapa_router)
    aplicacao.include_router(clientes_router)
    aplicacao.include_router(visitas_router)
    aplicacao.include_router(motoristas_router)
    aplicacao.include_router(dispositivos_router)
    aplicacao.include_router(empresa_router)
    aplicacao.include_router(entregas_router)
    aplicacao.include_router(alertas_router)
    aplicacao.include_router(relatorios_router)

    return aplicacao


app = criar_app()
