"""Serviço de rotas: cálculo via OSRM (até 3 alternativas), cores e detecção de desvio."""

from __future__ import annotations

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


async def calcular_alternativas_osrm(
    origem_lat: float,
    origem_lon: float,
    destino_lat: float,
    destino_lon: float,
    max_rotas: int = 3,
) -> list[dict[str, Any]]:
    """Consulta o OSRM público e devolve até 3 rotas alternativas em [lat, lon]."""
    url = (
        f"{OSRM_BASE_URL}/"
        f"{origem_lon:.6f},{origem_lat:.6f};{destino_lon:.6f},{destino_lat:.6f}"
    )
    params = {
        "alternatives": str(max_rotas),
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        logger.warning("Erro ao consultar OSRM: %s", exc)
        raise ErroCalculoRota(
            "Não foi possível conectar ao serviço de rotas (OSRM)."
        ) from exc

    if resp.status_code != 200:
        raise ErroCalculoRota(
            f"Serviço de rotas respondeu com erro HTTP {resp.status_code}."
        )

    dados = resp.json()
    if dados.get("code") != "Ok" or not dados.get("routes"):
        raise ErroCalculoRota(
            "Não foi possível traçar uma rota rodoviária entre a origem e o cliente."
        )

    rotas_formatadas: list[dict[str, Any]] = []
    for idx, rota in enumerate(dados["routes"][:max_rotas], start=1):
        geom = rota.get("geometry") or {}
        coords_raw = geom.get("coordinates") or []
        if len(coords_raw) < 2:
            continue
        coordenadas = [
            [round(float(p[1]), 6), round(float(p[0]), 6)] for p in coords_raw
        ]
        distancia_m = max(0, int(round(float(rota.get("distance", 0)))))
        duracao_seg = max(0, int(round(float(rota.get("duration", 0)))))
        rotulo_tipo = "Principal" if idx == 1 else f"Alternativa {idx - 1}"
        rotas_formatadas.append(
            {
                "indice": idx,
                "nome": f"Rota {idx} ({rotulo_tipo})",
                "distancia_m": distancia_m,
                "duracao_seg": duracao_seg,
                "coordenadas": coordenadas,
            }
        )

    if not rotas_formatadas:
        raise ErroCalculoRota("Nenhuma rota válida retornada pelo OSRM.")

    return rotas_formatadas
