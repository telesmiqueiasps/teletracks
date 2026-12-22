/**
 * Configurações compartilhadas e utilitários do painel web.
 */

export const API_URL =
  window.API_URL ||
  localStorage.getItem("rastreio_api_url") ||
  "http://127.0.0.1:8000";

/**
 * Escapa caracteres especiais HTML para evitar XSS em textos vindos do banco.
 * @param {unknown} valor
 * @returns {string}
 */
export function escaparHtml(valor) {
  if (valor === null || valor === undefined) return "";
  return String(valor)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

/**
 * Formata um timestamp ISO 8601 no fuso horário configurado.
 * @param {string | null | undefined} iso
 * @param {string} timezone
 * @returns {string}
 */
export function formatarHorario(iso, timezone = "America/Fortaleza") {
  if (!iso) return "—";
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return "—";
  try {
    return new Intl.DateTimeFormat("pt-BR", {
      timeZone: timezone,
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }).format(data);
  } catch {
    return data.toLocaleString("pt-BR");
  }
}

/**
 * Formata o tempo decorrido desde a última posição em texto legível.
 * @param {number | null | undefined} minutos
 * @returns {string}
 */
export function formatarTempoAtras(minutos) {
  if (minutos === null || minutos === undefined) {
    return "nunca recebeu posição";
  }
  if (minutos <= 0) return "agora";
  if (minutos === 1) return "há 1 min";
  if (minutos < 60) return `há ${minutos} min`;
  const horas = Math.floor(minutos / 60);
  const resto = minutos % 60;
  return resto > 0 ? `há ${horas}h ${resto}min` : `há ${horas}h`;
}

/**
 * Faz requisição autenticada (quando houver token salvo) à API FastAPI.
 * @param {string} caminho
 * @param {RequestInit} [opcoes]
 */
export async function chamarApi(caminho, opcoes = {}) {
  const headers = new Headers(opcoes.headers || {});
  const token = localStorage.getItem("rastreio_token");
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (opcoes.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resposta = await fetch(`${API_URL}${caminho}`, {
    ...opcoes,
    headers,
  });

  if (!resposta.ok) {
    let detalhe = `Erro HTTP ${resposta.status}`;
    try {
      const erroJson = await resposta.json();
      if (erroJson.detail || erroJson.detalhe) {
        detalhe = erroJson.detail || erroJson.detalhe;
      }
    } catch {
      // ignora erro de parse do corpo
    }
    throw new Error(detalhe);
  }

  return resposta.json();
}
