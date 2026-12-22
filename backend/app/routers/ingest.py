"""Rota de recebimento de posições GPS enviadas pelo Traccar Client."""

from __future__ import annotations

import json
import logging
import secrets
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import obter_config
from app.core.db import obter_session_factory
from app.services.deteccao import processar_geofence_dispositivo
from app.services.notificacoes import (
    despachar_mensagens_telegram,
    registrar_alerta_bateria_baixa,
)
from app.services.traccar_parser import (
    ErroParsePosicao,
    PosicaoRecebida,
    parse_form_urlencoded,
    parse_formato_a,
    parse_formato_b,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ingest"])

SQL_BUSCAR_DISPOSITIVO = text(
    """
    select
      d.id::text as id,
      d.motorista_id::text as motorista_id,
      coalesce(m.nome, d.identificador) as rotulo,
      d.ultimo_fix,
      d.bateria
    from dispositivos d
    left join motoristas m on m.id = d.motorista_id
    where d.identificador = :identificador
    limit 1
    """
)

SQL_INSERIR_POSICAO = text(
    """
    insert into posicoes (
      dispositivo_id,
      fix_time,
      local,
      precisao_m,
      velocidade_kmh,
      direcao,
      bateria
    )
    values (
      :dispositivo_id,
      :fix_time,
      ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
      :precisao_m,
      :velocidade_kmh,
      :direcao,
      :bateria
    )
    on conflict (dispositivo_id, fix_time) do nothing
    returning id
    """
)

SQL_ATUALIZAR_DISPOSITIVO = text(
    """
    update dispositivos
    set
      ultimo_recebimento = now(),
      ultima_posicao = case
        when ultimo_fix is null or cast(:fix_time as timestamptz) > ultimo_fix
          then ST_SetSRID(
            ST_MakePoint(
              cast(:lon as double precision),
              cast(:lat as double precision)
            ),
            4326
          )::geography
        else ultima_posicao
      end,
      ultimo_fix = case
        when ultimo_fix is null or cast(:fix_time as timestamptz) > ultimo_fix
          then cast(:fix_time as timestamptz)
        else ultimo_fix
      end,
      bateria = case
        when ultimo_fix is null or cast(:fix_time as timestamptz) > ultimo_fix
          then coalesce(cast(:bateria as integer), bateria)
        else bateria
      end
    where id = :dispositivo_id
    """
)


def _extrair_posicoes(
    request: Request, corpo_bruto: bytes
) -> list[PosicaoRecebida]:
    """Identifica o formato (A ou B) e faz o parse das posições recebidas."""
    content_type = request.headers.get("content-type", "").lower()
    corpo_limpo = corpo_bruto.strip()

    if "application/json" in content_type or corpo_limpo.startswith(b"{"):
        try:
            payload = json.loads(corpo_limpo.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ErroParsePosicao(f"JSON inválido: {exc}") from exc
        return parse_formato_b(payload)

    parametros: dict[str, Any] = dict(request.query_params)
    if corpo_limpo:
        parametros.update(parse_form_urlencoded(corpo_bruto))

    if not parametros:
        raise ErroParsePosicao("Requisição sem parâmetros ou corpo.")

    return parse_formato_a(parametros)


async def gravar_posicoes(
    sessao: AsyncSession,
    posicoes: list[PosicaoRecebida],
    precisao_maxima_m: int,
) -> dict[str, Any]:
    """Grava as posições no banco, atualiza o dispositivo e avalia geofence."""
    identificador = posicoes[0].identificador
    resultado_disp = await sessao.execute(
        SQL_BUSCAR_DISPOSITIVO, {"identificador": identificador}
    )
    linha_disp = resultado_disp.mappings().first()

    if linha_disp is None:
        logger.warning(
            "Aparelho desconhecido ignorado em /ingest: identificador=%s",
            identificador,
        )
        return {"status": "ignorado", "motivo": "aparelho_desconhecido"}

    dispositivo_id = str(linha_disp["id"])
    motorista_id = (
        str(linha_disp["motorista_id"]) if linha_disp.get("motorista_id") else None
    )
    rotulo_aparelho = str(linha_disp.get("rotulo") or identificador)
    ultimo_fix_anterior = linha_disp.get("ultimo_fix")
    bateria_anterior = linha_disp.get("bateria")

    inseridas = 0
    duplicadas = 0
    imprecisas = 0
    posicoes_inseridas: list[PosicaoRecebida] = []
    mensagens_telegram: list[str] = []

    for pos in posicoes:
        if pos.precisao_m is not None and pos.precisao_m > precisao_maxima_m:
            imprecisas += 1
            logger.debug(
                "Posição imprecisa gravada (não será usada na detecção): "
                "identificador=%s precisao_m=%.1f limite_m=%d",
                identificador,
                pos.precisao_m,
                precisao_maxima_m,
            )

        res_insert = await sessao.execute(
            SQL_INSERIR_POSICAO,
            {
                "dispositivo_id": dispositivo_id,
                "fix_time": pos.fix_time,
                "lon": pos.longitude,
                "lat": pos.latitude,
                "precisao_m": pos.precisao_m,
                "velocidade_kmh": pos.velocidade_kmh,
                "direcao": pos.direcao,
                "bateria": pos.bateria,
            },
        )
        if res_insert.scalar_one_or_none() is not None:
            inseridas += 1
            posicoes_inseridas.append(pos)
        else:
            duplicadas += 1

        await sessao.execute(
            SQL_ATUALIZAR_DISPOSITIVO,
            {
                "dispositivo_id": dispositivo_id,
                "fix_time": pos.fix_time,
                "lon": pos.longitude,
                "lat": pos.latitude,
                "bateria": pos.bateria,
            },
        )

        if pos.bateria is not None:
            msg_bat = await registrar_alerta_bateria_baixa(
                sessao=sessao,
                dispositivo_id=dispositivo_id,
                rotulo_aparelho=rotulo_aparelho,
                bateria_atual=pos.bateria,
                bateria_anterior=bateria_anterior,
                ocorrido_em=pos.fix_time,
            )
            if msg_bat:
                mensagens_telegram.append(msg_bat)
            bateria_anterior = pos.bateria

    if posicoes_inseridas:
        msgs_geo = await processar_geofence_dispositivo(
            sessao=sessao,
            dispositivo_id=dispositivo_id,
            motorista_id=motorista_id,
            ultimo_fix_anterior=ultimo_fix_anterior,
            posicoes=posicoes_inseridas,
            config=obter_config(),
            rotulo_aparelho=rotulo_aparelho,
        )
        mensagens_telegram.extend(msgs_geo)

    await sessao.commit()
    if mensagens_telegram:
        await despachar_mensagens_telegram(mensagens_telegram)
    return {
        "status": "ok",
        "recebidas": len(posicoes),
        "inseridas": inseridas,
        "duplicadas": duplicadas,
        "imprecisas": imprecisas,
    }


@router.api_route("/ingest/{token}", methods=["POST", "GET"])
@router.api_route("/ingest/{token}/", methods=["POST", "GET"], include_in_schema=False)
async def receber_posicao(token: str, request: Request) -> JSONResponse:
    """Recebe posições do Traccar Client nos formatos A (query/form) e B (JSON)."""
    config = obter_config()

    if not config.ingest_token or not secrets.compare_digest(
        token, config.ingest_token
    ):
        logger.warning("Tentativa de acesso a /ingest com token inválido.")
        return JSONResponse(
            status_code=401, content={"detalhe": "Token inválido."}
        )

    corpo_bruto = await request.body()

    if config.debug:
        logger.debug(
            "Payload bruto /ingest | metodo=%s | content_type=%s | query=%s | corpo=%s",
            request.method,
            request.headers.get("content-type", ""),
            dict(request.query_params),
            corpo_bruto.decode("utf-8", errors="replace"),
        )

    try:
        posicoes = _extrair_posicoes(request, corpo_bruto)
    except ErroParsePosicao as exc:
        logger.warning("Dado inválido recebido em /ingest: %s", exc)
        return JSONResponse(
            status_code=200,
            content={"status": "ignorado", "motivo": "dado_invalido"},
        )

    try:
        session_factory = obter_session_factory()
        async with session_factory() as sessao:
            try:
                resultado = await gravar_posicoes(
                    sessao=sessao,
                    posicoes=posicoes,
                    precisao_maxima_m=config.precisao_maxima_m,
                )
            except Exception:
                await sessao.rollback()
                raise
    except Exception:
        logger.exception("Erro ao gravar posição no banco de dados.")
        return JSONResponse(
            status_code=503,
            content={"detalhe": "Erro ao gravar posição no banco de dados."},
        )

    return JSONResponse(status_code=200, content=resultado)
