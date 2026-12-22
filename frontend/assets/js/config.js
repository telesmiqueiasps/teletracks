/**
 * Configurações compartilhadas, sessão e utilitários do painel web.
 */

export const API_URL =
  window.API_URL ||
  localStorage.getItem("rastreio_api_url") ||
  "http://127.0.0.1:8000";

const CHAVE_TOKEN = "rastreio_token";
const CHAVE_REFRESH = "rastreio_refresh_token";
const CHAVE_USUARIO = "rastreio_usuario";

/**
 * Salva os dados da sessão autenticada no localStorage.
 * @param {{ access_token: string, refresh_token?: string | null, usuario?: { id: string, nome: string, papel: string } }} sessao
 */
export function salvarSessao(sessao) {
  if (sessao?.access_token) {
    localStorage.setItem(CHAVE_TOKEN, sessao.access_token);
  }
  if (sessao?.refresh_token) {
    localStorage.setItem(CHAVE_REFRESH, sessao.refresh_token);
  }
  if (sessao?.usuario) {
    localStorage.setItem(CHAVE_USUARIO, JSON.stringify(sessao.usuario));
  }
}

/**
 * Remove os dados da sessão atual.
 */
export function limparSessao() {
  localStorage.removeItem(CHAVE_TOKEN);
  localStorage.removeItem(CHAVE_REFRESH);
  localStorage.removeItem(CHAVE_USUARIO);
}

/**
 * Retorna os dados do usuário salvo na sessão, se existir.
 * @returns {{ id: string, nome: string, papel: string } | null}
 */
export function obterUsuarioSessao() {
  try {
    const bruto = localStorage.getItem(CHAVE_USUARIO);
    return bruto ? JSON.parse(bruto) : null;
  } catch {
    return null;
  }
}

/**
 * Encerra a sessão e redireciona para a tela de login.
 * @param {string} [motivo]
 */
export function sairDoPainel(motivo = "") {
  limparSessao();
  const caminhoAtual = window.location.pathname || "";
  if (caminhoAtual.endsWith("/index.html") || caminhoAtual === "/") {
    return;
  }
  const sufixo = motivo ? `?motivo=${encodeURIComponent(motivo)}` : "";
  window.location.replace(`index.html${sufixo}`);
}

let promessaRefreshEmAndamento = null;

/**
 * Tenta renovar o access_token usando o refresh_token salvo.
 * @returns {Promise<boolean>}
 */
async function tentarRenovarSessao() {
  const refreshToken = localStorage.getItem(CHAVE_REFRESH);
  if (!refreshToken) return false;

  if (!promessaRefreshEmAndamento) {
    promessaRefreshEmAndamento = (async () => {
      try {
        const resp = await fetch(`${API_URL}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!resp.ok) return false;
        const dados = await resp.json();
        if (!dados?.access_token) return false;
        salvarSessao(dados);
        return true;
      } catch {
        return false;
      } finally {
        promessaRefreshEmAndamento = null;
      }
    })();
  }
  return promessaRefreshEmAndamento;
}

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
 * Faz requisição autenticada à API FastAPI, renovando a sessão automaticamente em 401.
 * @param {string} caminho
 * @param {RequestInit} [opcoes]
 * @param {boolean} [tentouRefresh]
 */
export async function chamarApi(caminho, opcoes = {}, tentouRefresh = false) {
  const headers = new Headers(opcoes.headers || {});
  const token = localStorage.getItem(CHAVE_TOKEN);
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

  if (resposta.status === 401 && !caminho.startsWith("/auth/")) {
    if (!tentouRefresh && (await tentarRenovarSessao())) {
      return chamarApi(caminho, opcoes, true);
    }
    sairDoPainel("sessao");
    throw new Error("Sessão expirada. Faça login novamente.");
  }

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

/**
 * Adiciona o botão "Sair" na barra lateral das páginas internas do painel.
 */
function montarBotaoSair() {
  const nav = document.querySelector(".nav-lateral");
  if (!nav || nav.querySelector(".nav-sair")) return;

  const usuario = obterUsuarioSessao();
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "nav-link nav-sair";
  btn.setAttribute("aria-label", "Sair do painel");
  if (usuario?.nome) {
    btn.title = `Sair (${usuario.nome})`;
  } else {
    btn.title = "Sair do painel";
  }
  btn.innerHTML = `
    <svg class="icone icone-md" aria-hidden="true">
      <use href="assets/img/icons.svg#log-out"></use>
    </svg>
    <span>Sair</span>
  `;
  btn.addEventListener("click", () => sairDoPainel());
  nav.appendChild(btn);
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", montarBotaoSair);
  } else {
    montarBotaoSair();
  }
}
