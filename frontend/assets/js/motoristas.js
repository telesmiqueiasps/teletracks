/**
 * TeleTracks — Gestão de motoristas e aparelhos (Traccar Client) com gavetas laterais.
 */

import { chamarApi, escaparHtml } from "./config.js";

const estado = {
  motoristas: [],
  dispositivos: [],
};

const elErro = document.getElementById("caixa-erro");
const elSucesso = document.getElementById("caixa-sucesso");
const backdrop = document.getElementById("backdrop-cadastros");

const gavetaMot = document.getElementById("gaveta-motorista");
const formMotorista = document.getElementById("form-motorista");
const tituloMotorista = document.getElementById("titulo-motorista");
const inputMotId = document.getElementById("motorista-id");
const inputMotNome = document.getElementById("motorista-nome");
const inputMotTel = document.getElementById("motorista-telefone");
const inputMotAtivo = document.getElementById("motorista-ativo");
const btnNovoMotorista = document.getElementById("btn-novo-motorista");
const btnFecharMot = document.getElementById("btn-fechar-motorista");
const btnCancelarMot = document.getElementById("btn-cancelar-motorista");
const tbodyMotoristas = document.getElementById("tbody-motoristas");

const gavetaDisp = document.getElementById("gaveta-dispositivo");
const formDispositivo = document.getElementById("form-dispositivo");
const tituloDispositivo = document.getElementById("titulo-dispositivo");
const inputDispId = document.getElementById("dispositivo-id");
const inputDispIdent = document.getElementById("dispositivo-identificador");
const selectDispMot = document.getElementById("dispositivo-motorista");
const btnNovoDispositivo = document.getElementById("btn-novo-dispositivo");
const btnFecharDisp = document.getElementById("btn-fechar-dispositivo");
const btnCancelarDisp = document.getElementById("btn-cancelar-dispositivo");
const tbodyDispositivos = document.getElementById("tbody-dispositivos");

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

function fecharGavetas() {
  backdrop.hidden = true;
  gavetaMot.hidden = true;
  gavetaDisp.hidden = true;
}

function abrirGavetaMotorista(m = null) {
  fecharGavetas();
  if (m) {
    inputMotId.value = m.id;
    inputMotNome.value = m.nome;
    inputMotTel.value = m.telefone || "";
    inputMotAtivo.checked = Boolean(m.ativo);
    tituloMotorista.textContent = "Editar motorista";
  } else {
    inputMotId.value = "";
    inputMotNome.value = "";
    inputMotTel.value = "";
    inputMotAtivo.checked = true;
    tituloMotorista.textContent = "Novo motorista";
  }
  backdrop.hidden = false;
  gavetaMot.hidden = false;
  inputMotNome.focus();
}

function abrirGavetaDispositivo(d = null) {
  fecharGavetas();
  if (d) {
    inputDispId.value = d.id;
    inputDispIdent.value = d.identificador;
    selectDispMot.value = d.motorista_id || "";
    tituloDispositivo.textContent = "Editar aparelho";
  } else {
    inputDispId.value = "";
    inputDispIdent.value = "";
    selectDispMot.value = "";
    tituloDispositivo.textContent = "Novo aparelho";
  }
  backdrop.hidden = false;
  gavetaDisp.hidden = false;
  inputDispIdent.focus();
}

function renderizarSelectMotoristas() {
  const atual = selectDispMot.value;
  selectDispMot.innerHTML =
    '<option value="">Sem motorista</option>' +
    estado.motoristas
      .filter((m) => m.ativo)
      .map(
        (m) =>
          `<option value="${escaparHtml(m.id)}">${escaparHtml(m.nome)}</option>`
      )
      .join("");
  selectDispMot.value = atual;
}

function renderizarMotoristas() {
  if (estado.motoristas.length === 0) {
    tbodyMotoristas.innerHTML =
      '<tr><td colspan="4"><div class="estado-vazio-box"><p>Nenhum motorista cadastrado.</p></div></td></tr>';
    return;
  }

  tbodyMotoristas.innerHTML = estado.motoristas
    .map((m) => {
      const badge = m.ativo
        ? '<span class="status-badge status-no-cliente">Ativo</span>'
        : '<span class="status-badge status-sem-sinal">Inativo</span>';
      return `
        <tr>
          <td><strong>${escaparHtml(m.nome)}</strong></td>
          <td>${escaparHtml(m.telefone || "—")}</td>
          <td>${badge}</td>
          <td>
            <button type="button" class="btn-tt btn-tt-sm" data-editar-mot="${escaparHtml(m.id)}">
              Editar
            </button>
          </td>
        </tr>
      `;
    })
    .join("");

  for (const btn of tbodyMotoristas.querySelectorAll("[data-editar-mot]")) {
    btn.addEventListener("click", () => {
      const m = estado.motoristas.find((x) => x.id === btn.dataset.editarMot);
      if (m) abrirGavetaMotorista(m);
    });
  }
}

function renderizarDispositivos() {
  if (estado.dispositivos.length === 0) {
    tbodyDispositivos.innerHTML =
      '<tr><td colspan="4"><div class="estado-vazio-box"><p>Nenhum aparelho cadastrado.</p></div></td></tr>';
    return;
  }

  tbodyDispositivos.innerHTML = estado.dispositivos
    .map((d) => {
      const bat =
        d.bateria !== null && d.bateria !== undefined ? `${d.bateria}%` : "—";
      return `
        <tr>
          <td><strong>${escaparHtml(d.identificador)}</strong></td>
          <td>${escaparHtml(d.motorista_nome || "Sem vínculo")}</td>
          <td>${bat}</td>
          <td>
            <button type="button" class="btn-tt btn-tt-sm" data-editar-disp="${escaparHtml(d.id)}">
              Editar
            </button>
          </td>
        </tr>
      `;
    })
    .join("");

  for (const btn of tbodyDispositivos.querySelectorAll("[data-editar-disp]")) {
    btn.addEventListener("click", () => {
      const d = estado.dispositivos.find((x) => x.id === btn.dataset.editarDisp);
      if (d) abrirGavetaDispositivo(d);
    });
  }
}

async function carregarTudo() {
  try {
    const [resMot, resDisp] = await Promise.all([
      chamarApi("/motoristas"),
      chamarApi("/dispositivos"),
    ]);
    estado.motoristas = resMot.motoristas || [];
    estado.dispositivos = resDisp.dispositivos || [];
    renderizarSelectMotoristas();
    renderizarMotoristas();
    renderizarDispositivos();
  } catch (erro) {
    mostrarErro(`Erro ao carregar cadastros: ${erro.message}`);
  }
}

formMotorista.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    nome: inputMotNome.value.trim(),
    telefone: inputMotTel.value.trim() || null,
    ativo: inputMotAtivo.checked,
  };
  try {
    if (inputMotId.value) {
      await chamarApi(`/motoristas/${inputMotId.value}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      mostrarSucesso("Motorista atualizado com sucesso.");
    } else {
      await chamarApi("/motoristas", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      mostrarSucesso("Motorista cadastrado com sucesso.");
    }
    fecharGavetas();
    await carregarTudo();
  } catch (erro) {
    mostrarErro(`Erro ao salvar motorista: ${erro.message}`);
  }
});

formDispositivo.addEventListener("submit", async (e) => {
  e.preventDefault();
  const motoristaId = selectDispMot.value || null;
  try {
    if (inputDispId.value) {
      await chamarApi(`/dispositivos/${inputDispId.value}`, {
        method: "PATCH",
        body: JSON.stringify({
          identificador: inputDispIdent.value.trim(),
          motorista_id: motoristaId,
          desvincular_motorista: motoristaId === null,
        }),
      });
      mostrarSucesso("Aparelho atualizado com sucesso.");
    } else {
      await chamarApi("/dispositivos", {
        method: "POST",
        body: JSON.stringify({
          identificador: inputDispIdent.value.trim(),
          motorista_id: motoristaId,
        }),
      });
      mostrarSucesso("Aparelho cadastrado com sucesso.");
    }
    fecharGavetas();
    await carregarTudo();
  } catch (erro) {
    mostrarErro(`Erro ao salvar aparelho: ${erro.message}`);
  }
});

btnNovoMotorista.addEventListener("click", () => abrirGavetaMotorista());
btnNovoDispositivo.addEventListener("click", () => abrirGavetaDispositivo());
btnFecharMot.addEventListener("click", fecharGavetas);
btnCancelarMot.addEventListener("click", fecharGavetas);
btnFecharDisp.addEventListener("click", fecharGavetas);
btnCancelarDisp.addEventListener("click", fecharGavetas);
backdrop.addEventListener("click", fecharGavetas);

carregarTudo();
