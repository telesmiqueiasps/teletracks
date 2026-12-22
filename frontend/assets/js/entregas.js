/**
 * TeleTracks — Entregas, base fixa da empresa e escolha entre até 3 rotas alternativas.
 */

import { chamarApi, escaparHtml, formatarHorario } from "./config.js";

const CENTRO_PADRAO = [-6.76, -38.23];
const CORES_PADRAO = [
  "#2563EB",
  "#EA580C",
  "#7C3AED",
  "#059669",
  "#DB2777",
  "#0891B2",
  "#CA8A04",
  "#DC2626",
];

const estado = {
  timezone: "America/Fortaleza",
  clientes: [],
  motoristas: [],
  entregas: [],
  empresa: null,
  coresPaleta: [...CORES_PADRAO],
  rotasAlternativas: [],
  rotaSelecionadaIdx: null,
  origemRotaAtual: null,
  corSelecionada: CORES_PADRAO[0],
};

const elErro = document.getElementById("caixa-erro");
const elSucesso = document.getElementById("caixa-sucesso");

// Gaveta entrega
const backdrop = document.getElementById("backdrop-entrega");
const gaveta = document.getElementById("gaveta-entrega");
const tituloGaveta = document.getElementById("titulo-gaveta-entrega");
const btnAbrirNova = document.getElementById("btn-abrir-nova-entrega");
const btnFechar = document.getElementById("btn-fechar-entrega");
const btnCancelar = document.getElementById("btn-cancelar-entrega");
const btnImprimirRota = document.getElementById("btn-imprimir-rota");
const cabecalhoImpressao = document.getElementById("cabecalho-impressao-rota");

const formEntrega = document.getElementById("form-entrega");
const inputIdEdicao = document.getElementById("entrega-id-edicao");
const selectCliente = document.getElementById("entrega-cliente");
const selectMotorista = document.getElementById("entrega-motorista");
const inputData = document.getElementById("entrega-data");
const inputOrdem = document.getElementById("entrega-ordem");
const inputNota = document.getElementById("entrega-nota");
const checkUsarEmpresa = document.getElementById("check-usar-empresa");
const labelUsarEmpresa = document.getElementById("label-usar-empresa");
const camposOrigemCustom = document.getElementById("campos-origem-custom");
const inputOrigemLat = document.getElementById("origem-lat");
const inputOrigemLon = document.getElementById("origem-lon");
const btnCalcularRotas = document.getElementById("btn-calcular-rotas");
const listaOpcoesRota = document.getElementById("lista-opcoes-rota");
const paletaCoresEl = document.getElementById("paleta-cores");

// Gaveta empresa
const backdropEmpresa = document.getElementById("backdrop-empresa");
const gavetaEmpresa = document.getElementById("gaveta-empresa");
const btnAbrirEmpresa = document.getElementById("btn-abrir-empresa");
const btnFecharEmpresa = document.getElementById("btn-fechar-empresa");
const btnCancelarEmpresa = document.getElementById("btn-cancelar-empresa");
const formEmpresa = document.getElementById("form-empresa");
const inputEmpresaNome = document.getElementById("empresa-nome");
const inputEmpresaEndereco = document.getElementById("empresa-endereco");
const inputEmpresaLat = document.getElementById("empresa-lat");
const inputEmpresaLon = document.getElementById("empresa-lon");

// Filtros e tabela
const filtroData = document.getElementById("filtro-data");
const filtroMotorista = document.getElementById("filtro-motorista");
const filtroStatus = document.getElementById("filtro-status");
const btnFiltrar = document.getElementById("btn-filtrar");
const tbodyEntregas = document.getElementById("tbody-entregas");

// Mini-mapas Leaflet (inicializados sob demanda ao abrir cada gaveta)
let mapaRota = null;
let camadasRotaPreview = [];
let marcadorOrigemPreview = null;
let marcadorDestinoPreview = null;

let mapaEmpresa = null;
let marcadorEmpresa = null;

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

function formatarKm(metros) {
  if (metros === null || metros === undefined) return "—";
  return `${(Number(metros) / 1000).toFixed(1).replace(".", ",")} km`;
}

function formatarMinutos(segundos) {
  if (segundos === null || segundos === undefined) return "—";
  const min = Math.max(1, Math.round(Number(segundos) / 60));
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  const resto = min % 60;
  return resto > 0 ? `${h}h ${resto}min` : `${h}h`;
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

function proximaCorDisponivel() {
  const usadas = new Set(
    estado.entregas
      .filter((e) => e.status === "pendente" || e.status === "no_local")
      .map((e) => (e.cor_rota || "").toUpperCase())
      .filter(Boolean)
  );
  for (const cor of estado.coresPaleta) {
    if (!usadas.has(cor.toUpperCase())) return cor;
  }
  return estado.coresPaleta[0];
}

function renderizarPaletaCores() {
  paletaCoresEl.innerHTML = estado.coresPaleta
    .map((cor) => {
      const sel = cor.toUpperCase() === estado.corSelecionada.toUpperCase();
      return `
        <button
          type="button"
          class="cor-bolinha ${sel ? "selecionada" : ""}"
          data-cor="${cor}"
          style="background:${cor};"
          aria-label="Cor ${cor}"
          aria-checked="${sel}"
          role="radio"
        ></button>
      `;
    })
    .join("");

  for (const btn of paletaCoresEl.querySelectorAll(".cor-bolinha")) {
    btn.addEventListener("click", () => {
      estado.corSelecionada = btn.dataset.cor;
      renderizarPaletaCores();
      desenharRotasPreview();
    });
  }
}

function garantirMapaRota() {
  if (!mapaRota) {
    mapaRota = L.map("mapa-rota-preview").setView(CENTRO_PADRAO, 12);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap",
    }).addTo(mapaRota);

    mapaRota.on("click", (ev) => {
      if (checkUsarEmpresa.checked) return;
      inputOrigemLat.value = ev.latlng.lat.toFixed(6);
      inputOrigemLon.value = ev.latlng.lng.toFixed(6);
      if (marcadorOrigemPreview) {
        marcadorOrigemPreview.setLatLng(ev.latlng);
      } else {
        marcadorOrigemPreview = L.marker(ev.latlng)
          .addTo(mapaRota)
          .bindTooltip("Origem personalizada");
      }
    });
  }
  setTimeout(() => mapaRota.invalidateSize(), 60);
}

function limparPreviewRotas() {
  for (const camada of camadasRotaPreview) {
    if (mapaRota) mapaRota.removeLayer(camada);
  }
  camadasRotaPreview = [];
  if (marcadorOrigemPreview && mapaRota) {
    mapaRota.removeLayer(marcadorOrigemPreview);
    marcadorOrigemPreview = null;
  }
  if (marcadorDestinoPreview && mapaRota) {
    mapaRota.removeLayer(marcadorDestinoPreview);
    marcadorDestinoPreview = null;
  }
}

function desenharRotasPreview(opcoes = {}) {
  const { modoImpressao = false } = opcoes;
  if (!mapaRota) return;
  limparPreviewRotas();

  const bounds = [];
  const boundsSelecionada = [];

  estado.rotasAlternativas.forEach((rota, idx) => {
    const selecionada = idx === estado.rotaSelecionadaIdx;
    // Na impressão, destaca apenas a rota escolhida (se houver uma selecionada)
    if (modoImpressao && estado.rotaSelecionadaIdx !== null && !selecionada) {
      return;
    }

    const linha = L.polyline(rota.coordenadas, {
      color: selecionada ? estado.corSelecionada : "#94A3B8",
      weight: selecionada ? 6 : 4,
      opacity: selecionada ? 0.95 : 0.55,
      dashArray: selecionada ? null : "6 6",
    }).addTo(mapaRota);

    linha.on("click", () => {
      estado.rotaSelecionadaIdx = idx;
      renderizarOpcoesRota();
      desenharRotasPreview();
    });

    if (selecionada) linha.bringToFront();
    camadasRotaPreview.push(linha);
    for (const pt of rota.coordenadas) {
      bounds.push(pt);
      if (selecionada) boundsSelecionada.push(pt);
    }
  });

  if (estado.origemRotaAtual) {
    const pt = [estado.origemRotaAtual.latitude, estado.origemRotaAtual.longitude];
    marcadorOrigemPreview = L.circleMarker(pt, {
      radius: 8,
      color: "#0B1220",
      fillColor: "#FFFFFF",
      fillOpacity: 1,
      weight: 3,
    })
      .addTo(mapaRota)
      .bindTooltip(`Origem: ${escaparHtml(estado.origemRotaAtual.nome)}`, {
        permanent: modoImpressao,
        direction: "top",
        offset: [0, -8],
      });
    bounds.push(pt);
    boundsSelecionada.push(pt);
  }

  const cli = estado.clientes.find((c) => c.id === selectCliente.value);
  if (cli) {
    const pt = [cli.latitude, cli.longitude];
    marcadorDestinoPreview = L.circleMarker(pt, {
      radius: 8,
      color: "#FFFFFF",
      fillColor: estado.corSelecionada,
      fillOpacity: 1,
      weight: 3,
    })
      .addTo(mapaRota)
      .bindTooltip(`Destino: ${escaparHtml(cli.nome)}`, {
        permanent: modoImpressao,
        direction: "top",
        offset: [0, -8],
      });
    bounds.push(pt);
    boundsSelecionada.push(pt);
  }

  const alvoBounds =
    modoImpressao && boundsSelecionada.length > 1 ? boundsSelecionada : bounds;
  if (alvoBounds.length > 1) {
    mapaRota.fitBounds(alvoBounds, {
      padding: modoImpressao ? [48, 48] : [28, 28],
      animate: false,
    });
  }
}

function renderizarOpcoesRota() {
  if (estado.rotasAlternativas.length === 0) {
    listaOpcoesRota.innerHTML =
      '<p class="dica-cerca">Selecione um cliente e clique em <strong>Calcular rotas</strong> para escolher entre até 3 caminhos até o destino.</p>';
    return;
  }

  listaOpcoesRota.innerHTML = estado.rotasAlternativas
    .map((rota, idx) => {
      const sel = idx === estado.rotaSelecionadaIdx;
      return `
        <button type="button" class="opcao-rota-card ${sel ? "selecionada" : ""}" data-rota-idx="${idx}">
          <div>
            <div class="opcao-rota-titulo">${escaparHtml(rota.nome)}</div>
            <div class="opcao-rota-meta">${escaparHtml(formatarKm(rota.distancia_m))} · ${escaparHtml(formatarMinutos(rota.duracao_seg))}</div>
          </div>
          <span class="status-badge ${sel ? "status-em-rota" : "status-sem-sinal"}">
            ${sel ? "Selecionada" : "Escolher"}
          </span>
        </button>
      `;
    })
    .join("");

  for (const card of listaOpcoesRota.querySelectorAll("[data-rota-idx]")) {
    card.addEventListener("click", () => {
      estado.rotaSelecionadaIdx = Number.parseInt(card.dataset.rotaIdx, 10);
      renderizarOpcoesRota();
      desenharRotasPreview();
    });
  }
}

function atualizarLabelEmpresa() {
  if (estado.empresa) {
    labelUsarEmpresa.textContent = `Partir da base da empresa (${estado.empresa.nome})`;
  } else {
    labelUsarEmpresa.textContent =
      "Partir da base fixa da empresa (ainda não cadastrada)";
  }
}

function abrirGavetaEntrega(entregaEdicao = null) {
  estado.rotasAlternativas = [];
  estado.rotaSelecionadaIdx = null;
  estado.origemRotaAtual = null;

  if (entregaEdicao) {
    tituloGaveta.textContent = "Editar entrega e rota";
    inputIdEdicao.value = entregaEdicao.id;
    selectCliente.value = entregaEdicao.cliente_id;
    selectCliente.disabled = true;
    selectMotorista.value = entregaEdicao.motorista_id;
    inputData.value = entregaEdicao.data || dataHojeLocal();
    inputOrdem.value = entregaEdicao.ordem ?? "";
    inputNota.value = entregaEdicao.nota || "";
    estado.corSelecionada = entregaEdicao.cor_rota || proximaCorDisponivel();

    if (entregaEdicao.rota_coordenadas && entregaEdicao.rota_coordenadas.length >= 2) {
      estado.rotasAlternativas = [
        {
          indice: 1,
          nome: entregaEdicao.rota_nome || "Rota salva",
          distancia_m: entregaEdicao.rota_distancia_m,
          duracao_seg: entregaEdicao.rota_duracao_seg,
          coordenadas: entregaEdicao.rota_coordenadas,
        },
      ];
      estado.rotaSelecionadaIdx = 0;
      if (entregaEdicao.origem_lat != null && entregaEdicao.origem_lon != null) {
        estado.origemRotaAtual = {
          nome: entregaEdicao.origem_nome || "Origem",
          latitude: entregaEdicao.origem_lat,
          longitude: entregaEdicao.origem_lon,
        };
      }
    }
  } else {
    tituloGaveta.textContent = "Nova entrega";
    inputIdEdicao.value = "";
    selectCliente.disabled = false;
    selectCliente.value = "";
    selectMotorista.value = "";
    inputData.value = filtroData.value || dataHojeLocal();
    inputOrdem.value = "";
    inputNota.value = "";
    estado.corSelecionada = proximaCorDisponivel();
  }

  checkUsarEmpresa.checked = Boolean(estado.empresa);
  camposOrigemCustom.hidden = checkUsarEmpresa.checked;
  atualizarLabelEmpresa();
  renderizarPaletaCores();
  renderizarOpcoesRota();

  backdrop.hidden = false;
  gaveta.hidden = false;
  garantirMapaRota();
  setTimeout(() => desenharRotasPreview(), 90);
}

function fecharGavetaEntrega() {
  backdrop.hidden = true;
  gaveta.hidden = true;
}

// --- Gaveta Base da Empresa ---
function garantirMapaEmpresa() {
  if (!mapaEmpresa) {
    const centro = estado.empresa
      ? [estado.empresa.latitude, estado.empresa.longitude]
      : CENTRO_PADRAO;
    mapaEmpresa = L.map("mapa-empresa").setView(centro, 14);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap",
    }).addTo(mapaEmpresa);

    mapaEmpresa.on("click", (ev) => {
      inputEmpresaLat.value = ev.latlng.lat.toFixed(6);
      inputEmpresaLon.value = ev.latlng.lng.toFixed(6);
      atualizarMarcadorEmpresa(ev.latlng.lat, ev.latlng.lng);
    });
  }
  setTimeout(() => {
    mapaEmpresa.invalidateSize();
    if (estado.empresa) {
      atualizarMarcadorEmpresa(estado.empresa.latitude, estado.empresa.longitude);
      mapaEmpresa.setView([estado.empresa.latitude, estado.empresa.longitude], 15);
    }
  }, 60);
}

function atualizarMarcadorEmpresa(lat, lon) {
  if (!mapaEmpresa) return;
  if (marcadorEmpresa) {
    marcadorEmpresa.setLatLng([lat, lon]);
  } else {
    marcadorEmpresa = L.marker([lat, lon]).addTo(mapaEmpresa);
  }
}

function abrirGavetaEmpresa() {
  if (estado.empresa) {
    inputEmpresaNome.value = estado.empresa.nome || "";
    inputEmpresaEndereco.value = estado.empresa.endereco || "";
    inputEmpresaLat.value = Number(estado.empresa.latitude).toFixed(6);
    inputEmpresaLon.value = Number(estado.empresa.longitude).toFixed(6);
  } else {
    inputEmpresaNome.value = "Base da Empresa";
    inputEmpresaEndereco.value = "";
    inputEmpresaLat.value = "";
    inputEmpresaLon.value = "";
  }
  backdropEmpresa.hidden = false;
  gavetaEmpresa.hidden = false;
  garantirMapaEmpresa();
}

function fecharGavetaEmpresa() {
  backdropEmpresa.hidden = true;
  gavetaEmpresa.hidden = true;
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
  const [resCli, resMot, resEmp] = await Promise.all([
    chamarApi("/clientes?apenas_ativos=true"),
    chamarApi("/motoristas?apenas_ativos=true"),
    chamarApi("/empresa").catch(() => ({ empresa: null })),
  ]);
  estado.clientes = resCli.clientes || [];
  estado.motoristas = resMot.motoristas || [];
  estado.empresa = resEmp.empresa || null;
  atualizarLabelEmpresa();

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
      '<tr><td colspan="7"><div class="estado-vazio-box"><p>Nenhuma entrega encontrada para esta data.</p></div></td></tr>';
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

      let rotaHtml = '<span class="motorista-sub">Sem rota definida</span>';
      if (e.rota_coordenadas && e.rota_coordenadas.length >= 2) {
        const cor = escaparHtml(e.cor_rota || "#2563EB");
        const nomeRota = escaparHtml(e.rota_nome || "Rota ativa");
        const km = escaparHtml(formatarKm(e.rota_distancia_m));
        const badgeDesvio = e.em_desvio_rota
          ? ' <span class="status-badge badge-desvio">Fora da rota</span>'
          : "";
        rotaHtml = `
          <div class="rota-chip-tabela">
            <span class="rota-ponto-cor" style="background:${cor};"></span>
            <span>${nomeRota} (${km})</span>
            ${badgeDesvio}
          </div>
        `;
      }

      return `
        <tr>
          <td>${e.ordem ?? "—"}</td>
          <td>
            <strong>${escaparHtml(e.cliente_nome)}</strong>
            ${notaHtml}
          </td>
          <td>${escaparHtml(e.motorista_nome)}</td>
          <td>${rotaHtml}</td>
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
            <div style="display:flex; gap:6px; align-items:center;">
              <button type="button" class="btn-tt btn-tt-sm" data-editar-entrega="${escaparHtml(e.id)}">
                Rota
              </button>
              <select class="campo-select campo-select-sm" data-status-entrega="${escaparHtml(e.id)}" aria-label="Alterar status">
                <option value="pendente" ${e.status === "pendente" ? "selected" : ""}>Pendente</option>
                <option value="no_local" ${e.status === "no_local" ? "selected" : ""}>No local</option>
                <option value="concluida" ${e.status === "concluida" ? "selected" : ""}>Concluída</option>
                <option value="cancelada" ${e.status === "cancelada" ? "selected" : ""}>Cancelada</option>
              </select>
            </div>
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

  for (const btn of tbodyEntregas.querySelectorAll("[data-editar-entrega]")) {
    btn.addEventListener("click", () => {
      const entrega = estado.entregas.find(
        (item) => item.id === btn.dataset.editarEntrega
      );
      if (entrega) abrirGavetaEntrega(entrega);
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
    if (Array.isArray(dados.cores_paleta) && dados.cores_paleta.length > 0) {
      estado.coresPaleta = dados.cores_paleta;
    }
    renderizarEntregas();
  } catch (erro) {
    mostrarErro(`Erro ao carregar entregas: ${erro.message}`);
  }
}

// Calcular até 3 rotas alternativas via OSRM
btnCalcularRotas.addEventListener("click", async () => {
  if (!selectCliente.value) {
    mostrarErro("Selecione o cliente de destino antes de calcular as rotas.");
    return;
  }

  const body = { cliente_id: selectCliente.value };
  if (!checkUsarEmpresa.checked) {
    const lat = Number.parseFloat(inputOrigemLat.value);
    const lon = Number.parseFloat(inputOrigemLon.value);
    if (Number.isNaN(lat) || Number.isNaN(lon)) {
      mostrarErro("Clique no mini-mapa ou informe latitude e longitude da origem.");
      return;
    }
    body.origem_lat = lat;
    body.origem_lon = lon;
  }

  btnCalcularRotas.disabled = true;
  btnCalcularRotas.textContent = "Calculando...";
  try {
    const res = await chamarApi("/entregas/calcular-rotas", {
      method: "POST",
      body: JSON.stringify(body),
    });
    estado.rotasAlternativas = res.rotas || [];
    estado.origemRotaAtual = res.origem || null;
    estado.rotaSelecionadaIdx = estado.rotasAlternativas.length > 0 ? 0 : null;
    renderizarOpcoesRota();
    desenharRotasPreview();
  } catch (erro) {
    mostrarErro(`Erro ao calcular rotas: ${erro.message}`);
  } finally {
    btnCalcularRotas.disabled = false;
    btnCalcularRotas.textContent = "Calcular rotas";
  }
});

checkUsarEmpresa.addEventListener("change", () => {
  camposOrigemCustom.hidden = checkUsarEmpresa.checked;
});

formEntrega.addEventListener("submit", async (e) => {
  e.preventDefault();
  const rotaEscolhida =
    estado.rotaSelecionadaIdx !== null
      ? estado.rotasAlternativas[estado.rotaSelecionadaIdx]
      : null;

  const payload = {
    motorista_id: selectMotorista.value,
    data: inputData.value,
    ordem: inputOrdem.value ? Number.parseInt(inputOrdem.value, 10) : null,
    nota: inputNota.value.trim() || null,
  };

  if (rotaEscolhida) {
    payload.rota_nome = rotaEscolhida.nome;
    payload.rota_distancia_m = rotaEscolhida.distancia_m;
    payload.rota_duracao_seg = rotaEscolhida.duracao_seg;
    payload.rota_coordenadas = rotaEscolhida.coordenadas;
    payload.cor_rota = estado.corSelecionada;
    if (estado.origemRotaAtual) {
      payload.origem_nome = estado.origemRotaAtual.nome;
      payload.origem_lat = estado.origemRotaAtual.latitude;
      payload.origem_lon = estado.origemRotaAtual.longitude;
    }
  }

  const idEdicao = inputIdEdicao.value;
  try {
    if (idEdicao) {
      await chamarApi(`/entregas/${idEdicao}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      mostrarSucesso("Entrega e rota atualizadas com sucesso.");
    } else {
      payload.cliente_id = selectCliente.value;
      await chamarApi("/entregas", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      mostrarSucesso("Entrega cadastrada com sucesso.");
    }
    filtroData.value = inputData.value;
    fecharGavetaEntrega();
    await carregarEntregas();
  } catch (erro) {
    mostrarErro(`Erro ao salvar entrega: ${erro.message}`);
  }
});

formEmpresa.addEventListener("submit", async (e) => {
  e.preventDefault();
  const lat = Number.parseFloat(inputEmpresaLat.value);
  const lon = Number.parseFloat(inputEmpresaLon.value);
  if (Number.isNaN(lat) || Number.isNaN(lon)) {
    mostrarErro("Clique no mapa para definir a localização da empresa.");
    return;
  }

  try {
    const res = await chamarApi("/empresa", {
      method: "PUT",
      body: JSON.stringify({
        nome: inputEmpresaNome.value.trim(),
        endereco: inputEmpresaEndereco.value.trim() || null,
        latitude: lat,
        longitude: lon,
      }),
    });
    estado.empresa = res.empresa;
    atualizarLabelEmpresa();
    fecharGavetaEmpresa();
    mostrarSucesso("Base fixa da empresa salva com sucesso.");
  } catch (erro) {
    mostrarErro(`Erro ao salvar base da empresa: ${erro.message}`);
  }
});

function imprimirRotaAtual() {
  const cli = estado.clientes.find((c) => c.id === selectCliente.value);
  const mot = estado.motoristas.find((m) => m.id === selectMotorista.value);
  const rota =
    estado.rotaSelecionadaIdx !== null
      ? estado.rotasAlternativas[estado.rotaSelecionadaIdx]
      : null;

  const clienteNome = escaparHtml(cli ? cli.nome : "Não selecionado");
  const motoristaNome = escaparHtml(mot ? mot.nome : "Não selecionado");
  const dataTexto = escaparHtml(inputData.value || "—");
  const origemNome = escaparHtml(
    estado.origemRotaAtual?.nome || estado.empresa?.nome || "—"
  );
  const rotaInfo = rota
    ? `${escaparHtml(rota.nome)} · ${escaparHtml(formatarKm(rota.distancia_m))} · ${escaparHtml(formatarMinutos(rota.duracao_seg))}`
    : "Sem rota traçada";
  const notaTexto = escaparHtml(inputNota.value.trim() || "—");

  cabecalhoImpressao.innerHTML = `
    <h2>TeleTracks — Rota de Entrega</h2>
    <div class="impressao-meta-grid">
      <div><strong>Cliente:</strong> ${clienteNome}</div>
      <div><strong>Motorista:</strong> ${motoristaNome}</div>
      <div><strong>Data:</strong> ${dataTexto}</div>
      <div><strong>Origem:</strong> ${origemNome}</div>
      <div><strong>Rota:</strong> ${rotaInfo}</div>
      <div><strong>Obs. / NF:</strong> ${notaTexto}</div>
    </div>
  `;

  document.body.classList.add("imprimindo-rota");

  const limparAposImpressao = () => {
    document.body.classList.remove("imprimindo-rota");
    if (mapaRota) {
      setTimeout(() => {
        mapaRota.invalidateSize(false);
        desenharRotasPreview({ modoImpressao: false });
      }, 80);
    }
    window.removeEventListener("afterprint", limparAposImpressao);
  };
  window.addEventListener("afterprint", limparAposImpressao);

  // Recalcula o tamanho e o zoom do Leaflet já nas dimensões exatas da folha antes de abrir o print
  setTimeout(() => {
    if (mapaRota) {
      mapaRota.invalidateSize(false);
      desenharRotasPreview({ modoImpressao: true });
    }
    setTimeout(() => {
      window.print();
    }, 550);
  }, 100);
}

btnAbrirNova.addEventListener("click", () => abrirGavetaEntrega(null));
btnFechar.addEventListener("click", fecharGavetaEntrega);
btnCancelar.addEventListener("click", fecharGavetaEntrega);
backdrop.addEventListener("click", fecharGavetaEntrega);
if (btnImprimirRota) {
  btnImprimirRota.addEventListener("click", imprimirRotaAtual);
}

btnAbrirEmpresa.addEventListener("click", abrirGavetaEmpresa);
btnFecharEmpresa.addEventListener("click", fecharGavetaEmpresa);
btnCancelarEmpresa.addEventListener("click", fecharGavetaEmpresa);
backdropEmpresa.addEventListener("click", fecharGavetaEmpresa);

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
