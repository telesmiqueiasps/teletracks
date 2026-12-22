/**
 * TeleTracks — Mapa em tempo real (Leaflet + OpenStreetMap).
 * Consome as rotas existentes (/mapa/atual, /clientes, /visitas, /entregas, /alertas)
 * sem alterar API, banco ou regras de negócio.
 */

import {
  chamarApi,
  escaparHtml,
  formatarHorario,
} from "./config.js";

const INTERVALO_ATUALIZACAO_MS = 15_000;
const CENTRO_PADRAO = [-6.76, -38.23];
const LIMITE_DESATUALIZADO_MIN = 5;
const VELOCIDADE_MIN_MOVIMENTO_KMH = 3;
const CORES_ROTAS_FALLBACK = [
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
  dispositivos: [],
  clientes: [],
  visitas: [],
  entregasHoje: [],
  alertas: [],
  empresa: null,
  busca: "",
  filtroStatus: "todos",
  selecionadoId: null,
  jaEnquadrou: false,
  carregouUmaVez: false,
  painelRecolhido: false,
  ultimoAlertaId: null,
  marcadores: new Map(),
  circulosClientes: new Map(),
  rotasEntregas: new Map(),
  marcadorEmpresa: null,
};

const palcoMapa = document.getElementById("palco-mapa");
const painelMotoristas = document.getElementById("painel-motoristas");
const btnRecolherPainel = document.getElementById("btn-recolher-painel");
const btnExpandirPainel = document.getElementById("btn-expandir-painel");
const contadorExpandir = document.getElementById("contador-expandir");

const elTotal = document.getElementById("cont-total");
const elOnline = document.getElementById("cont-online");
const elSemSinal = document.getElementById("cont-sem-sinal");
const elLista = document.getElementById("lista-veiculos");
const elAtualizacao = document.getElementById("texto-atualizacao");
const elBusca = document.getElementById("campo-busca");
const bannerErro = document.getElementById("banner-erro");
const textoErro = document.getElementById("texto-erro");
const btnTentarNovamente = document.getElementById("btn-tentar-novamente");

const btnAtualizar = document.getElementById("btn-atualizar");
const btnEnquadrar = document.getElementById("btn-enquadrar");
const btnAlertas = document.getElementById("btn-alertas");
const badgeAlertas = document.getElementById("badge-alertas");
const gavetaAlertas = document.getElementById("gaveta-alertas");
const btnFecharAlertas = document.getElementById("btn-fechar-alertas");
const listaAlertas = document.getElementById("lista-alertas");
const btnMarcarLidos = document.getElementById("btn-marcar-lidos");
const toggleSomAlertas = document.getElementById("toggle-som-alertas");

const detalheCard = document.getElementById("detalhe-motorista");
const detalheNome = document.getElementById("detalhe-nome");
const detalheSubtitulo = document.getElementById("detalhe-subtitulo");
const detalheStatus = document.getElementById("detalhe-status");
const detalheChegada = document.getElementById("detalhe-chegada");
const detalheTempo = document.getElementById("detalhe-tempo");
const detalheSaida = document.getElementById("detalhe-saida");
const btnFecharDetalhe = document.getElementById("btn-fechar-detalhe");

// Mapa Leaflet com zoom reposicionado no canto inferior direito
const mapa = L.map("mapa", { zoomControl: false }).setView(CENTRO_PADRAO, 13);
L.control.zoom({ position: "bottomright" }).addTo(mapa);

L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap",
}).addTo(mapa);

if (toggleSomAlertas) {
  toggleSomAlertas.checked =
    localStorage.getItem("rastreio_som_alertas") === "true";
  toggleSomAlertas.addEventListener("change", () => {
    localStorage.setItem(
      "rastreio_som_alertas",
      String(toggleSomAlertas.checked)
    );
  });
}

function tocarBipeAlerta() {
  if (!toggleSomAlertas || !toggleSomAlertas.checked) return;
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const ganho = ctx.createGain();
    osc.type = "sine";
    osc.frequency.value = 880;
    ganho.gain.value = 0.08;
    osc.connect(ganho);
    ganho.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.18);
  } catch {
    // Ignora bloqueio de autoplay
  }
}

function formatarHoraCurta(iso, tz) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  try {
    return new Intl.DateTimeFormat("pt-BR", {
      timeZone: tz,
      hour: "2-digit",
      minute: "2-digit",
    }).format(d);
  } catch {
    return d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  }
}

function formatarIdadeCurta(minutos) {
  if (minutos === null || minutos === undefined) return "—";
  if (minutos <= 0) return "agora";
  if (minutos < 60) return `${minutos} min`;
  const h = Math.floor(minutos / 60);
  const m = minutos % 60;
  return m > 0 ? `${h}h ${m}min` : `${h}h`;
}

function formatarDuracaoMinutos(segundos) {
  if (segundos === null || segundos === undefined) return "—";
  const min = Math.max(0, Math.round(Number(segundos) / 60));
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  const resto = min % 60;
  return resto > 0 ? `${h}h ${resto}min` : `${h}h`;
}

function nomeExibicao(disp) {
  return disp.placa || disp.motorista_nome || disp.identificador || "Sem nome";
}

function textoPlacaMarcador(disp) {
  if (disp.placa) return String(disp.placa).toUpperCase();
  return disp.motorista_nome || disp.identificador || "—";
}

function iniciais(texto) {
  const partes = texto.trim().split(/\s+/).filter(Boolean);
  if (partes.length === 0) return "?";
  if (partes.length === 1) return partes[0].slice(0, 2).toUpperCase();
  return (partes[0][0] + partes[partes.length - 1][0]).toUpperCase();
}

function idadePosicaoMinutos(disp) {
  if (!disp.ultimo_fix) return disp.minutos_sem_sinal;
  const dt = new Date(disp.ultimo_fix);
  if (Number.isNaN(dt.getTime())) return disp.minutos_sem_sinal;
  return Math.max(0, Math.floor((Date.now() - dt.getTime()) / 60_000));
}

function obterVisitaConfirmadaAberta(dispId) {
  return (
    estado.visitas.find(
      (v) =>
        v.dispositivo_id === dispId &&
        v.estado === "confirmada" &&
        !v.saida
    ) || null
  );
}

function obterUltimaVisita(dispId) {
  return (
    estado.visitas.find(
      (v) =>
        v.dispositivo_id === dispId &&
        (v.estado === "confirmada" || v.estado === "encerrada")
    ) || null
  );
}

function obterProximaEntrega(disp) {
  if (!disp.motorista_id) return null;
  return (
    estado.entregasHoje.find(
      (e) =>
        e.motorista_id === disp.motorista_id &&
        (e.status === "no_local" || e.status === "pendente")
    ) || null
  );
}

/**
 * Classificação de status:
 * 1. Sem sinal (>= 15 min sem receber)
 * 2. Desatualizado (posição com mais de 5 min)
 * 3. No cliente (visita confirmada aberta)
 * 4. Parado (velocidade ausente ou abaixo de 3 km/h)
 * 5. Em rota (em movimento >= 3 km/h)
 */
function calcularStatus(disp) {
  const visitaAberta = obterVisitaConfirmadaAberta(disp.dispositivo_id);
  const idadeFix = idadePosicaoMinutos(disp);

  if (disp.sem_sinal) {
    return {
      chave: "sem_sinal",
      rotulo: "Sem sinal",
      classeBadge: "status-sem-sinal",
      classeAvatar: "avatar-sem-sinal",
      classeMarcador: "marcador-sem-sinal",
      ocultarVelocidade: true,
      visitaAberta,
    };
  }

  if (idadeFix !== null && idadeFix > LIMITE_DESATUALIZADO_MIN) {
    return {
      chave: "desatualizado",
      rotulo: "Desatualizado",
      classeBadge: "status-desatualizado",
      classeAvatar: "avatar-desatualizado",
      classeMarcador: "marcador-desatualizado",
      ocultarVelocidade: true,
      visitaAberta,
    };
  }

  if (visitaAberta) {
    return {
      chave: "no_cliente",
      rotulo: "No cliente",
      classeBadge: "status-no-cliente",
      classeAvatar: "avatar-no-cliente",
      classeMarcador: "marcador-no-cliente",
      ocultarVelocidade: false,
      visitaAberta,
    };
  }

  const velocidade =
    disp.velocidade_kmh !== null && disp.velocidade_kmh !== undefined
      ? Number(disp.velocidade_kmh)
      : 0;

  if (Number.isNaN(velocidade) || velocidade < VELOCIDADE_MIN_MOVIMENTO_KMH) {
    return {
      chave: "parado",
      rotulo: "Parado",
      classeBadge: "status-parado",
      classeAvatar: "avatar-parado",
      classeMarcador: "marcador-parado",
      ocultarVelocidade: false,
      visitaAberta: null,
    };
  }

  return {
    chave: "em_rota",
    rotulo: "Em rota",
    classeBadge: "status-em-rota",
    classeAvatar: "avatar-em-rota",
    classeMarcador: "marcador-em-rota",
    ocultarVelocidade: false,
    visitaAberta: null,
  };
}

function textoSubtituloCartao(disp, st) {
  if (st.visitaAberta) {
    const seg = Math.max(
      0,
      Math.floor((Date.now() - new Date(st.visitaAberta.chegada).getTime()) / 1000)
    );
    return `${st.visitaAberta.cliente_nome} · há ${formatarDuracaoMinutos(seg)}`;
  }
  const entrega = obterProximaEntrega(disp);
  if (entrega) {
    if (entrega.em_desvio_rota) {
      return `Fora da rota · destino: ${entrega.cliente_nome}`;
    }
    return `A caminho: ${entrega.cliente_nome}`;
  }
  if (disp.motorista_nome && disp.identificador) {
    return `Aparelho: ${disp.identificador}`;
  }
  if (disp.latitude !== null && disp.longitude !== null) {
    return `Última posição: ${Number(disp.latitude).toFixed(4)}, ${Number(
      disp.longitude
    ).toFixed(4)}`;
  }
  return "Aguardando primeira posição";
}

function textoVelocidade(disp, st) {
  if (st.ocultarVelocidade) return "—";
  if (disp.velocidade_kmh === null || disp.velocidade_kmh === undefined) {
    return "—";
  }
  return `${Math.round(disp.velocidade_kmh)} km/h`;
}

function criarIconeMarcador(disp, st, selecionado) {
  const placa = escaparHtml(textoPlacaMarcador(disp));
  const vel = textoVelocidade(disp, st);
  const textoEtiqueta = st.ocultarVelocidade
    ? `${st.rotulo}`
    : `${st.rotulo} · ${vel}`;

  const etiquetaHtml = selecionado
    ? `<div class="marcador-etiqueta">${textoEtiqueta}</div>`
    : "";

  return L.divIcon({
    className: "marcador-suave",
    html: `
      <div class="marcador-wrap ${st.classeMarcador}">
        <span class="marcador-halo"></span>
        <div class="marcador-circulo">
          <svg class="icone icone-md" aria-hidden="true">
            <use href="assets/img/icons.svg#truck"></use>
          </svg>
        </div>
        <div class="marcador-placa">${placa}</div>
        ${etiquetaHtml}
      </div>
    `,
    iconSize: [46, 46],
    iconAnchor: [23, 23],
  });
}

function atualizarMarcadores() {
  const idsAtuais = new Set();

  for (const disp of estado.dispositivos) {
    if (disp.latitude === null || disp.longitude === null) continue;
    idsAtuais.add(disp.dispositivo_id);

    const st = calcularStatus(disp);
    const selecionado = disp.dispositivo_id === estado.selecionadoId;
    const coords = [disp.latitude, disp.longitude];
    const icone = criarIconeMarcador(disp, st, selecionado);

    const existente = estado.marcadores.get(disp.dispositivo_id);
    if (existente) {
      existente.setLatLng(coords);
      existente.setIcon(icone);
      existente.setZIndexOffset(selecionado ? 500 : 0);
    } else {
      const marcador = L.marker(coords, {
        icon: icone,
        zIndexOffset: selecionado ? 500 : 0,
      }).addTo(mapa);
      marcador.on("click", () => selecionarDispositivo(disp.dispositivo_id));
      estado.marcadores.set(disp.dispositivo_id, marcador);
    }
  }

  for (const [id, marcador] of estado.marcadores.entries()) {
    if (!idsAtuais.has(id)) {
      mapa.removeLayer(marcador);
      estado.marcadores.delete(id);
    }
  }
}

function renderizarResumo() {
  const total = estado.dispositivos.length;
  const semSinal = estado.dispositivos.filter((d) => d.sem_sinal).length;
  const online = total - semSinal;

  elTotal.textContent = String(total);
  elOnline.textContent = String(online);
  elSemSinal.textContent = String(semSinal);
  contadorExpandir.textContent = `${online}/${total}`;
}

function renderizarLista() {
  const termo = estado.busca.trim().toLowerCase();

  const filtrados = estado.dispositivos.filter((disp) => {
    const st = calcularStatus(disp);

    if (estado.filtroStatus === "em_rota" && st.chave !== "em_rota") return false;
    if (estado.filtroStatus === "parado" && st.chave !== "parado") return false;
    if (estado.filtroStatus === "no_cliente" && st.chave !== "no_cliente") return false;
    if (estado.filtroStatus === "sem_sinal" && st.chave !== "sem_sinal") return false;

    if (!termo) return true;
    const nome = (disp.motorista_nome || "").toLowerCase();
    const id = (disp.identificador || "").toLowerCase();
    return nome.includes(termo) || id.includes(termo);
  });

  if (estado.dispositivos.length === 0) {
    elLista.innerHTML = `
      <div class="estado-vazio-box">
        <svg class="icone" aria-hidden="true">
          <use href="assets/img/icons.svg#truck"></use>
        </svg>
        <p>Nenhum aparelho cadastrado ainda.</p>
        <a href="motoristas.html" class="btn-primario-link">Cadastrar aparelho</a>
      </div>
    `;
    return;
  }

  if (filtrados.length === 0) {
    elLista.innerHTML = `
      <div class="estado-vazio-box">
        <svg class="icone" aria-hidden="true">
          <use href="assets/img/icons.svg#search"></use>
        </svg>
        <p>Nenhum motorista encontrado com esse filtro.</p>
      </div>
    `;
    return;
  }

  elLista.innerHTML = filtrados
    .map((disp) => {
      const st = calcularStatus(disp);
      const nome = escaparHtml(nomeExibicao(disp));
      const sigla = escaparHtml(iniciais(nomeExibicao(disp)));
      const sub = escaparHtml(textoSubtituloCartao(disp, st));
      const vel = escaparHtml(textoVelocidade(disp, st));
      const batValor = disp.bateria;
      const batTexto =
        batValor !== null && batValor !== undefined ? `${batValor}%` : "—";
      const batClasse =
        batValor !== null && batValor !== undefined && batValor < 15
          ? "metrica-item metrica-bateria-baixa"
          : "metrica-item";
      const idade = escaparHtml(formatarIdadeCurta(disp.minutos_sem_sinal));
      const selecionado = disp.dispositivo_id === estado.selecionadoId;

      return `
        <button
          type="button"
          class="cartao-motorista ${selecionado ? "selecionado" : ""}"
          data-id="${escaparHtml(disp.dispositivo_id)}"
        >
          <div class="avatar-motorista ${st.classeAvatar}" aria-hidden="true">${sigla}</div>
          <div class="cartao-corpo">
            <div class="cartao-topo">
              <span class="motorista-nome">${nome}</span>
              <span class="status-badge ${st.classeBadge}">${escaparHtml(st.rotulo)}</span>
            </div>
            <div class="motorista-sub">${sub}</div>
            <div class="motorista-metricas">
              <span class="metrica-item">
                <svg class="icone icone-sm" aria-hidden="true">
                  <use href="assets/img/icons.svg#gauge"></use>
                </svg>
                ${vel}
              </span>
              <span class="${batClasse}">
                <svg class="icone icone-sm" aria-hidden="true">
                  <use href="assets/img/icons.svg#battery-medium"></use>
                </svg>
                ${batTexto}
              </span>
              <span class="metrica-item">
                <svg class="icone icone-sm" aria-hidden="true">
                  <use href="assets/img/icons.svg#clock"></use>
                </svg>
                ${idade}
              </span>
            </div>
          </div>
        </button>
      `;
    })
    .join("");

  for (const cartao of elLista.querySelectorAll(".cartao-motorista")) {
    cartao.addEventListener("click", () => {
      selecionarDispositivo(cartao.dataset.id);
    });
  }
}

function renderizarDetalhe() {
  if (!estado.selecionadoId) {
    detalheCard.hidden = true;
    return;
  }

  const disp = estado.dispositivos.find(
    (d) => d.dispositivo_id === estado.selecionadoId
  );
  if (!disp) {
    detalheCard.hidden = true;
    return;
  }

  const st = calcularStatus(disp);
  const entrega = obterProximaEntrega(disp);
  const ultimaVisita = obterUltimaVisita(disp.dispositivo_id);

  detalheNome.textContent = nomeExibicao(disp);
  detalheStatus.textContent = st.rotulo;
  detalheStatus.className = `status-badge ${st.classeBadge}`;

  if (entrega) {
    const nota = entrega.nota ? ` · ${entrega.nota}` : "";
    detalheSubtitulo.textContent = `Próxima entrega: ${entrega.cliente_nome}${nota}`;
  } else if (st.visitaAberta) {
    detalheSubtitulo.textContent = `No cliente: ${st.visitaAberta.cliente_nome}`;
  } else {
    detalheSubtitulo.textContent = "Sem entrega pendente para hoje";
  }

  if (ultimaVisita) {
    detalheChegada.textContent = formatarHoraCurta(
      ultimaVisita.chegada,
      estado.timezone
    );
    detalheSaida.textContent = formatarHoraCurta(
      ultimaVisita.saida,
      estado.timezone
    );
    if (ultimaVisita.duracao_seg !== null && ultimaVisita.duracao_seg !== undefined) {
      detalheTempo.textContent = formatarDuracaoMinutos(ultimaVisita.duracao_seg);
    } else if (ultimaVisita.chegada && !ultimaVisita.saida) {
      const seg = Math.max(
        0,
        Math.floor((Date.now() - new Date(ultimaVisita.chegada).getTime()) / 1000)
      );
      detalheTempo.textContent = formatarDuracaoMinutos(seg);
    } else {
      detalheTempo.textContent = "—";
    }
  } else {
    detalheChegada.textContent = "—";
    detalheTempo.textContent = "—";
    detalheSaida.textContent = "—";
  }

  detalheCard.hidden = false;
}

function selecionarDispositivo(dispId) {
  estado.selecionadoId = dispId;
  renderizarLista();
  atualizarMarcadores();
  renderizarDetalhe();

  const marcador = estado.marcadores.get(dispId);
  if (marcador) {
    mapa.panTo(marcador.getLatLng(), { animate: true });
  }
}

function enquadrarTodos() {
  const pontos = [];
  for (const disp of estado.dispositivos) {
    if (disp.latitude !== null && disp.longitude !== null) {
      pontos.push([disp.latitude, disp.longitude]);
    }
  }
  if (pontos.length === 0) return;
  if (pontos.length === 1) {
    mapa.setView(pontos[0], 15);
  } else {
    mapa.fitBounds(pontos, { padding: [60, 60], maxZoom: 16 });
  }
}

function definirPainelRecolhido(recolher) {
  estado.painelRecolhido = recolher;
  painelMotoristas.classList.toggle("recolhido", recolher);
  palcoMapa.classList.toggle("painel-recolhido", recolher);
  btnExpandirPainel.hidden = !recolher;
  btnRecolherPainel.setAttribute("aria-expanded", String(!recolher));
  btnExpandirPainel.setAttribute("aria-expanded", String(!recolher));
}

function renderizarAlertas() {
  const naoLidos = estado.alertas.filter((a) => !a.lido).length;
  badgeAlertas.textContent = String(naoLidos);
  badgeAlertas.hidden = naoLidos === 0;

  if (estado.alertas.length === 0) {
    listaAlertas.innerHTML =
      '<div class="estado-vazio-box">Nenhum alerta recente.</div>';
    return;
  }

  listaAlertas.innerHTML = estado.alertas
    .map((a) => {
      const classe = a.lido ? "item-alerta" : "item-alerta nao-lido";
      const horario = escaparHtml(formatarHorario(a.ocorrido_em, estado.timezone));
      const tipo = escaparHtml(a.tipo.replace("_", " "));
      return `
        <div class="${classe}" data-alerta-id="${a.id}" data-lido="${a.lido}">
          <div class="item-alerta-msg">${escaparHtml(a.mensagem)}</div>
          <div class="item-alerta-meta">
            <span>${tipo}</span>
            <span>${horario}</span>
          </div>
        </div>
      `;
    })
    .join("");

  for (const item of listaAlertas.querySelectorAll(".item-alerta")) {
    item.addEventListener("click", async () => {
      if (item.dataset.lido === "true") return;
      try {
        await chamarApi(`/alertas/${item.dataset.alertaId}`, {
          method: "PATCH",
          body: JSON.stringify({ lido: true }),
        });
        await carregarAlertas();
      } catch {
        // ignora erro transitório
      }
    });
  }
}

function atualizarCercasClientes() {
  // Exibe no mapa apenas cercas de clientes com entrega ativa hoje (pendente ou no_local)
  const clientesComViagemAtiva = new Set(
    estado.entregasHoje
      .filter((e) => e.status === "pendente" || e.status === "no_local")
      .map((e) => e.cliente_id)
  );

  const idsAtuais = new Set();

  for (const cli of estado.clientes) {
    if (!clientesComViagemAtiva.has(cli.id)) continue;

    idsAtuais.add(cli.id);
    const centro = [cli.latitude, cli.longitude];
    const rotulo = `${escaparHtml(cli.nome)} (${cli.raio_m} m)`;
    const existente = estado.circulosClientes.get(cli.id);

    if (existente) {
      existente.setLatLng(centro);
      existente.setRadius(cli.raio_m);
      existente.setTooltipContent(rotulo);
    } else {
      const circulo = L.circle(centro, {
        radius: cli.raio_m,
        color: "#06B6D4",
        weight: 2,
        dashArray: "6 5",
        fillColor: "#06B6D4",
        fillOpacity: 0.14,
      })
        .addTo(mapa)
        .bindTooltip(rotulo);
      estado.circulosClientes.set(cli.id, circulo);
    }
  }

  for (const [id, circulo] of estado.circulosClientes.entries()) {
    if (!idsAtuais.has(id)) {
      mapa.removeLayer(circulo);
      estado.circulosClientes.delete(id);
    }
  }
}

function atualizarRotasNoMapa() {
  const entregasAtivas = estado.entregasHoje.filter(
    (e) =>
      (e.status === "pendente" || e.status === "no_local") &&
      Array.isArray(e.rota_coordenadas) &&
      e.rota_coordenadas.length >= 2
  );

  const idsAtuais = new Set();

  entregasAtivas.forEach((e, idx) => {
    idsAtuais.add(e.id);
    const corBase =
      e.cor_rota || CORES_ROTAS_FALLBACK[idx % CORES_ROTAS_FALLBACK.length];
    const emDesvio = Boolean(e.em_desvio_rota);
    const corLinha = emDesvio ? "#DC2626" : corBase;
    const kmTexto =
      e.rota_distancia_m != null
        ? ` · ${(Number(e.rota_distancia_m) / 1000).toFixed(1).replace(".", ",")} km`
        : "";
    const avisoDesvio = emDesvio ? " · FORA DA ROTA" : "";
    const tooltip = `${escaparHtml(e.motorista_nome)} → ${escaparHtml(e.cliente_nome)}${kmTexto}${avisoDesvio}`;

    const estilo = {
      color: corLinha,
      weight: emDesvio ? 6 : 5,
      opacity: 0.85,
      dashArray: emDesvio ? "10 6" : null,
    };

    const existente = estado.rotasEntregas.get(e.id);
    if (existente) {
      existente.setLatLngs(e.rota_coordenadas);
      existente.setStyle(estilo);
      existente.setTooltipContent(tooltip);
    } else {
      const linha = L.polyline(e.rota_coordenadas, estilo)
        .addTo(mapa)
        .bindTooltip(tooltip, { sticky: true });
      estado.rotasEntregas.set(e.id, linha);
    }
  });

  for (const [id, linha] of estado.rotasEntregas.entries()) {
    if (!idsAtuais.has(id)) {
      mapa.removeLayer(linha);
      estado.rotasEntregas.delete(id);
    }
  }
}

async function carregarBaseEmpresa() {
  try {
    const dados = await chamarApi("/empresa");
    const emp = dados.empresa;
    estado.empresa = emp || null;
    if (!emp) return;

    const coords = [emp.latitude, emp.longitude];
    const rotulo = `Base: ${escaparHtml(emp.nome)}`;
    if (estado.marcadorEmpresa) {
      estado.marcadorEmpresa.setLatLng(coords);
      estado.marcadorEmpresa.setTooltipContent(rotulo);
    } else {
      estado.marcadorEmpresa = L.circleMarker(coords, {
        radius: 8,
        color: "#0B1220",
        fillColor: "#FFFFFF",
        fillOpacity: 1,
        weight: 3,
      })
        .addTo(mapa)
        .bindTooltip(rotulo);
    }
  } catch {
    // Base da empresa opcional
  }
}

async function carregarClientesNoMapa() {
  try {
    const dados = await chamarApi("/clientes?apenas_ativos=true");
    estado.clientes = dados.clientes || [];
    atualizarCercasClientes();
  } catch {
    // Falha ao carregar cercas não impede o mapa de veículos
  }
}

async function carregarAlertas() {
  try {
    const dados = await chamarApi("/alertas?limite=30");
    const lista = dados.alertas || [];
    const primeiroNaoLido = lista.find((a) => !a.lido);

    if (
      estado.ultimoAlertaId !== null &&
      primeiroNaoLido &&
      primeiroNaoLido.id > estado.ultimoAlertaId
    ) {
      tocarBipeAlerta();
    }
    if (lista.length > 0) {
      estado.ultimoAlertaId = Math.max(estado.ultimoAlertaId || 0, lista[0].id);
    } else if (estado.ultimoAlertaId === null) {
      estado.ultimoAlertaId = 0;
    }

    estado.alertas = lista;
    renderizarAlertas();
  } catch {
    // Falha em alertas não interrompe o mapa
  }
}

async function carregarMapa() {
  try {
    const [dadosMapa, dadosVisitas, dadosEntregas] = await Promise.all([
      chamarApi("/mapa/atual"),
      chamarApi("/visitas?limite=100").catch(() => ({ visitas: [] })),
      chamarApi("/entregas").catch(() => ({ entregas: [] })),
    ]);

    estado.timezone = dadosMapa.timezone || "America/Fortaleza";
    estado.dispositivos = dadosMapa.dispositivos || [];
    estado.visitas = dadosVisitas.visitas || [];
    estado.entregasHoje = dadosEntregas.entregas || [];
    estado.carregouUmaVez = true;

    bannerErro.hidden = true;
    const hora = formatarHoraCurta(dadosMapa.atualizado_em, estado.timezone);
    elAtualizacao.textContent = `Atualizado às ${hora} · a cada 15 s`;

    renderizarResumo();
    renderizarLista();
    atualizarMarcadores();
    atualizarCercasClientes();
    atualizarRotasNoMapa();
    renderizarDetalhe();

    if (!estado.jaEnquadrou && estado.marcadores.size > 0) {
      enquadrarTodos();
      estado.jaEnquadrou = true;
    }
  } catch (erro) {
    textoErro.textContent = `Não foi possível atualizar: ${erro.message}`;
    bannerErro.hidden = false;
    if (!estado.carregouUmaVez) {
      elLista.innerHTML =
        '<div class="estado-vazio-box"><p>Sem conexão com a API.</p></div>';
    }
  }
}

// Eventos de UI
elBusca.addEventListener("input", (e) => {
  estado.busca = e.target.value;
  renderizarLista();
});

for (const pill of document.querySelectorAll(".filtro-pill")) {
  pill.addEventListener("click", () => {
    estado.filtroStatus = pill.dataset.filtro;
    for (const outra of document.querySelectorAll(".filtro-pill")) {
      const ativa = outra === pill;
      outra.classList.toggle("ativo", ativa);
      outra.setAttribute("aria-selected", String(ativa));
    }
    renderizarLista();
  });
}

btnRecolherPainel.addEventListener("click", () => {
  definirPainelRecolhido(!estado.painelRecolhido);
});

btnExpandirPainel.addEventListener("click", () => {
  definirPainelRecolhido(false);
});

btnAtualizar.addEventListener("click", () => {
  carregarMapa();
  carregarClientesNoMapa();
  carregarAlertas();
});

btnTentarNovamente.addEventListener("click", () => {
  carregarMapa();
});

btnEnquadrar.addEventListener("click", () => {
  enquadrarTodos();
});

btnAlertas.addEventListener("click", () => {
  const abrir = gavetaAlertas.hidden;
  gavetaAlertas.hidden = !abrir;
  btnAlertas.setAttribute("aria-expanded", String(abrir));
});

btnFecharAlertas.addEventListener("click", () => {
  gavetaAlertas.hidden = true;
  btnAlertas.setAttribute("aria-expanded", "false");
});

btnMarcarLidos.addEventListener("click", async () => {
  try {
    await chamarApi("/alertas/marcar-todos-lidos", { method: "POST" });
    await carregarAlertas();
  } catch {
    // ignora erro transitório
  }
});

btnFecharDetalhe.addEventListener("click", () => {
  estado.selecionadoId = null;
  renderizarLista();
  atualizarMarcadores();
  renderizarDetalhe();
});

carregarMapa();
carregarClientesNoMapa();
carregarBaseEmpresa();
carregarAlertas();
setInterval(() => {
  carregarMapa();
  carregarAlertas();
}, INTERVALO_ATUALIZACAO_MS);
