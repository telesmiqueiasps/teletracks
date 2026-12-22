/**
 * Lógica da tela de login (index.html) usando a API /auth/login e /auth/me.
 */

import { API_URL, limparSessao, salvarSessao } from "./config.js";

const form = document.getElementById("form-login");
const inputEmail = document.getElementById("input-email");
const inputSenha = document.getElementById("input-senha");
const btnEntrar = document.getElementById("btn-entrar");
const textoBtn = document.getElementById("texto-btn-entrar");
const avisoEl = document.getElementById("aviso-login");

function mostrarAviso(mensagem, tipo = "erro") {
  avisoEl.textContent = mensagem;
  avisoEl.className = `login-aviso ${tipo}`;
  avisoEl.hidden = false;
}

function esconderAviso() {
  avisoEl.hidden = true;
  avisoEl.textContent = "";
}

function definirCarregando(carregando) {
  btnEntrar.disabled = carregando;
  inputEmail.disabled = carregando;
  inputSenha.disabled = carregando;
  textoBtn.textContent = carregando ? "Entrando..." : "Entrar no painel";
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
  esconderAviso();

  const email = inputEmail.value.trim();
  const senha = inputSenha.value;

  if (!email || !senha) {
    mostrarAviso("Informe seu e-mail e sua senha.");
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
      mostrarAviso(dados.detail || "Não foi possível entrar. Verifique seus dados.");
      return;
    }

    salvarSessao(dados);
    window.location.replace("mapa.html");
  } catch {
    mostrarAviso("Não foi possível conectar ao servidor. Tente novamente em instantes.");
  } finally {
    definirCarregando(false);
  }
});

// Mostra aviso caso o usuário tenha sido redirecionado por sessão expirada
const params = new URLSearchParams(window.location.search);
if (params.get("motivo") === "sessao") {
  mostrarAviso("Sua sessão expirou. Faça login novamente para continuar.", "info");
}

verificarSessaoExistente();
