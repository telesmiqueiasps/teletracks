/**
 * TeleTracks — Relatórios de permanência, exportação CSV e trajeto diário.
 */

import { API_URL, chamarApi, escaparHtml, formatarHorario } from "./config.js";

const CENTRO_PADRAO = [-6.76, -38.23];

const estado = {
  timezone: "America/Fortaleza",
  camadaTrajeto: null,
};

const elErro = document.getElementById("caixa-erro");
const elResVisitas = document.getElementById("res-visitas");
const elResTotal = document.getElementById("res-total");
const elResMedia = document.getElementById("res-media");

const filtroInicio = document.getElementById("filtro-inicio");
const filtroFim = document.getElementById("filtro-fim");
const filtroMotorista = document.getElementById("filtro-motorista");
const filtroCliente = document.getElementById("filtro-cliente");
const btnFiltrar = document.getElementById("btn-filtrar");
const btnExportarCsv = document.getElementById("btn-exportar-csv");
const tbodyRelatorio = document.getElementById("tbody-relatorio");

const selectTrajetoDisp = document.getElementById("trajeto-dispositivo");
const inputTrajetoData = document.getElementById("trajeto-data");
const btnCarregarTrajeto = document.getElementById("btn-carregar-trajeto");
const infoTrajeto = document.getElementById("info-trajeto");

const mapaTrajeto = L.map("mapa-trajeto", { zoomControl: false }).setView(
  CENTRO_PADRAO,
  13
);
L.control.zoom({ position: "bottomright" }).addTo(mapaTrajeto);

L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap",
}).addTo(mapaTrajeto);

const tilePane = mapaTrajeto.getPane("tilePane");
if (tilePane) {
  tilePane.style.filter = "saturate(0.55) brightness(1.03)";
}

function formatarDataIso(dataObj) {
  const ano = dataObj.getFullYear();
  const mes = String(dataObj.getMonth() + 1).padStart(2, "0");
  const dia = String(dataObj.getDate()).padStart(2, "0");
  return `${ano}-${mes}-${dia}`;
}

function formatarDuracao(segundos) {
  if (segundos === null || segundos === undefined) return "—";
  const total = Math.max(0, Number(segundos));
  const min = Math.round(total / 60);
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  const resto = min % 60;
  return resto > 0 ? `${h}h ${resto}min` : `${h}h`;
}

function mostrarErro(msg) {
  elErro.textContent = msg;
  elErro.hidden = false;
}

function limparErro() {
  elErro.hidden = true;
}

function montarQueryFiltros() {
  const params = new URLSearchParams();
  if (filtroInicio.value) params.set("inicio", filtroInicio.value);
  if (filtroFim.value) params.set("fim", filtroFim.value);
  if (filtroMotorista.value) params.set("motorista_id", filtroMotorista.value);
  if (filtroCliente.value) params.set("cliente_id", filtroCliente.value);
  return params.toString();
}

async function carregarApoio() {
  const [resMot, resCli, resDisp] = await Promise.all([
    chamarApi("/motoristas"),
    chamarApi("/clientes"),
    chamarApi("/dispositivos"),
  ]);

  const motoristas = resMot.motoristas || [];
  const clientes = resCli.clientes || [];
  const dispositivos = resDisp.dispositivos || [];

  filtroMotorista.innerHTML =
    '<option value="">Todos</option>' +
    motoristas
      .map(
        (m) =>
          `<option value="${escaparHtml(m.id)}">${escaparHtml(m.nome)}</option>`
      )
      .join("");

  filtroCliente.innerHTML =
    '<option value="">Todos</option>' +
    clientes
      .map(
        (c) =>
          `<option value="${escaparHtml(c.id)}">${escaparHtml(c.nome)}</option>`
      )
      .join("");

  selectTrajetoDisp.innerHTML =
    '<option value="">Selecione...</option>' +
    dispositivos
      .map((d) => {
        const rotulo = d.motorista_nome
          ? `${d.motorista_nome} (${d.identificador})`
          : d.identificador;
        return `<option value="${escaparHtml(d.id)}">${escaparHtml(rotulo)}</option>`;
      })
      .join("");

  if (dispositivos.length > 0) {
    selectTrajetoDisp.value = dispositivos[0].id;
  }
}

async function carregarRelatorio() {
  limparErro();
  try {
    const query = montarQueryFiltros();
    const dados = await chamarApi(`/relatorios/permanencia?${query}`);
    estado.timezone = dados.timezone || "America/Fortaleza";

    const resumo = dados.resumo || {};
    elResVisitas.textContent = String(resumo.total_visitas ?? 0);
    elResTotal.textContent = formatarDuracao(resumo.tempo_total_seg ?? 0);
    elResMedia.textContent = formatarDuracao(resumo.tempo_medio_seg ?? 0);

    const itens = dados.itens || [];
    if (itens.length === 0) {
      tbodyRelatorio.innerHTML =
        '<tr><td colspan="6"><div class="estado-vazio-box"><p>Nenhuma visita registrada neste período.</p></div></td></tr>';
      return;
    }

    tbodyRelatorio.innerHTML = itens
      .map((item) => {
        const chegada = formatarHorario(item.chegada, estado.timezone);
        const saida = formatarHorario(item.saida, estado.timezone);
        const duracao = formatarDuracao(item.duracao_seg);
        const badge =
          item.estado === "encerrada"
            ? '<span class="status-badge badge-concluida">Encerrada</span>'
            : '<span class="status-badge badge-no-local">Em andamento</span>';

        return `
          <tr>
            <td><strong>${escaparHtml(item.cliente_nome)}</strong></td>
            <td>${escaparHtml(item.motorista_nome)}</td>
            <td>${escaparHtml(chegada)}</td>
            <td>${escaparHtml(saida)}</td>
            <td><strong>${escaparHtml(duracao)}</strong></td>
            <td>${badge}</td>
          </tr>
        `;
      })
      .join("");
  } catch (erro) {
    mostrarErro(`Erro ao carregar relatório: ${erro.message}`);
  }
}

async function exportarCsv() {
  limparErro();
  try {
    const query = montarQueryFiltros();
    const headers = new Headers();
    const token = localStorage.getItem("rastreio_token");
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }

    const resp = await fetch(`${API_URL}/relatorios/permanencia.csv?${query}`, {
      headers,
    });
    if (!resp.ok) {
      throw new Error(`Erro HTTP ${resp.status}`);
    }

    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `permanencia_${filtroInicio.value}_${filtroFim.value}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch (erro) {
    mostrarErro(`Não foi possível exportar o CSV: ${erro.message}`);
  }
}

async function carregarTrajeto() {
  limparErro();
  const dispId = selectTrajetoDisp.value;
  if (!dispId) {
    infoTrajeto.textContent = "Selecione um aparelho para visualizar o trajeto.";
    return;
  }

  try {
    const data = inputTrajetoData.value;
    const dados = await chamarApi(
      `/dispositivos/${dispId}/trajeto?data=${encodeURIComponent(data)}`
    );
    const pontos = dados.pontos || [];

    if (estado.camadaTrajeto) {
      mapaTrajeto.removeLayer(estado.camadaTrajeto);
      estado.camadaTrajeto = null;
    }

    if (pontos.length === 0) {
      infoTrajeto.textContent = "Nenhum ponto GPS registrado nesta data.";
      return;
    }

    const coords = pontos.map((p) => [p.latitude, p.longitude]);
    const grupo = L.featureGroup();

    L.polyline(coords, {
      color: "#2563EB",
      weight: 4,
      opacity: 0.85,
    }).addTo(grupo);

    const primeiro = pontos[0];
    const ultimo = pontos[pontos.length - 1];

    L.circleMarker([primeiro.latitude, primeiro.longitude], {
      radius: 7,
      color: "#FFFFFF",
      weight: 2,
      fillColor: "#16A34A",
      fillOpacity: 1,
    })
      .bindTooltip(
        `Início: ${escaparHtml(formatarHorario(primeiro.fix_time, estado.timezone))}`
      )
      .addTo(grupo);

    L.circleMarker([ultimo.latitude, ultimo.longitude], {
      radius: 7,
      color: "#FFFFFF",
      weight: 2,
      fillColor: "#DC2626",
      fillOpacity: 1,
    })
      .bindTooltip(
        `Fim: ${escaparHtml(formatarHorario(ultimo.fix_time, estado.timezone))}`
      )
      .addTo(grupo);

    grupo.addTo(mapaTrajeto);
    estado.camadaTrajeto = grupo;
    mapaTrajeto.fitBounds(grupo.getBounds(), { padding: [36, 36], maxZoom: 16 });

    infoTrajeto.textContent = `${pontos.length} pontos registrados em ${dados.data}`;
  } catch (erro) {
    mostrarErro(`Erro ao carregar trajeto: ${erro.message}`);
  }
}

// Datas padrão: últimos 7 dias para relatório e hoje para trajeto
const hoje = new Date();
const seteDiasAtras = new Date(hoje);
seteDiasAtras.setDate(hoje.getDate() - 6);

filtroInicio.value = formatarDataIso(seteDiasAtras);
filtroFim.value = formatarDataIso(hoje);
inputTrajetoData.value = formatarDataIso(hoje);

btnFiltrar.addEventListener("click", carregarRelatorio);
btnExportarCsv.addEventListener("click", exportarCsv);
btnCarregarTrajeto.addEventListener("click", carregarTrajeto);

carregarApoio()
  .then(() => Promise.all([carregarRelatorio(), carregarTrajeto()]))
  .catch((erro) => mostrarErro(`Erro inicial: ${erro.message}`));
