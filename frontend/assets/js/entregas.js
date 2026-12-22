/**
 * TeleTracks — Cadastro e acompanhamento de entregas do dia com linha do tempo.
 */

import { chamarApi, escaparHtml, formatarHorario } from "./config.js";

const estado = {
  timezone: "America/Fortaleza",
  clientes: [],
  motoristas: [],
  entregas: [],
};

const elErro = document.getElementById("caixa-erro");
const elSucesso = document.getElementById("caixa-sucesso");
const backdrop = document.getElementById("backdrop-entrega");
const gaveta = document.getElementById("gaveta-entrega");
const btnAbrirNova = document.getElementById("btn-abrir-nova-entrega");
const btnFechar = document.getElementById("btn-fechar-entrega");
const btnCancelar = document.getElementById("btn-cancelar-entrega");

const formEntrega = document.getElementById("form-entrega");
const selectCliente = document.getElementById("entrega-cliente");
const selectMotorista = document.getElementById("entrega-motorista");
const inputData = document.getElementById("entrega-data");
const inputOrdem = document.getElementById("entrega-ordem");
const inputNota = document.getElementById("entrega-nota");

const filtroData = document.getElementById("filtro-data");
const filtroMotorista = document.getElementById("filtro-motorista");
const filtroStatus = document.getElementById("filtro-status");
const btnFiltrar = document.getElementById("btn-filtrar");
const tbodyEntregas = document.getElementById("tbody-entregas");

function dataHojeLocal() {
  const agora = new Date();
  const ano = agora.getFullYear();
  const mes = String(agora.getMonth() + 1).padStart(2, "0");
  const dia = String(agora.getDate()).padStart(2, "0");
  return `${ano}-${mes}-${dia}`;
}

function mostrarErro(msg) {
  elSucesso.hidden = true;
  elErro.textContent = msg;
  elErro.hidden = false;
}

function mostrarSucesso(msg) {
  elErro.hidden = true;
  elSucesso.textContent = msg;
  elSucesso.hidden = false;
}

function abrirGaveta() {
  backdrop.hidden = false;
  gaveta.hidden = false;
  selectCliente.focus();
}

function fecharGaveta() {
  backdrop.hidden = true;
  gaveta.hidden = true;
}

function formatarDuracao(segundos) {
  if (segundos === null || segundos === undefined) return "—";
  const total = Math.max(0, Number(segundos));
  const min = Math.floor(total / 60);
  const seg = total % 60;
  if (min < 60) return `${min} min ${seg}s`;
  const h = Math.floor(min / 60);
  return `${h}h ${min % 60}min`;
}

function badgeStatus(status) {
  const mapa = {
    pendente: ["Pendente", "badge-pendente"],
    no_local: ["No local", "badge-no-local"],
    concluida: ["Concluída", "badge-concluida"],
    cancelada: ["Cancelada", "badge-cancelada"],
  };
  const [rotulo, classe] = mapa[status] || [status, "status-sem-sinal"];
  return `<span class="status-badge ${classe}">${escaparHtml(rotulo)}</span>`;
}

async function carregarApoio() {
  const [resCli, resMot] = await Promise.all([
    chamarApi("/clientes?apenas_ativos=true"),
    chamarApi("/motoristas?apenas_ativos=true"),
  ]);
  estado.clientes = resCli.clientes || [];
  estado.motoristas = resMot.motoristas || [];

  selectCliente.innerHTML =
    '<option value="">Selecione...</option>' +
    estado.clientes
      .map(
        (c) =>
          `<option value="${escaparHtml(c.id)}">${escaparHtml(c.nome)}</option>`
      )
      .join("");

  const opcoesMot = estado.motoristas
    .map(
      (m) =>
        `<option value="${escaparHtml(m.id)}">${escaparHtml(m.nome)}</option>`
    )
    .join("");

  selectMotorista.innerHTML =
    '<option value="">Selecione...</option>' + opcoesMot;
  filtroMotorista.innerHTML = '<option value="">Todos</option>' + opcoesMot;
}

function renderizarEntregas() {
  if (estado.entregas.length === 0) {
    tbodyEntregas.innerHTML =
      '<tr><td colspan="6"><div class="estado-vazio-box"><p>Nenhuma entrega encontrada para esta data.</p></div></td></tr>';
    return;
  }

  tbodyEntregas.innerHTML = estado.entregas
    .map((e) => {
      const chegada = formatarHorario(e.chegada, estado.timezone);
      const saida = formatarHorario(e.saida, estado.timezone);
      const duracao = formatarDuracao(e.duracao_seg);
      const notaHtml = e.nota
        ? `<div class="motorista-sub">${escaparHtml(e.nota)}</div>`
        : "";

      return `
        <tr>
          <td>${e.ordem ?? "—"}</td>
          <td>
            <strong>${escaparHtml(e.cliente_nome)}</strong>
            ${notaHtml}
          </td>
          <td>${escaparHtml(e.motorista_nome)}</td>
          <td>${badgeStatus(e.status)}</td>
          <td>
            <div class="timeline-chips">
              <span class="timeline-chip">
                <svg class="icone icone-sm" aria-hidden="true"><use href="assets/img/icons.svg#log-in"></use></svg>
                <strong>${escaparHtml(chegada)}</strong>
              </span>
              <span class="timeline-chip">
                <svg class="icone icone-sm" aria-hidden="true"><use href="assets/img/icons.svg#log-out"></use></svg>
                <strong>${escaparHtml(saida)}</strong>
              </span>
              <span class="timeline-chip">
                <svg class="icone icone-sm" aria-hidden="true"><use href="assets/img/icons.svg#timer"></use></svg>
                <strong>${escaparHtml(duracao)}</strong>
              </span>
            </div>
          </td>
          <td>
            <select class="campo-select campo-select-sm" data-status-entrega="${escaparHtml(e.id)}" aria-label="Alterar status">
              <option value="pendente" ${e.status === "pendente" ? "selected" : ""}>Pendente</option>
              <option value="no_local" ${e.status === "no_local" ? "selected" : ""}>No local</option>
              <option value="concluida" ${e.status === "concluida" ? "selected" : ""}>Concluída</option>
              <option value="cancelada" ${e.status === "cancelada" ? "selected" : ""}>Cancelada</option>
            </select>
          </td>
        </tr>
      `;
    })
    .join("");

  for (const sel of tbodyEntregas.querySelectorAll("[data-status-entrega]")) {
    sel.addEventListener("change", async () => {
      try {
        await chamarApi(`/entregas/${sel.dataset.statusEntrega}`, {
          method: "PATCH",
          body: JSON.stringify({ status: sel.value }),
        });
        mostrarSucesso("Status da entrega atualizado.");
        await carregarEntregas();
      } catch (erro) {
        mostrarErro(`Erro ao atualizar status: ${erro.message}`);
      }
    });
  }
}

async function carregarEntregas() {
  try {
    const params = new URLSearchParams();
    if (filtroData.value) params.set("data", filtroData.value);
    if (filtroMotorista.value) params.set("motorista_id", filtroMotorista.value);
    if (filtroStatus.value) params.set("status", filtroStatus.value);

    const dados = await chamarApi(`/entregas?${params.toString()}`);
    estado.timezone = dados.timezone || "America/Fortaleza";
    estado.entregas = dados.entregas || [];
    renderizarEntregas();
  } catch (erro) {
    mostrarErro(`Erro ao carregar entregas: ${erro.message}`);
  }
}

formEntrega.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    cliente_id: selectCliente.value,
    motorista_id: selectMotorista.value,
    data: inputData.value,
    ordem: inputOrdem.value ? Number.parseInt(inputOrdem.value, 10) : null,
    nota: inputNota.value.trim() || null,
  };
  try {
    await chamarApi("/entregas", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    mostrarSucesso("Entrega cadastrada com sucesso.");
    inputOrdem.value = "";
    inputNota.value = "";
    filtroData.value = inputData.value;
    fecharGaveta();
    await carregarEntregas();
  } catch (erro) {
    mostrarErro(`Erro ao cadastrar entrega: ${erro.message}`);
  }
});

btnAbrirNova.addEventListener("click", abrirGaveta);
btnFechar.addEventListener("click", fecharGaveta);
btnCancelar.addEventListener("click", fecharGaveta);
backdrop.addEventListener("click", fecharGaveta);

btnFiltrar.addEventListener("click", carregarEntregas);
filtroData.addEventListener("change", carregarEntregas);
filtroMotorista.addEventListener("change", carregarEntregas);
filtroStatus.addEventListener("change", carregarEntregas);

const hoje = dataHojeLocal();
inputData.value = hoje;
filtroData.value = hoje;

carregarApoio()
  .then(carregarEntregas)
  .catch((erro) => mostrarErro(`Erro inicial: ${erro.message}`));
