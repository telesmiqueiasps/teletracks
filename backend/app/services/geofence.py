"""Máquina de estados pura para detecção de chegada e saída em cercas virtuais."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

RAIO_TERRA_M = 6_371_000.0

EstadoTipo = Literal["candidata", "confirmada", "encerrada"]
EventoTipo = Literal["chegada", "saida"]


@dataclass(frozen=True, slots=True)
class ClienteCerca:
    """Dados mínimos de um cliente para avaliação geográfica."""

    id: str
    nome: str
    latitude: float
    longitude: float
    raio_m: int


@dataclass(frozen=True, slots=True)
class PontoGps:
    """Posição GPS já filtrada (precisão aceitável) para avaliação."""

    fix_time: datetime
    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class EstadoVisita:
    """Estado atual de uma visita em andamento (ou recém-encerrada)."""

    cliente_id: str
    estado: EstadoTipo
    chegada: datetime
    saida: datetime | None = None
    pontos_fora: int = 0
    primeiro_fora: datetime | None = None


@dataclass(frozen=True, slots=True)
class EventoGeofence:
    """Evento emitido pela máquina de estados ao confirmar chegada ou saída."""

    tipo: EventoTipo
    cliente_id: str
    ocorrido_em: datetime
    chegada: datetime
    saida: datetime | None = None
    aproximado: bool = False


@dataclass(frozen=True, slots=True)
class ResultadoGeofence:
    """Saída da função pura: novo estado (ou None se descartada) e eventos."""

    estado: EstadoVisita | None
    eventos: tuple[EventoGeofence, ...] = ()


def distancia_metros(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calcula a distância geodésica em metros usando a fórmula de Haversine."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return RAIO_TERRA_M * c


def avaliar_posicao(
    estado_atual: EstadoVisita | None,
    cliente: ClienteCerca,
    ponto: PontoGps,
    min_permanencia_seg: int,
    margem_saida_m: int,
) -> ResultadoGeofence:
    """Avalia uma posição GPS contra a cerca de um cliente (função pura).

    Regras (seção 7 da especificação):
    - Entrada: dentro de `raio_m` cria `candidata` com `chegada = fix_time`.
    - Confirmação: continua dentro por >= `min_permanencia_seg` -> `confirmada` + evento `chegada`.
    - Passagem: saiu além de `raio_m + margem_saida_m` antes do tempo mínimo -> descarta (`None`).
    - Sem pontos por muito tempo: candidata cujo próximo ponto já está fora e
      intervalo >= `min_permanencia_seg` -> confirma e encerra (`aproximado=True`).
    - Saída: em `confirmada`, 2 pontos seguidos além de `raio_m + margem_saida_m`
      -> `encerrada` com `saida = primeiro_fora` + evento `saida`.
    - Volta: ponto dentro de `raio_m` zera `pontos_fora` e `primeiro_fora`.
    - Faixa de borda (`raio_m < d <= raio_m + margem_saida_m`): mantém estado atual
      para evitar falsos disparos por oscilação de GPS.
    """
    dist = distancia_metros(
        ponto.latitude, ponto.longitude, cliente.latitude, cliente.longitude
    )
    dentro = dist <= cliente.raio_m
    fora_com_margem = dist > (cliente.raio_m + margem_saida_m)

    # Sem visita aberta (ou visita anterior já encerrada)
    if estado_atual is None or estado_atual.estado == "encerrada":
        if dentro:
            nova = EstadoVisita(
                cliente_id=cliente.id,
                estado="candidata",
                chegada=ponto.fix_time,
            )
            return ResultadoGeofence(estado=nova)
        return ResultadoGeofence(estado=None)

    # Visita candidata aguardando tempo mínimo
    if estado_atual.estado == "candidata":
        permanencia = (ponto.fix_time - estado_atual.chegada).total_seconds()

        if dentro:
            if permanencia >= min_permanencia_seg:
                confirmada = EstadoVisita(
                    cliente_id=cliente.id,
                    estado="confirmada",
                    chegada=estado_atual.chegada,
                )
                evento = EventoGeofence(
                    tipo="chegada",
                    cliente_id=cliente.id,
                    ocorrido_em=estado_atual.chegada,
                    chegada=estado_atual.chegada,
                )
                return ResultadoGeofence(estado=confirmada, eventos=(evento,))
            return ResultadoGeofence(estado=estado_atual)

        if fora_com_margem:
            if permanencia >= min_permanencia_seg:
                # Sem pontos por muito tempo: confirma e já encerra como aproximado
                encerrada = EstadoVisita(
                    cliente_id=cliente.id,
                    estado="encerrada",
                    chegada=estado_atual.chegada,
                    saida=ponto.fix_time,
                )
                eventos = (
                    EventoGeofence(
                        tipo="chegada",
                        cliente_id=cliente.id,
                        ocorrido_em=estado_atual.chegada,
                        chegada=estado_atual.chegada,
                        aproximado=True,
                    ),
                    EventoGeofence(
                        tipo="saida",
                        cliente_id=cliente.id,
                        ocorrido_em=ponto.fix_time,
                        chegada=estado_atual.chegada,
                        saida=ponto.fix_time,
                        aproximado=True,
                    ),
                )
                return ResultadoGeofence(estado=encerrada, eventos=eventos)

            # Passagem rápida: descarta a candidata sem gerar evento
            return ResultadoGeofence(estado=None)

        # Na faixa de borda: mantém candidata sem descartar nem confirmar
        return ResultadoGeofence(estado=estado_atual)

    # Visita confirmada acompanhando possível saída
    if dentro:
        if estado_atual.pontos_fora > 0 or estado_atual.primeiro_fora is not None:
            zerada = EstadoVisita(
                cliente_id=cliente.id,
                estado="confirmada",
                chegada=estado_atual.chegada,
                pontos_fora=0,
                primeiro_fora=None,
            )
            return ResultadoGeofence(estado=zerada)
        return ResultadoGeofence(estado=estado_atual)

    if fora_com_margem:
        novos_pontos_fora = estado_atual.pontos_fora + 1
        primeiro_fora = estado_atual.primeiro_fora or ponto.fix_time

        if novos_pontos_fora >= 2:
            encerrada = EstadoVisita(
                cliente_id=cliente.id,
                estado="encerrada",
                chegada=estado_atual.chegada,
                saida=primeiro_fora,
                pontos_fora=novos_pontos_fora,
                primeiro_fora=primeiro_fora,
            )
            evento = EventoGeofence(
                tipo="saida",
                cliente_id=cliente.id,
                ocorrido_em=primeiro_fora,
                chegada=estado_atual.chegada,
                saida=primeiro_fora,
            )
            return ResultadoGeofence(estado=encerrada, eventos=(evento,))

        aguardando_saida = EstadoVisita(
            cliente_id=cliente.id,
            estado="confirmada",
            chegada=estado_atual.chegada,
            pontos_fora=novos_pontos_fora,
            primeiro_fora=primeiro_fora,
        )
        return ResultadoGeofence(estado=aguardando_saida)

    # Na faixa de borda: ignora oscilação e mantém estado atual
    return ResultadoGeofence(estado=estado_atual)


def avaliar_confirmacao_por_tempo(
    estado_atual: EstadoVisita,
    agora: datetime,
    min_permanencia_seg: int,
) -> ResultadoGeofence:
    """Confirma candidata antiga quando o veículo está parado sem enviar novos pontos."""
    if estado_atual.estado != "candidata":
        return ResultadoGeofence(estado=estado_atual)

    permanencia = (agora - estado_atual.chegada).total_seconds()
    if permanencia >= min_permanencia_seg:
        confirmada = EstadoVisita(
            cliente_id=estado_atual.cliente_id,
            estado="confirmada",
            chegada=estado_atual.chegada,
        )
        evento = EventoGeofence(
            tipo="chegada",
            cliente_id=estado_atual.cliente_id,
            ocorrido_em=estado_atual.chegada,
            chegada=estado_atual.chegada,
        )
        return ResultadoGeofence(estado=confirmada, eventos=(evento,))

    return ResultadoGeofence(estado=estado_atual)
