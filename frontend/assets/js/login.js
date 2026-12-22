/**
 * Lógica da tela de login (index.html) usando a API /auth/login e /auth/me.
 */

import { API_URL, limparSessao, salvarSessao } from "./config.js";

const form = document.getElementById("form-login");
const inputEmail = document.getElementById("email");
const inputSenha = document.getElementById("senha");
const btnOlho = form.querySelector(".eye");
const btnEntrar = form.querySelector(".submit");
const textoBtn = btnEntrar.querySelector("span");
const avisoEl = document.getElementById("erro");

const ICONE_SETA = `
  <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" width="18" height="18"
    viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
    stroke-linecap="round" stroke-linejoin="round">
    <path d="M5 12h14" />
    <path d="m12 5 7 7-7 7" />
  </svg>
`;

const ICONE_SPINNER = `
  <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" width="18" height="18"
    viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
    stroke-linecap="round" stroke-linejoin="round">
    <path d="M21 12a9 9 0 1 1-6.219-8.56" />
  </svg>
`;

const ICONE_OLHO = `
  <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" width="18" height="18"
    viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
    stroke-linecap="round" stroke-linejoin="round">
    <path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0" />
    <circle cx="12" cy="12" r="3" />
  </svg>
`;

const ICONE_OLHO_FECHADO = `
  <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" width="18" height="18"
    viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
    stroke-linecap="round" stroke-linejoin="round">
    <path d="M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 2.49" />
    <path d="M14.084 14.158a3 3 0 0 1-4.242-4.242" />
    <path d="M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143" />
    <path d="m2 2 20 20" />
  </svg>
`;

function mostrarErro(mensagem, campoFoco = null) {
  avisoEl.textContent = mensagem;
  avisoEl.hidden = false;
  if (campoFoco) {
    campoFoco.focus();
  }
}

function esconderErro() {
  avisoEl.hidden = true;
  avisoEl.textContent = "";
}

function definirCarregando(carregando) {
  btnEntrar.disabled = carregando;
  inputEmail.disabled = carregando;
  inputSenha.disabled = carregando;
  if (btnOlho) {
    btnOlho.disabled = carregando;
  }
  textoBtn.textContent = carregando ? "Entrando..." : "Entrar no painel";
  const iconeAtual = btnEntrar.querySelector("svg");
  if (iconeAtual) {
    iconeAtual.outerHTML = carregando ? ICONE_SPINNER : ICONE_SETA;
  }
}

if (btnOlho) {
  btnOlho.addEventListener("click", () => {
    const mostrar = inputSenha.type === "password";
    inputSenha.type = mostrar ? "text" : "password";
    btnOlho.setAttribute("aria-pressed", String(mostrar));
    btnOlho.setAttribute("aria-label", mostrar ? "Ocultar senha" : "Mostrar senha");
    btnOlho.innerHTML = mostrar ? ICONE_OLHO_FECHADO : ICONE_OLHO;
  });
}

async function verificarSessaoExistente() {
  const token = localStorage.getItem("rastreio_token");
  const headers = {};
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  try {
    const resp = await fetch(`${API_URL}/auth/me`, { headers });
    if (resp.ok) {
      window.location.replace("mapa.html");
      return;
    }
    if (resp.status === 401 && token) {
      limparSessao();
    }
  } catch {
    // API indisponível no carregamento inicial; permite tentar login manual
  }
}

form.addEventListener("submit", async (evento) => {
  evento.preventDefault();
  esconderErro();

  const email = inputEmail.value.trim();
  const senha = inputSenha.value;

  if (!email) {
    mostrarErro("Informe seu e-mail.", inputEmail);
    return;
  }
  if (!inputEmail.checkValidity()) {
    mostrarErro("Informe um e-mail válido.", inputEmail);
    return;
  }
  if (!senha) {
    mostrarErro("Informe sua senha.", inputSenha);
    return;
  }

  definirCarregando(true);
  try {
    const resp = await fetch(`${API_URL}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, senha }),
    });

    const dados = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const mensagem =
        resp.status === 401
          ? "E-mail ou senha incorretos."
          : dados.detail || "Não foi possível entrar. Tente novamente.";
      mostrarErro(mensagem, inputSenha);
      return;
    }

    salvarSessao(dados);
    window.location.replace("mapa.html");
  } catch {
    mostrarErro("Não foi possível conectar ao servidor. Tente novamente em instantes.", inputEmail);
  } finally {
    definirCarregando(false);
  }
});

// Mostra aviso caso o usuário tenha sido redirecionado por sessão expirada
const params = new URLSearchParams(window.location.search);
if (params.get("motivo") === "sessao") {
  mostrarErro("Sua sessão expirou. Faça login novamente para continuar.");
}

verificarSessaoExistente();
