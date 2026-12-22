/**
 * TeleTracks — Cadastro e edição de clientes com marcação no mapa e raio ao vivo.
 */

import { chamarApi, escaparHtml } from "./config.js";

const CENTRO_PADRAO = [-6.76, -38.23];

const estado = {
  raioPadrao: 5000,
  clientes: [],
  busca: "",
  editandoId: null,
  painelRecolhido: false,
  camadasClientes: new Map(),
  marcadorEdicao: null,
  circuloEdicao: null,
};

const palcoMapa = document.getElementById("palco-mapa");
const painelClientes = document.getElementById("painel-motoristas");
const btnRecolherPainel = document.getElementById("btn-recolher-painel");
const btnExpandirPainel = document.getElementById("btn-expandir-painel");
const contadorClientes = document.getElementById("contador-clientes");
const inputBusca = document.getElementById("busca-clientes");

const gavetaForm = document.getElementById("gaveta-cliente");
const form = document.getElementById("form-cliente");
const tituloForm = document.getElementById("titulo-form");
const inputId = document.getElementById("cliente-id");
const inputNome = document.getElementById("cliente-nome");
const inputEndereco = document.getElementById("cliente-endereco");
const inputLat = document.getElementById("cliente-lat");
const inputLon = document.getElementById("cliente-lon");
const inputRaioRange = document.getElementById("cliente-raio-range");
const inputRaio = document.getElementById("cliente-raio");
const inputAtivo = document.getElementById("cliente-ativo");
const btnNovo = document.getElementById("btn-novo");
const btnFecharForm = document.getElementById("btn-fechar-form");
const btnCancelarForm = document.getElementById("btn-cancelar-form");
const elErro = document.getElementById("caixa-erro");
const elSucesso = document.getElementById("caixa-sucesso");
const elLista = document.getElementById("lista-clientes");

const mapa = L.map("mapa", { zoomControl: false }).setView(CENTRO_PADRAO, 13);
L.control.zoom({ position: "bottomright" }).addTo(mapa);

L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap",
}).addTo(mapa);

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

function limparAvisos() {
  elErro.hidden = true;
  elSucesso.hidden = true;
}

function definirPainelRecolhido(recolher) {
  estado.painelRecolhido = recolher;
  painelClientes.classList.toggle("recolhido", recolher);
  palcoMapa.classList.toggle("painel-recolhido", recolher);
  btnExpandirPainel.hidden = !recolher;
  btnRecolherPainel.setAttribute("aria-expanded", String(!recolher));
  btnExpandirPainel.setAttribute("aria-expanded", String(!recolher));
}

function limparPreviaNoMapa() {
  if (estado.marcadorEdicao) {
    mapa.removeLayer(estado.marcadorEdicao);
    estado.marcadorEdicao = null;
  }
  if (estado.circuloEdicao) {
    mapa.removeLayer(estado.circuloEdicao);
    estado.circuloEdicao = null;
  }
}

function atualizarPreviaNoMapa() {
  const lat = Number.parseFloat(inputLat.value);
  const lon = Number.parseFloat(inputLon.value);
  const raio = Number.parseInt(inputRaio.value, 10) || estado.raioPadrao;

  if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
    limparPreviaNoMapa();
    return;
  }

  const coords = [lat, lon];
  if (!estado.marcadorEdicao) {
    estado.marcadorEdicao = L.marker(coords, { draggable: true }).addTo(mapa);
    estado.marcadorEdicao.on("dragend", () => {
      const pos = estado.marcadorEdicao.getLatLng();
      inputLat.value = pos.lat.toFixed(6);
      inputLon.value = pos.lng.toFixed(6);
      atualizarPreviaNoMapa();
    });
  } else {
    estado.marcadorEdicao.setLatLng(coords);
  }

  if (!estado.circuloEdicao) {
    estado.circuloEdicao = L.circle(coords, {
      radius: raio,
      color: "#2563EB",
      weight: 2,
      dashArray: "6 5",
      fillColor: "#2563EB",
      fillOpacity: 0.16,
    }).addTo(mapa);
  } else {
    estado.circuloEdicao.setLatLng(coords);
    estado.circuloEdicao.setRadius(raio);
  }
}

function abrirFormularioNovo(lat = "", lon = "") {
  limparAvisos();
  estado.editandoId = null;
  tituloForm.textContent = "Novo cliente";
  inputId.value = "";
  inputNome.value = "";
  inputEndereco.value = "";
  inputLat.value = lat;
  inputLon.value = lon;
  inputRaio.value = String(estado.raioPadrao);
  inputRaioRange.value = String(estado.raioPadrao);
  inputAtivo.checked = true;
  gavetaForm.hidden = false;
  atualizarPreviaNoMapa();
  renderizarLista();
  inputNome.focus();
}

function fecharFormulario() {
  estado.editandoId = null;
  gavetaForm.hidden = true;
  limparPreviaNoMapa();
  renderizarLista();
}

function selecionarCliente(cli) {
  limparAvisos();
  estado.editandoId = cli.id;
  tituloForm.textContent = "Editar cliente";
  inputId.value = cli.id;
  inputNome.value = cli.nome || "";
  inputEndereco.value = cli.endereco || "";
  inputLat.value = Number(cli.latitude).toFixed(6);
  inputLon.value = Number(cli.longitude).toFixed(6);
  inputRaio.value = String(cli.raio_m);
  inputRaioRange.value = String(cli.raio_m);
  inputAtivo.checked = Boolean(cli.ativo);
  gavetaForm.hidden = false;
  atualizarPreviaNoMapa();
  mapa.setView([cli.latitude, cli.longitude], Math.max(mapa.getZoom(), 14), {
    animate: true,
  });
  renderizarLista();
}

function renderizarClientesNoMapa() {
  for (const camada of estado.camadasClientes.values()) {
    mapa.removeLayer(camada);
  }
  estado.camadasClientes.clear();

  for (const cli of estado.clientes) {
    const cor = cli.ativo ? "#06B6D4" : "#94A3B8";
    const circulo = L.circle([cli.latitude, cli.longitude], {
      radius: cli.raio_m,
      color: cor,
      weight: 2,
      dashArray: "6 5",
      fillColor: cor,
      fillOpacity: 0.14,
    })
      .addTo(mapa)
      .bindTooltip(`${escaparHtml(cli.nome)} (${cli.raio_m} m)`);

    circulo.on("click", () => selecionarCliente(cli));
    estado.camadasClientes.set(cli.id, circulo);
  }
}

function renderizarLista() {
  contadorClientes.textContent = String(estado.clientes.length);
  const termo = estado.busca.trim().toLowerCase();
  const filtrados = estado.clientes.filter((cli) => {
    if (!termo) return true;
    const nome = (cli.nome || "").toLowerCase();
    const end = (cli.endereco || "").toLowerCase();
    return nome.includes(termo) || end.includes(termo);
  });

  if (estado.clientes.length === 0) {
    elLista.innerHTML = `
      <div class="estado-vazio-box">
        <svg class="icone" aria-hidden="true">
          <use href="assets/img/icons.svg#building-2"></use>
        </svg>
        <p>Nenhum cliente cadastrado ainda. Clique no mapa ou em "Novo cliente".</p>
      </div>
    `;
    return;
  }

  if (filtrados.length === 0) {
    elLista.innerHTML =
      '<div class="estado-vazio-box"><p>Nenhum cliente encontrado para a busca.</p></div>';
    return;
  }

  elLista.innerHTML = filtrados
    .map((cli) => {
      const selecionado = cli.id === estado.editandoId;
      const badge = cli.ativo
        ? '<span class="status-badge status-no-cliente">Ativo</span>'
        : '<span class="status-badge status-sem-sinal">Inativo</span>';

      return `
        <button
          type="button"
          class="cartao-motorista ${selecionado ? "selecionado" : ""}"
          data-id="${escaparHtml(cli.id)}"
        >
          <div class="avatar-motorista ${cli.ativo ? "avatar-em-rota" : "avatar-sem-sinal"}" aria-hidden="true">
            <svg class="icone" aria-hidden="true">
              <use href="assets/img/icons.svg#building-2"></use>
            </svg>
          </div>
          <div class="cartao-corpo">
            <div class="cartao-topo">
              <span class="motorista-nome">${escaparHtml(cli.nome)}</span>
              ${badge}
            </div>
            <div class="motorista-sub">${escaparHtml(cli.endereco || "Sem endereço informado")}</div>
            <div class="motorista-metricas">
              <span class="metrica-item">
                <svg class="icone icone-sm" aria-hidden="true">
                  <use href="assets/img/icons.svg#map-pin"></use>
                </svg>
                Raio: ${cli.raio_m} m
              </span>
            </div>
          </div>
        </button>
      `;
    })
    .join("");

  for (const cartao of elLista.querySelectorAll(".cartao-motorista")) {
    cartao.addEventListener("click", () => {
      const cli = estado.clientes.find((c) => c.id === cartao.dataset.id);
      if (cli) selecionarCliente(cli);
    });
  }
}

async function carregarClientes() {
  try {
    const dados = await chamarApi("/clientes");
    estado.raioPadrao = dados.raio_padrao_m || 5000;
    estado.clientes = dados.clientes || [];
    renderizarLista();
    renderizarClientesNoMapa();
  } catch (erro) {
    mostrarErro(`Erro ao carregar clientes: ${erro.message}`);
  }
}

mapa.on("click", (evento) => {
  const lat = evento.latlng.lat.toFixed(6);
  const lon = evento.latlng.lng.toFixed(6);
  if (gavetaForm.hidden) {
    abrirFormularioNovo(lat, lon);
  } else {
    inputLat.value = lat;
    inputLon.value = lon;
    atualizarPreviaNoMapa();
  }
});

inputBusca.addEventListener("input", (e) => {
  estado.busca = e.target.value;
  renderizarLista();
});

inputRaioRange.addEventListener("input", () => {
  inputRaio.value = inputRaioRange.value;
  atualizarPreviaNoMapa();
});

inputRaio.addEventListener("input", () => {
  inputRaioRange.value = inputRaio.value;
  atualizarPreviaNoMapa();
});

inputLat.addEventListener("input", atualizarPreviaNoMapa);
inputLon.addEventListener("input", atualizarPreviaNoMapa);

btnNovo.addEventListener("click", () => abrirFormularioNovo());
btnFecharForm.addEventListener("click", fecharFormulario);
btnCancelarForm.addEventListener("click", fecharFormulario);

btnRecolherPainel.addEventListener("click", () => {
  definirPainelRecolhido(!estado.painelRecolhido);
});

btnExpandirPainel.addEventListener("click", () => {
  definirPainelRecolhido(false);
});

form.addEventListener("submit", async (evento) => {
  evento.preventDefault();
  limparAvisos();

  const payload = {
    nome: inputNome.value.trim(),
    endereco: inputEndereco.value.trim() || null,
    latitude: Number.parseFloat(inputLat.value),
    longitude: Number.parseFloat(inputLon.value),
    raio_m: Number.parseInt(inputRaio.value, 10),
    ativo: inputAtivo.checked,
  };

  if (!payload.nome) {
    mostrarErro("Informe o nome do cliente.");
    return;
  }
  if (!Number.isFinite(payload.latitude) || !Number.isFinite(payload.longitude)) {
    mostrarErro("Clique no mapa ou informe latitude e longitude válidas.");
    return;
  }

  try {
    if (estado.editandoId) {
      await chamarApi(`/clientes/${estado.editandoId}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      mostrarSucesso("Cliente atualizado com sucesso.");
    } else {
      await chamarApi("/clientes", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      mostrarSucesso("Cliente cadastrado com sucesso.");
    }
    fecharFormulario();
    await carregarClientes();
  } catch (erro) {
    mostrarErro(`Não foi possível salvar: ${erro.message}`);
  }
});

carregarClientes();
