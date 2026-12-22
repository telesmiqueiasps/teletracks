# TeleTracks: nova tela de login

> Instruções para a IA na IDE. Substitua o visual de `frontend/index.html` pelo da pasta `login/` (`index.html`, `assets/css/login.css`, `assets/img/hero-tracking.svg`, fontes). **Não altere a lógica de autenticação.** Referência visual: `login-exemplo.png`.

## Como integrar
1. Copie `login.css`, `hero-tracking.svg` e a pasta `assets/fonts/` (Plus Jakarta Sans, hospedada localmente) para `frontend/assets/`.
2. Use a estrutura HTML do `index.html` de exemplo no lugar do login atual.
3. **Reaproveite o JavaScript de login que já existe.** Se os ids forem outros, mantenha o JS e ajuste os ids no HTML. Os do exemplo são: formulário `#form-login`, campos `#email` e `#senha`, mensagem de erro `#erro`.
4. A logo deve vir de `assets/img/logo.svg` (a oficial do projeto).
5. Adicionar apenas este comportamento novo:
   - botão do olho (`.eye`) alterna `type="password"`/`"text"`, atualiza `aria-pressed` e `aria-label` ("Mostrar senha" / "Ocultar senha");
   - ao enviar: desabilitar `.submit`, trocar o ícone por um spinner (CSS já pronto) e reabilitar se falhar;
   - erro: preencher `#erro`, remover `hidden` e levar o foco ao primeiro campo inválido. Mensagem sem revelar se o e-mail existe, ex.: "E-mail ou senha incorretos.";
   - Enter envia o formulário.

## Layout
| Área | Regra |
|---|---|
| Página | duas colunas, `1.2fr` (marca) e `.8fr` (formulário), altura mínima 100vh |
| Lado da marca | fundo `--nav` com brilhos azul e ciano, grade sutil mascarada, ilustração, cartões de vidro, título e 3 itens |
| Lado do formulário | fundo branco, coluna centralizada de 380px, só a **logo** no topo (sem ícone extra), título, 2 campos, 1 botão, aviso de acesso restrito |
| Abaixo de 960px | esconde o lado da marca; só o formulário, centralizado |

## Elementos
- **Ilustração** (`hero-tracking.svg`): caminhão com antena de rastreio, feixe de sinal até o pino, zona de entrega tracejada pulsando. Animações em SMIL; respeitar `prefers-reduced-motion`.
- **Cartões de vidro**: "Chegada confirmada · Mercado Central · 14:12" e "Tempo no local · 35 min". São **texto de exemplo fixo**, sem dados reais.
- **Título do lado da marca**: "Cada entrega, do galpão ao cliente."
- **Campos**: 48px, raio 12, ícone à esquerda, foco com borda `--primary` e anel de 4px.
- **Botão**: 50px, `--primary`, sombra azul, ícone de seta.

## Tokens (iguais ao design.md)
`--primary #2563EB`, `--primary-hover #1D4ED8`, `--accent #06B6D4`, `--nav #0B1220`, `--text #0F172A`, `--muted #64748B`, `--border #E2E8F0`, `--field #F8FAFC`, `--danger #DC2626`.

## Acessibilidade
Rótulos ligados aos campos, `autocomplete` correto (`username`, `current-password`), foco visível, contraste AA, erro com `role="alert"`, ícones decorativos com `aria-hidden`.

## Pedido para a IA
> Leia login-design.md e veja login-exemplo.png. Aplique o novo visual em frontend/index.html mantendo o JavaScript de autenticação atual. Depois mostre como testar os estados normal, erro e carregando.
