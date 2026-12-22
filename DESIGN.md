# TeleTracks: especificação de design

> Instruções para a IA na IDE. Aplique este design ao painel existente, começando por `mapa.html`, **sem alterar API, banco ou regras de negócio**. Referência visual: `teletracks-exemplo.png` (nomes e números ali são fictícios).

## 1. Identidade
- Nome: **TeleTracks** ("Tele" em `--text`, "Tracks" em `--primary`). Usar no `<title>`, login, cabeçalho e favicon.
- Estilo: mapa em tela cheia, painéis claros flutuantes, barra de navegação escura, cantos arredondados, muito respiro.

## 2. Logo
- Arquivo: `frontend/assets/img/logo.svg` (se for PNG, `logo.png` com fundo transparente, mínimo 512x512).
- Onde: topo da barra lateral (48x48), login (96px de altura) e favicon.
- Usar `object-fit: contain`, sem distorcer nem recolorir. `alt="TeleTracks"`.
- Se o arquivo não existir, mostrar o ícone `navigation` num quadrado com o gradiente da marca.
- Se a logo tiver o nome escrito, usá-la inteira só no login.

## 3. Tokens (`assets/css/tokens.css`)
```css
:root{
  --primary:#2563EB; --primary-hover:#1D4ED8; --primary-soft:#EFF6FF;
  --accent:#06B6D4; --gradient:linear-gradient(135deg,#2563EB,#06B6D4);
  --nav:#0B1220; --nav-active:#1E293B; --nav-text:#94A3B8;
  --text:#0F172A; --muted:#64748B; --border:#E2E8F0;
  --surface:#FFFFFF; --surface-2:#F8FAFC; --field:#F1F5F9;
  --success:#16A34A; --success-bg:#DCFCE7; --success-text:#15803D;
  --warning-bg:#FEF3C7; --warning-text:#B45309;
  --danger:#DC2626; --offline:#94A3B8;
  --radius-sm:12px; --radius-md:16px; --radius-lg:20px;
  --shadow:0 12px 32px rgba(15,23,42,.12);
  --space-1:4px; --space-2:8px; --space-3:12px; --space-4:16px; --space-5:20px; --space-6:24px;
}
```

## 4. Tipografia
Fonte **Plus Jakarta Sans** (Google Fonts, pesos 400 a 800), com `system-ui, sans-serif` de reserva.

| Uso | Tamanho / peso |
|---|---|
| Título do painel | 22px / 800 |
| Número de indicador | 22px / 800 |
| Nome do motorista | 14px / 700 |
| Texto | 13px / 500 |
| Rótulos | 11 a 12px / 500 |

## 5. Ícones
SVG do [Lucide](https://lucide.dev) (licença ISC), em um sprite `assets/img/icons.svg`, usados com `<svg><use href="assets/img/icons.svg#truck"/></svg>`. Traço 2, `currentColor`, 14 a 24px. Não usar emoji nem fonte de ícones.

`navigation, map, package, building-2, users, chart-column, truck, wifi, wifi-off, search, refresh-cw, maximize, bell, plus, minus, gauge, battery-medium, clock, map-pin, log-in, log-out, timer`

## 6. Layout (desktop)
| Área | Medidas |
|---|---|
| Barra lateral | 88px, `--nav`, altura total; ícone com rótulo; item ativo com faixa `--accent` |
| Mapa | ocupa todo o restante |
| Painel de motoristas | 368px, flutuante a 20px das bordas, rolagem só na lista |
| Ações | canto superior direito: Atualizar, Enquadrar todos, Alertas |
| Zoom | canto inferior direito, acima da atribuição |
| Detalhe do motorista | cartão de 640px na parte inferior, só com motorista selecionado, com botão de fechar |

## 7. Componentes
- **Indicadores:** Total, Online, Sem sinal.
- **Busca e filtros:** Todos, Em rota, No cliente, Sem sinal.
- **Cartão do motorista:** avatar com iniciais, nome, status, destino ou local, velocidade, bateria e idade da posição. Selecionado: borda 2px `--primary` e fundo `--primary-soft`.
- **Marcador:** círculo de 46px com `truck`, borda branca e halo; etiqueta escura com nome e velocidade no selecionado.
- **Cerca:** borda tracejada `--accent`, preenchimento com 14% de opacidade, usando o `raio_m` real do cliente.
- **Detalhe:** próxima entrega, nota, última chegada, tempo no local e última saída.
- **Alertas:** gaveta lateral direita de 360px; contador oculto quando for zero.

## 8. Status (nunca só pela cor: sempre com texto)
| Status | Condição (nesta ordem) | Cor |
|---|---|---|
| Sem sinal | sem receber há 15 min ou mais | cinza |
| Desatualizado | posição com mais de 5 min | âmbar |
| No cliente | visita confirmada aberta | verde |
| Em rota | demais casos | azul |

Em "Desatualizado" e "Sem sinal", não mostrar a velocidade antiga (usar "—"). "Online" no indicador inclui todos os que não estão sem sinal. Um aparelho parado envia menos: ajustar o heartbeat para menos de 5 min ou aumentar esse limite.

## 9. Mapa
Leaflet + OpenStreetMap, com `filter: saturate(.55) brightness(1.03)` apenas nas camadas de tiles. Manter a atribuição visível. Reposicionar o zoom (`position: 'bottomright'`).

## 10. Estados e movimento
- Carregando: blocos esqueleto. Vazio: ícone, frase e botão de cadastro. Erro: aviso com "Tentar de novo", mantendo os últimos dados.
- Transições de 150 a 200ms; marcador desliza até a nova posição. Respeitar `prefers-reduced-motion`.

## 11. Celular (até 768px)
Barra lateral vira menu inferior; lista vira gaveta inferior recolhível; detalhe ocupa a gaveta; ações viram botões só com ícone e `aria-label`; alvos de toque de 44px.

## 12. Demais telas
Mesma barra lateral e tokens. Entregas, Clientes, Motoristas e Relatórios: fundo `--surface-2`, título com botão principal à direita, tabela em cartão branco, formulários em gaveta lateral. Login: cartão central com logo sobre fundo `--nav`.

## 13. Conferência final
Contraste AA, foco visível pelo teclado, sem rolagem horizontal, textos do banco escapados, sem valores fixos do exemplo no código.

## Como pedir à IA
> Leia design.md e veja teletracks-exemplo.png. Aplique primeiro os tokens, o sprite de ícones e o layout de mapa.html. Pare para eu revisar antes das outras telas.