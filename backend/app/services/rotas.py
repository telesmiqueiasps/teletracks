"""Serviço de rotas: cálculo via OSRM (até 3 alternativas), cores e detecção de desvio."""

from __future__ import annotations

import asyncio
import json
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

OSRM_BASE_URL = "https://router.project-osrm.org/route/v1/driving"
RAIO_TERRA_M = 6_371_000.0
PONTOS_FORA_PARA_ALERTA_DESVIO = 2
TOLERANCIA_DESVIO_PADRAO_M = 300

# Paleta de cores distintas para diferenciar múltiplos veículos em rota no mapa
CORES_ROTAS: tuple[str, ...] = (
    "#2563EB",  # azul
    "#EA580C",  # laranja
    "#7C3AED",  # roxo
    "#059669",  # esmeralda
    "#DB2777",  # magenta
    "#0891B2",  # ciano
    "#CA8A04",  # âmbar escuro
    "#DC2626",  # vermelho
)


class ErroCalculoRota(Exception):
    """Erro ao consultar o serviço de roteamento OSRM."""


@dataclass(frozen=True, slots=True)
class ResultadoDesvioRota:
    """Resultado puro da avaliação de um ponto GPS contra a rota planejada."""

    distancia_m: float
    fora_da_rota: bool
    pontos_fora: int
    em_desvio: bool
    disparar_alerta: bool


def escolher_cor_disponivel(cores_em_uso: set[str]) -> str:
    """Escolhe uma cor da paleta ainda não utilizada entre as entregas ativas do dia."""
    usadas_norm = {c.strip().upper() for c in cores_em_uso if c}
    for cor in CORES_ROTAS:
        if cor.upper() not in usadas_norm:
            return cor
    return CORES_ROTAS[len(usadas_norm) % len(CORES_ROTAS)]


def coordenadas_para_wkt_linestring(
    coordenadas: Sequence[Sequence[float]],
) -> str:
    """Converte lista [[lat, lon], ...] em WKT LINESTRING(lon lat, ...) validado."""
    if len(coordenadas) < 2:
        raise ValueError("A rota deve possuir ao menos 2 pontos.")

    partes: list[str] = []
    for ponto in coordenadas:
        if len(ponto) != 2:
            raise ValueError("Cada coordenada da rota deve conter [latitude, longitude].")
        lat = float(ponto[0])
        lon = float(ponto[1])
        if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
            raise ValueError("Coordenada da rota fora dos limites geográficos.")
        partes.append(f"{lon:.6f} {lat:.6f}")

    return f"LINESTRING({', '.join(partes)})"


def geojson_para_coordenadas_lat_lon(
    geojson_bruto: str | dict[str, Any] | None,
) -> list[list[float]] | None:
    """Converte GeoJSON LineString ([lon, lat]) do PostGIS em [[lat, lon], ...] para o Leaflet."""
    if not geojson_bruto:
        return None
    dados = (
        json.loads(geojson_bruto)
        if isinstance(geojson_bruto, str)
        else geojson_bruto
    )
    coords = dados.get("coordinates") if isinstance(dados, dict) else None
    if not coords:
        return None
    return [[round(float(lon_lat[1]), 6), round(float(lon_lat[0]), 6)] for lon_lat in coords]


def _distancia_ponto_segmento_m(
    lat: float,
    lon: float,
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Distância aproximada em metros de um ponto (lat, lon) a um segmento geográfico."""
    lat_ref_rad = math.radians(lat)
    cos_lat = math.cos(lat_ref_rad)
    m_por_grau_lat = (math.pi / 180.0) * RAIO_TERRA_M
    m_por_grau_lon = m_por_grau_lat * cos_lat

    ax = (lon1 - lon) * m_por_grau_lon
    ay = (lat1 - lat) * m_por_grau_lat
    bx = (lon2 - lon) * m_por_grau_lon
    by = (lat2 - lat) * m_por_grau_lat

    dx = bx - ax
    dy = by - ay
    comp2 = dx * dx + dy * dy
    if comp2 == 0.0:
        return math.hypot(ax, ay)

    # Projeção da origem (0, 0) sobre o segmento AB, limitada a [0, 1]
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / comp2))
    px = ax + t * dx
    py = ay + t * dy
    return math.hypot(px, py)


def distancia_ponto_rota_metros(
    lat: float,
    lon: float,
    coordenadas: Sequence[Sequence[float]],
) -> float:
    """Retorna a menor distância em metros entre o ponto GPS e a polilinha [[lat, lon], ...]."""
    if len(coordenadas) < 2:
        return 0.0

    menor = float("inf")
    for i in range(len(coordenadas) - 1):
        lat1, lon1 = float(coordenadas[i][0]), float(coordenadas[i][1])
        lat2, lon2 = float(coordenadas[i + 1][0]), float(coordenadas[i + 1][1])
        dist = _distancia_ponto_segmento_m(lat, lon, lat1, lon1, lat2, lon2)
        if dist < menor:
            menor = dist
    return menor


def avaliar_desvio_rota(
    lat: float,
    lon: float,
    coordenadas: Sequence[Sequence[float]],
    tolerancia_m: int = TOLERANCIA_DESVIO_PADRAO_M,
    pontos_fora_atual: int = 0,
    em_desvio_atual: bool = False,
    pontos_para_alertar: int = PONTOS_FORA_PARA_ALERTA_DESVIO,
) -> ResultadoDesvioRota:
    """Função pura que decide se o veículo saiu da rota planejada.

    Exige `pontos_para_alertar` (padrão 2) posições seguidas além de `tolerancia_m`
    para disparar o alerta, evitando falsos positivos por oscilação do GPS.
    Não repete o alerta enquanto continuar em desvio; rearma ao voltar para a rota.
    """
    distancia = distancia_ponto_rota_metros(lat, lon, coordenadas)
    if distancia <= tolerancia_m:
        return ResultadoDesvioRota(
            distancia_m=distancia,
            fora_da_rota=False,
            pontos_fora=0,
            em_desvio=False,
            disparar_alerta=False,
        )

    novos_pontos_fora = pontos_fora_atual + 1
    if novos_pontos_fora >= pontos_para_alertar:
        disparar = not em_desvio_atual
        return ResultadoDesvioRota(
            distancia_m=distancia,
            fora_da_rota=True,
            pontos_fora=novos_pontos_fora,
            em_desvio=True,
            disparar_alerta=disparar,
        )

    return ResultadoDesvioRota(
        distancia_m=distancia,
        fora_da_rota=True,
        pontos_fora=novos_pontos_fora,
        em_desvio=em_desvio_atual,
        disparar_alerta=False,
    )


def _ponto_desvio_perpendicular(
    origem_lat: float,
    origem_lon: float,
    destino_lat: float,
    destino_lon: float,
    lado: float,
    deslocamento_m: float,
) -> tuple[float, float]:
    """Calcula um waypoint deslocado perpendicularmente ao ponto médio A -> B."""
    meio_lat = (origem_lat + destino_lat) / 2.0
    meio_lon = (origem_lon + destino_lon) / 2.0

    cos_lat = max(0.1, math.cos(math.radians(meio_lat)))
    m_por_grau_lat = (math.pi / 180.0) * RAIO_TERRA_M
    m_por_grau_lon = m_por_grau_lat * cos_lat

    dx = (destino_lon - origem_lon) * m_por_grau_lon
    dy = (destino_lat - origem_lat) * m_por_grau_lat
    comp = math.hypot(dx, dy)
    if comp < 1.0:
        return meio_lat, meio_lon

    # Vetor unitário perpendicular (-dy, dx) * lado (+1 esquerda, -1 direita)
    px = (-dy / comp) * deslocamento_m * lado
    py = (dx / comp) * deslocamento_m * lado

    novo_lat = max(-89.9, min(89.9, meio_lat + (py / m_por_grau_lat)))
    novo_lon = max(-179.9, min(179.9, meio_lon + (px / m_por_grau_lon)))
    return novo_lat, novo_lon


def _rotas_sao_similares(
    rota_a: dict[str, Any],
    rota_b: dict[str, Any],
) -> bool:
    """Verifica se duas rotas são praticamente iguais (evita duplicatas)."""
    coords_a = rota_a.get("coordenadas") or []
    coords_b = rota_b.get("coordenadas") or []
    if len(coords_a) < 2 or len(coords_b) < 2:
        return True

    # Amostra até 7 pontos ao longo da rota B e mede distância média até a rota A
    passo = max(1, len(coords_b) // 7)
    amostra = coords_b[::passo]
    distancias = [
        distancia_ponto_rota_metros(p[0], p[1], coords_a) for p in amostra
    ]
    dist_max = max(distancias) if distancias else 0.0
    dist_media = sum(distancias) / len(distancias) if distancias else 0.0

    # Se quase todos os pontos ficam a menos de 80 m da outra rota, é a mesma via
    return dist_media < 80.0 and dist_max < 200.0


async def _consultar_osrm_raw(
    client: httpx.AsyncClient,
    pontos_lon_lat: list[tuple[float, float]],
    alternatives: int = 1,
) -> list[dict[str, Any]]:
    """Executa uma chamada ao OSRM para uma lista de pontos (lon, lat)."""
    trecho = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in pontos_lon_lat)
    url = f"{OSRM_BASE_URL}/{trecho}"
    params = {
        "alternatives": str(alternatives) if alternatives > 1 else "false",
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
    }

    resp = await client.get(url, params=params)
    if resp.status_code != 200:
        raise ErroCalculoRota(
            f"Serviço de rotas respondeu com erro HTTP {resp.status_code}."
        )

    dados = resp.json()
    if dados.get("code") != "Ok" or not dados.get("routes"):
        return []

    saida: list[dict[str, Any]] = []
    for rota in dados["routes"]:
        geom = rota.get("geometry") or {}
        coords_raw = geom.get("coordinates") or []
        if len(coords_raw) < 2:
            continue
        coordenadas = [
            [round(float(p[1]), 6), round(float(p[0]), 6)] for p in coords_raw
        ]
        saida.append(
            {
                "distancia_m": max(0, int(round(float(rota.get("distance", 0))))),
                "duracao_seg": max(0, int(round(float(rota.get("duration", 0))))),
                "coordenadas": coordenadas,
            }
        )
    return saida


async def calcular_alternativas_osrm(
    origem_lat: float,
    origem_lon: float,
    destino_lat: float,
    destino_lon: float,
    max_rotas: int = 3,
) -> list[dict[str, Any]]:
    """Consulta o OSRM público e devolve até 3 rotas alternativas distintas em [lat, lon].

    Quando o OSRM devolve menos de 3 rotas na consulta direta (comum em vias regionais),
    tenta gerar rotas alternativas adicionais usando waypoints perpendiculares à esquerda
    e à direita do trajeto principal, descartando duplicatas ou desvios exagerados.
    """
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            rotas_diretas = await _consultar_osrm_raw(
                client,
                [(origem_lon, origem_lat), (destino_lon, destino_lat)],
                alternatives=max_rotas,
            )

            if not rotas_diretas:
                raise ErroCalculoRota(
                    "Não foi possível traçar uma rota rodoviária entre a origem e o cliente."
                )

            unicas: list[dict[str, Any]] = [rotas_diretas[0]]
            for candidata in rotas_diretas[1:]:
                if len(unicas) >= max_rotas:
                    break
                if not any(_rotas_sao_similares(existente, candidata) for existente in unicas):
                    unicas.append(candidata)

            # Se ainda faltam alternativas, consulta rotas via waypoints laterais em paralelo
            if len(unicas) < max_rotas and unicas[0]["distancia_m"] >= 300:
                dist_base = unicas[0]["distancia_m"]
                deslocamento = max(350.0, min(8000.0, dist_base * 0.22))
                wp_esq = _ponto_desvio_perpendicular(
                    origem_lat, origem_lon, destino_lat, destino_lon, 1.0, deslocamento
                )
                wp_dir = _ponto_desvio_perpendicular(
                    origem_lat, origem_lon, destino_lat, destino_lon, -1.0, deslocamento
                )

                tarefas = [
                    _consultar_osrm_raw(
                        client,
                        [
                            (origem_lon, origem_lat),
                            (wp_esq[1], wp_esq[0]),
                            (destino_lon, destino_lat),
                        ],
                        alternatives=1,
                    ),
                    _consultar_osrm_raw(
                        client,
                        [
                            (origem_lon, origem_lat),
                            (wp_dir[1], wp_dir[0]),
                            (destino_lon, destino_lat),
                        ],
                        alternatives=1,
                    ),
                ]
                extras = await asyncio.gather(*tarefas, return_exceptions=True)

                candidatas_extra: list[dict[str, Any]] = []
                for res_extra in extras:
                    if isinstance(res_extra, list):
                        candidatas_extra.extend(res_extra)

                # Ordena alternativas extras por menor duração e filtra desvios absurdos (> 2x)
                candidatas_extra.sort(key=lambda r: (r["duracao_seg"], r["distancia_m"]))
                for cand in candidatas_extra:
                    if len(unicas) >= max_rotas:
                        break
                    if dist_base > 0 and cand["distancia_m"] > dist_base * 2.2:
                        continue
                    if not any(_rotas_sao_similares(existente, cand) for existente in unicas):
                        unicas.append(cand)
    except ErroCalculoRota:
        raise
    except httpx.HTTPError as exc:
        logger.warning("Erro ao consultar OSRM: %s", exc)
        raise ErroCalculoRota(
            "Não foi possível conectar ao serviço de rotas (OSRM)."
        ) from exc

    rotas_formatadas: list[dict[str, Any]] = []
    for idx, rota in enumerate(unicas[:max_rotas], start=1):
        rotulo_tipo = "Principal" if idx == 1 else f"Alternativa {idx - 1}"
        rotas_formatadas.append(
            {
                "indice": idx,
                "nome": f"Rota {idx} ({rotulo_tipo})",
                "distancia_m": rota["distancia_m"],
                "duracao_seg": rota["duracao_seg"],
                "coordenadas": rota["coordenadas"],
            }
        )

    return rotas_formatadas
