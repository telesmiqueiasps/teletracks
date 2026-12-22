"""Integração da máquina de estados de geofence com o banco de dados."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Configuracoes
from app.services.geofence import (
    ClienteCerca,
    EstadoVisita,
    EventoGeofence,
    PontoGps,
    avaliar_posicao,
)
from app.services.notificacoes import (
    registrar_alerta_desvio_rota,
    registrar_alerta_visita,
)
from app.services.rotas import (
    TOLERANCIA_DESVIO_PADRAO_M,
    avaliar_desvio_rota,
    geojson_para_coordenadas_lat_lon,
)
from app.services.traccar_parser import PosicaoRecebida

logger = logging.getLogger(__name__)

SQL_CLIENTES_ATIVOS = text(
    """
    select
      id::text as id,
      nome,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude,
      raio_m
    from clientes
    where ativo = true
    """
)

SQL_VISITAS_ABERTAS_DISPOSITIVO = text(
    """
    select
      id::text as id,
      cliente_id::text as cliente_id,
      entrega_id::text as entrega_id,
      estado,
      chegada,
      saida,
      pontos_fora,
      primeiro_fora
    from visitas
    where dispositivo_id = cast(:dispositivo_id as uuid)
      and saida is null
    """
)

SQL_INSERIR_VISITA = text(
    """
    insert into visitas (
      dispositivo_id,
      motorista_id,
      cliente_id,
      entrega_id,
      estado,
      chegada,
      saida,
      pontos_fora,
      primeiro_fora
    )
    values (
      cast(:dispositivo_id as uuid),
      cast(:motorista_id as uuid),
      cast(:cliente_id as uuid),
      cast(:entrega_id as uuid),
      :estado,
      cast(:chegada as timestamptz),
      cast(:saida as timestamptz),
      :pontos_fora,
      cast(:primeiro_fora as timestamptz)
    )
    returning id::text
    """
)

SQL_ATUALIZAR_VISITA = text(
    """
    update visitas
    set
      estado = :estado,
      entrega_id = coalesce(cast(:entrega_id as uuid), entrega_id),
      saida = cast(:saida as timestamptz),
      pontos_fora = :pontos_fora,
      primeiro_fora = cast(:primeiro_fora as timestamptz)
    where id = cast(:visita_id as uuid)
    """
)

SQL_APAGAR_VISITA = text(
    """
    delete from visitas
    where id = cast(:visita_id as uuid)
    """
)

SQL_BUSCAR_ENTREGA_PENDENTE = text(
    """
    select id::text as id
    from entregas
    where motorista_id = cast(:motorista_id as uuid)
      and cliente_id = cast(:cliente_id as uuid)
      and data = :data_local
      and status = 'pendente'
    order by ordem asc nulls last
    limit 1
    """
)

SQL_ATUALIZAR_STATUS_ENTREGA = text(
    """
    update entregas
    set status = :status
    where id = cast(:entrega_id as uuid)
      and status <> 'cancelada'
    """
)

SQL_MENOR_CHEGADA_AFETADA = text(
    """
    select min(chegada)
    from visitas
    where dispositivo_id = cast(:dispositivo_id as uuid)
      and (
        saida is null
        or saida >= cast(:desde as timestamptz)
        or chegada >= cast(:desde as timestamptz)
      )
    """
)

SQL_APAGAR_VISITAS_DESDE = text(
    """
    delete from visitas
    where dispositivo_id = cast(:dispositivo_id as uuid)
      and chegada >= cast(:desde as timestamptz)
      and id not in (
        select visita_id from alertas where visita_id is not null
      )
    """
)

SQL_POSICOES_PRECISAS_DESDE = text(
    """
    select
      fix_time,
      ST_Y(local::geometry) as latitude,
      ST_X(local::geometry) as longitude
    from posicoes
    where dispositivo_id = cast(:dispositivo_id as uuid)
      and fix_time >= cast(:desde as timestamptz)
      and (precisao_m is null or precisao_m <= :precisao_maxima_m)
    order by fix_time asc
    """
)

SQL_ENTREGA_COM_ROTA_ATIVA = text(
    """
    select
      e.id::text as id,
      c.nome as cliente_nome,
      ST_AsGeoJSON(e.rota_geom) as rota_geojson,
      e.tolerancia_desvio_m,
      e.pontos_fora_rota,
      e.em_desvio_rota
    from entregas e
    join clientes c on c.id = e.cliente_id
    where e.motorista_id = cast(:motorista_id as uuid)
      and e.data = :data_local
      and e.status = 'pendente'
      and e.rota_geom is not null
    order by e.ordem asc nulls last
    limit 1
    """
)

SQL_ATUALIZAR_DESVIO_ENTREGA = text(
    """
    update entregas
    set
      pontos_fora_rota = :pontos_fora_rota,
      em_desvio_rota = :em_desvio_rota
    where id = cast(:entrega_id as uuid)
    """
)


async def _verificar_desvio_rota_dispositivo(
    sessao: AsyncSession,
    dispositivo_id: str,
    motorista_id: str | None,
    rotulo_aparelho: str,
    pontos: list[PontoGps],
    timezone_nome: str,
) -> list[str]:
    """Avalia se o motorista saiu da rota planejada na entrega pendente do dia."""
    if not motorista_id or not pontos:
        return []

    data_local = pontos[-1].fix_time.astimezone(ZoneInfo(timezone_nome)).date()
    res = await sessao.execute(
        SQL_ENTREGA_COM_ROTA_ATIVA,
        {"motorista_id": motorista_id, "data_local": data_local},
    )
    entrega = res.mappings().first()
    if entrega is None:
        return []

    coordenadas = geojson_para_coordenadas_lat_lon(entrega.get("rota_geojson"))
    if not coordenadas or len(coordenadas) < 2:
        return []

    tolerancia_m = int(entrega.get("tolerancia_desvio_m") or TOLERANCIA_DESVIO_PADRAO_M)
    pontos_fora = int(entrega.get("pontos_fora_rota") or 0)
    em_desvio = bool(entrega.get("em_desvio_rota"))
    mensagens: list[str] = []

    for ponto in pontos:
        resultado = avaliar_desvio_rota(
            lat=ponto.latitude,
            lon=ponto.longitude,
            coordenadas=coordenadas,
            tolerancia_m=tolerancia_m,
            pontos_fora_atual=pontos_fora,
            em_desvio_atual=em_desvio,
        )
        pontos_fora = resultado.pontos_fora
        em_desvio = resultado.em_desvio
        if resultado.disparar_alerta:
            msg = await registrar_alerta_desvio_rota(
                sessao=sessao,
                dispositivo_id=dispositivo_id,
                rotulo_aparelho=rotulo_aparelho,
                cliente_nome=str(entrega["cliente_nome"]),
                distancia_m=resultado.distancia_m,
                ocorrido_em=ponto.fix_time,
            )
            mensagens.append(msg)

    await sessao.execute(
        SQL_ATUALIZAR_DESVIO_ENTREGA,
        {
            "entrega_id": entrega["id"],
            "pontos_fora_rota": pontos_fora,
            "em_desvio_rota": em_desvio,
        },
    )
    return mensagens


async def _buscar_entrega_para_visita(
    sessao: AsyncSession,
    motorista_id: str | None,
    cliente_id: str,
    chegada: datetime,
    timezone_nome: str,
) -> str | None:
    """Encontra a entrega pendente do dia para o mesmo motorista e cliente."""
    if not motorista_id:
        return None
    data_local = chegada.astimezone(ZoneInfo(timezone_nome)).date()
    res = await sessao.execute(
        SQL_BUSCAR_ENTREGA_PENDENTE,
        {
            "motorista_id": motorista_id,
            "cliente_id": cliente_id,
            "data_local": data_local,
        },
    )
    return res.scalar_one_or_none()


async def _aplicar_eventos_entrega(
    sessao: AsyncSession,
    eventos: tuple[EventoGeofence, ...],
    motorista_id: str | None,
    entrega_id: str | None,
    timezone_nome: str,
) -> str | None:
    """Atualiza status da entrega associada quando ocorre chegada ou saída."""
    entrega_atual = entrega_id
    for evento in eventos:
        if evento.aproximado:
            logger.info(
                "Horário aproximado detectado (%s) | cliente=%s chegada=%s saida=%s",
                evento.tipo,
                evento.cliente_id,
                evento.chegada.isoformat(),
                evento.saida.isoformat() if evento.saida else None,
            )

        if evento.tipo == "chegada":
            if entrega_atual is None:
                entrega_atual = await _buscar_entrega_para_visita(
                    sessao,
                    motorista_id,
                    evento.cliente_id,
                    evento.chegada,
                    timezone_nome,
                )
            if entrega_atual is not None:
                await sessao.execute(
                    SQL_ATUALIZAR_STATUS_ENTREGA,
                    {"entrega_id": entrega_atual, "status": "no_local"},
                )
        elif evento.tipo == "saida":
            if entrega_atual is not None:
                await sessao.execute(
                    SQL_ATUALIZAR_STATUS_ENTREGA,
                    {"entrega_id": entrega_atual, "status": "concluida"},
                )
    return entrega_atual


async def _carregar_clientes_ativos(sessao: AsyncSession) -> list[ClienteCerca]:
    res = await sessao.execute(SQL_CLIENTES_ATIVOS)
    return [
        ClienteCerca(
            id=str(row["id"]),
            nome=str(row["nome"]),
            latitude=float(row["latitude"]),
            longitude=float(row["longitude"]),
            raio_m=int(row["raio_m"]),
        )
        for row in res.mappings().all()
    ]


async def _carregar_visitas_abertas(
    sessao: AsyncSession, dispositivo_id: str
) -> dict[str, dict[str, Any]]:
    res = await sessao.execute(
        SQL_VISITAS_ABERTAS_DISPOSITIVO, {"dispositivo_id": dispositivo_id}
    )
    mapa: dict[str, dict[str, Any]] = {}
    for row in res.mappings().all():
        cid = str(row["cliente_id"])
        mapa[cid] = {
            "visita_id": str(row["id"]),
            "entrega_id": str(row["entrega_id"]) if row["entrega_id"] else None,
            "estado": EstadoVisita(
                cliente_id=cid,
                estado=str(row["estado"]),  # type: ignore[arg-type]
                chegada=row["chegada"],
                saida=row["saida"],
                pontos_fora=int(row["pontos_fora"]),
                primeiro_fora=row["primeiro_fora"],
            ),
        }
    return mapa


async def _processar_sequencia(
    sessao: AsyncSession,
    dispositivo_id: str,
    motorista_id: str | None,
    rotulo_aparelho: str,
    pontos: list[PontoGps],
    clientes: list[ClienteCerca],
    config: Configuracoes,
) -> list[str]:
    """Executa a máquina de estados em ordem cronológica e persiste visitas/alertas."""
    abertas = await _carregar_visitas_abertas(sessao, dispositivo_id)
    mensagens_telegram: list[str] = []

    for ponto in pontos:
        for cliente in clientes:
            registro = abertas.get(cliente.id)
            estado_anterior = registro["estado"] if registro else None
            visita_id = registro["visita_id"] if registro else None
            entrega_id = registro["entrega_id"] if registro else None

            resultado = avaliar_posicao(
                estado_atual=estado_anterior,
                cliente=cliente,
                ponto=ponto,
                min_permanencia_seg=config.min_permanencia_seg,
                margem_saida_m=config.margem_saida_m,
            )

            if resultado.eventos:
                entrega_id = await _aplicar_eventos_entrega(
                    sessao=sessao,
                    eventos=resultado.eventos,
                    motorista_id=motorista_id,
                    entrega_id=entrega_id,
                    timezone_nome=config.timezone,
                )

            novo = resultado.estado

            # Caso 1: não havia visita e continua sem visita
            if estado_anterior is None and novo is None:
                continue

            # Caso 2: havia candidata e foi descartada (passagem rápida)
            if estado_anterior is not None and novo is None:
                assert visita_id is not None
                await sessao.execute(SQL_APAGAR_VISITA, {"visita_id": visita_id})
                abertas.pop(cliente.id, None)
                continue

            # Caso 3: nova visita criada
            if estado_anterior is None and novo is not None:
                res_ins = await sessao.execute(
                    SQL_INSERIR_VISITA,
                    {
                        "dispositivo_id": dispositivo_id,
                        "motorista_id": motorista_id,
                        "cliente_id": cliente.id,
                        "entrega_id": entrega_id,
                        "estado": novo.estado,
                        "chegada": novo.chegada,
                        "saida": novo.saida,
                        "pontos_fora": novo.pontos_fora,
                        "primeiro_fora": novo.primeiro_fora,
                    },
                )
                visita_id = str(res_ins.scalar_one())
                if novo.saida is None:
                    abertas[cliente.id] = {
                        "visita_id": visita_id,
                        "entrega_id": entrega_id,
                        "estado": novo,
                    }
            else:
                # Caso 4: visita existente atualizada
                assert novo is not None and visita_id is not None
                if novo != estado_anterior or entrega_id != (
                    registro["entrega_id"] if registro else None
                ):
                    await sessao.execute(
                        SQL_ATUALIZAR_VISITA,
                        {
                            "visita_id": visita_id,
                            "estado": novo.estado,
                            "entrega_id": entrega_id,
                            "saida": novo.saida,
                            "pontos_fora": novo.pontos_fora,
                            "primeiro_fora": novo.primeiro_fora,
                        },
                    )
                    if novo.saida is not None:
                        abertas.pop(cliente.id, None)
                    else:
                        abertas[cliente.id] = {
                            "visita_id": visita_id,
                            "entrega_id": entrega_id,
                            "estado": novo,
                        }

            # Registra alertas de chegada e saída sem duplicar
            if resultado.eventos and visita_id is not None:
                for evento in resultado.eventos:
                    if evento.tipo == "chegada":
                        msg = f"Chegada em {cliente.nome}: {rotulo_aparelho}."
                    else:
                        dur_min = (
                            int(
                                (evento.saida - evento.chegada).total_seconds()
                                // 60
                            )
                            if evento.saida
                            else 0
                        )
                        msg = (
                            f"Saída de {cliente.nome}: {rotulo_aparelho} "
                            f"(permanência: {dur_min} min)."
                        )
                    criado = await registrar_alerta_visita(
                        sessao=sessao,
                        tipo=evento.tipo,
                        dispositivo_id=dispositivo_id,
                        visita_id=visita_id,
                        mensagem=msg,
                        ocorrido_em=evento.ocorrido_em,
                    )
                    if criado:
                        mensagens_telegram.append(msg)

    return mensagens_telegram


async def processar_geofence_dispositivo(
    sessao: AsyncSession,
    dispositivo_id: str,
    motorista_id: str | None,
    ultimo_fix_anterior: datetime | None,
    posicoes: list[PosicaoRecebida],
    config: Configuracoes,
    rotulo_aparelho: str = "",
) -> list[str]:
    """Processa geofence e retorna mensagens de alerta para envio opcional ao Telegram."""
    precisas = [
        PontoGps(fix_time=p.fix_time, latitude=p.latitude, longitude=p.longitude)
        for p in posicoes
        if p.precisao_m is None or p.precisao_m <= config.precisao_maxima_m
    ]
    if not precisas:
        return []

    clientes = await _carregar_clientes_ativos(sessao)
    if not clientes:
        return []

    rotulo = rotulo_aparelho or posicoes[0].identificador
    precisas.sort(key=lambda p: p.fix_time)
    menor_fix = precisas[0].fix_time

    # Se chegou ponto mais antigo que o último já processado, recalcula a partir dele
    if ultimo_fix_anterior is not None and menor_fix < ultimo_fix_anterior:
        res_min = await sessao.execute(
            SQL_MENOR_CHEGADA_AFETADA,
            {"dispositivo_id": dispositivo_id, "desde": menor_fix},
        )
        menor_chegada = res_min.scalar_one_or_none()
        inicio_recalculo = (
            min(menor_fix, menor_chegada) if menor_chegada is not None else menor_fix
        )

        logger.info(
            "Ponto atrasado recebido; recalculando visitas | dispositivo=%s desde=%s",
            dispositivo_id,
            inicio_recalculo.isoformat(),
        )

        await sessao.execute(
            SQL_APAGAR_VISITAS_DESDE,
            {"dispositivo_id": dispositivo_id, "desde": inicio_recalculo},
        )
        res_pos = await sessao.execute(
            SQL_POSICOES_PRECISAS_DESDE,
            {
                "dispositivo_id": dispositivo_id,
                "desde": inicio_recalculo,
                "precisao_maxima_m": config.precisao_maxima_m,
            },
        )
        pontos_replay = [
            PontoGps(
                fix_time=row["fix_time"],
                latitude=float(row["latitude"]),
                longitude=float(row["longitude"]),
            )
            for row in res_pos.mappings().all()
        ]
        mensagens = await _processar_sequencia(
            sessao=sessao,
            dispositivo_id=dispositivo_id,
            motorista_id=motorista_id,
            rotulo_aparelho=rotulo,
            pontos=pontos_replay,
            clientes=clientes,
            config=config,
        )
        mensagens.extend(
            await _verificar_desvio_rota_dispositivo(
                sessao=sessao,
                dispositivo_id=dispositivo_id,
                motorista_id=motorista_id,
                rotulo_aparelho=rotulo,
                pontos=precisas,
                timezone_nome=config.timezone,
            )
        )
        return mensagens

    mensagens = await _processar_sequencia(
        sessao=sessao,
        dispositivo_id=dispositivo_id,
        motorista_id=motorista_id,
        rotulo_aparelho=rotulo,
        pontos=precisas,
        clientes=clientes,
        config=config,
    )
    mensagens.extend(
        await _verificar_desvio_rota_dispositivo(
            sessao=sessao,
            dispositivo_id=dispositivo_id,
            motorista_id=motorista_id,
            rotulo_aparelho=rotulo,
            pontos=precisas,
            timezone_nome=config.timezone,
        )
    )
    return mensagens
