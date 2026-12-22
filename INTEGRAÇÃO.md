# Integração FullTrack2 (`ws.fulltrack2.com`) — Especificação Técnica

> Documento de referência para conectar o **TeleTracks** à API RESTrack da FullTrack2, substituindo ou complementando o envio via Traccar Client (celular) pelos rastreadores já instalados nos caminhões da empresa.

---

## 1. Visão geral e arquitetura híbrida

O backend atual já separa a **origem dos dados** do restante do sistema:

```text
Fonte 1 (principal): Coletor FullTrack2 (GET /events/all + /events/interval)
                                                                              \
                                                                               --> gravar_posicoes() --> Supabase + Geofence + Alertas + Painel TeleTracks
                                                                              /
Fonte 2 (opcional):  Traccar Client (POST/GET /ingest/{INGEST_TOKEN})
```

- **O que não muda:** schema do banco (Supabase + PostGIS), `geofence.py`, `deteccao.py`, `verificador.py`, `notificacoes.py` (Telegram) e todas as telas do painel **TeleTracks**.
- **Vantagem híbrida:** caminhões próprios usam o rastreador da FullTrack2 automaticamente; veículos agregados ou reserva continuam podendo usar o Traccar Client em `/ingest` sem conflito.

---

## 2. Autenticação e pré-requisitos (confirmado em teste real)

Um teste real contra `https://ws.fulltrack2.com/authorize/client` e `https://ws.fulltrack2.com/events/all` sem chaves retornou:

```json
HTTP 403 {"status": false, "message": "Invalid API Key."}
```

Portanto, **antes de implementar o conector**, é necessário solicitar à central/suporte da empresa de rastreamento:

1. **`apiKey`** e **`secretKey`** da API RESTrack (`https://ws.fulltrack2.com`).
2. Confirmação de **como as chaves são enviadas** na conta (cabeçalhos HTTP ou parâmetros na query string).
3. **Rate limit** (limite de requisições por minuto) e se existe **restrição de IP** (importante se a API rodar no Render).

### Variáveis de ambiente previstas (`backend/.env`)

> Nunca gravar chaves, logins ou senhas reais no repositório Git.

```env
FULLTRACK_ENABLED=false
FULLTRACK_BASE_URL=https://ws.fulltrack2.com
FULLTRACK_API_KEY=
FULLTRACK_SECRET_KEY=
FULLTRACK_CLIENT_ID=
FULLTRACK_POLL_SEG=60
FULLTRACK_TIMEZONE=America/Sao_Paulo
```

---

## 3. Rotas da API FullTrack2 (`https://ws.fulltrack2.com/apidoc/`)

### 3.1. `Authorize | Client`
Valida usuário e senha de cliente na plataforma FullTrack.

- **Endpoint:** `POST https://ws.fulltrack2.com/authorize/client`
- **Parâmetros:**
  - `ras_usu_login` (`String`): nome de usuário.
  - `ras_usu_senha` (`String`): senha do usuário.
- **Sucesso (`200 OK`):**
  ```json
  {
    "status": true,
    "message": "Successful!",
    "data": [{ "loginOK": true }]
  }
  ```
- **Erro (`404 Not Found`):**
  ```json
  {
    "status": true,
    "message": "Successful!",
    "data": [{ "loginOK": false, "detail": "invalid username" }]
  }
  ```

---

### 3.2. `Drivers | Client`
Busca a lista de motoristas de um cliente.

- **Endpoint:** `GET https://ws.fulltrack2.com/drivers?client={id}`
- **Parâmetro:** `client` (`Number`) — ID do cliente na FullTrack.
- **Sucesso (`200 OK`):**
  ```json
  {
    "status": true,
    "message": "Successful!",
    "data": [
      {
        "ras_mot_id": "1234567",
        "ras_mot_nome": "Motorista X",
        "ras_mot_cpf": "450450455054",
        "ras_mot_cnh": "123456123456"
      }
    ]
  }
  ```
- **Erro (`404 Not Found`):** `{"status": false, "message": "No data were found!"}`

---

### 3.3. `Vehicles | All` e `Vehicles | Client`
Busca a lista de veículos da conta ou de um cliente específico.

- **Endpoints:**
  - `GET https://ws.fulltrack2.com/vehicles/all`
  - `GET https://ws.fulltrack2.com/vehicles/client/id/{id}`
- **Sucesso (`200 OK`):**
  ```json
  {
    "status": true,
    "message": "Successful!",
    "data": [
      {
        "ras_vei_id": "145474",
        "ras_vei_id_cli": "15931",
        "ras_vei_placa": "TST-6633",
        "ras_vei_veiculo": "Ninja 300 Huss",
        "ras_vei_chassi": "x",
        "ras_vei_ano": "",
        "ras_vei_cor": "",
        "ras_vei_tipo": "10",
        "ras_vei_fabricante": "166",
        "ras_vei_modelo": "",
        "ras_vei_combustivel": "1",
        "ras_vei_consumo": "",
        "ras_vei_velocidade_limite": "0",
        "ras_vei_odometro": "0",
        "ras_vei_data_cadastro": "2017-09-01",
        "ras_vei_data_ult_alt": "2017-10-27 11:14:44",
        "ras_vei_equipamento": "151970",
        "ras_vei_vin": ""
      }
    ]
  }
  ```
- **Erro (`404 Not Found`):** `{"status": false, "message": "No data were found!"}`

---

### 3.4. `Events | All` (tempo real em lote)
Busca a **última posição de todos os veículos** em uma única requisição.

- **Endpoint:** `GET https://ws.fulltrack2.com/events/all`
- **Sucesso (`200 OK`):**
  ```json
  {
    "status": true,
    "message": "Successful!",
    "data": [
      {
        "ras_vei_placa": "ST940",
        "ras_vei_tipo": 7,
        "ras_mot_nome": "PADRAO",
        "ras_prd_id": 7,
        "ras_ras_id_aparelho": "171672",
        "ras_cli_desc": "Dauto Maciel",
        "ras_ras_id": 70113,
        "ras_ras_data_ult_comunicacao": null,
        "ras_cli_id": 4454,
        "ras_vei_veiculo": "ST940",
        "ras_vei_id": 60075,
        "ras_vei_tag_identificacao": "ST940",
        "ras_eve_latitude": "2799007260",
        "ras_eve_longitude": "-22.215966",
        "ras_eve_voltagem_backup": null,
        "ras_eve_porc_bat_backup": 100,
        "ras_eve_data_gps": "20/11/2015 17:50:33",
        "ras_eve_data_enviado": "20/11/2015 17:50:59",
        "ras_ras_sinal_gps": 0,
        "ras_eve_ignicao": 0,
        "ras_eve_gps_status": 0,
        "ras_eve_voltagem": 0,
        "ras_eve_satelites": 0,
        "ras_eve_velocidade": -49,
        "sensor_temperatura": {
          "digital_1": 35,
          "analog_1": 40,
          "analog_2": 39
        }
      }
    ]
  }
  ```

---

### 3.5. `Events | Interval` (histórico / recuperação após área sem sinal)
Busca um intervalo de posições de um veículo específico.

- **Endpoint:** `GET https://ws.fulltrack2.com/events/interval/id/{id}/begin/{timestamp}/end/{timestamp}`
- **Parâmetros:**
  - `id`: `ras_vei_id` do veículo.
  - `begin` / `end`: timestamp do início e fim do intervalo (confirmar no retorno real se é Unix em segundos).
- **Retorno:** mesmo formato de objetos do `Events | All` em `data`.

---

## 4. Mapeamento FullTrack2 → TeleTracks (`PosicaoRecebida`)

| Campo FullTrack2 | Campo TeleTracks | Regra de conversão / validação |
|---|---|---|
| `ras_vei_id` (ou `ras_vei_placa`) | `dispositivos.identificador` | Preferir `ft:{ras_vei_id}` ou `str(ras_vei_id)` (único e imutável). |
| `ras_eve_latitude` | `latitude` | Converter para `float`; descartar registro se fora de `[-90, 90]` (ex.: lixo `"2799007260"`). |
| `ras_eve_longitude` | `longitude` | Converter para `float`; descartar registro se fora de `[-180, 180]`. |
| `ras_eve_data_gps` | `fix_time` (`timestamptz`) | Formato `"DD/MM/YYYY HH:MM:SS"` convertido de `FULLTRACK_TIMEZONE` para UTC. |
| `ras_eve_velocidade` | `velocidade_kmh` | Se `< 0` (ex.: `-49`), gravar como `None`. |
| `ras_eve_porc_bat_backup` | `bateria` | Inteiro `0..100`; se ausente ou `< 0`, `None`. |
| `ras_eve_gps_status` / `ras_eve_satelites` | `precisao_m` (opcional) | Conferir no payload real se existe campo de precisão ou se `ras_eve_gps_status == 0` indica fix inválido. |
| `ras_eve_ignicao` (`0`/`1`) | *(bônus futuro)* | Pode enriquecer o status no mapa (ignição ligada/desligada) via nova migration, se desejado. |

### Checklist obrigatório ao receber as chaves (antes de ativar em produção)
1. Fazer 1 chamada real em `GET /events/all` com `DEBUG=true` e inspecionar o JSON real dos seus caminhões.
2. Confirmar o fuso horário real de `ras_eve_data_gps` (`America/Sao_Paulo` vs UTC).
3. Confirmar se `ras_eve_velocidade` já vem em `km/h`.
4. Confirmar se `begin`/`end` em `GET /events/interval/...` aceita Unix em segundos.

---

## 5. Plano de implementação futura no backend

Quando `FULLTRACK_API_KEY` e `FULLTRACK_SECRET_KEY` estiverem disponíveis:

1. **`backend/app/services/fulltrack_parser.py` (função pura):**
   - Converte cada item de `data` em `PosicaoRecebida`, validando coordenadas, timestamp e velocidade.
2. **`backend/app/services/fulltrack_client.py`:**
   - Cliente `httpx.AsyncClient` com timeout curto, headers/params de autenticação, tratamento de `404` (sem dados) e `429` (rate limit com backoff).
   - Métodos: `buscar_eventos_atuais()`, `buscar_eventos_intervalo(vei_id, inicio_ts, fim_ts)`, `listar_veiculos()`, `listar_motoristas(client_id)`.
3. **Coletor periódico em `backend/app/services/verificador.py`:**
   - Se `FULLTRACK_ENABLED=true`, consulta `GET /events/all` a cada `FULLTRACK_POLL_SEG`.
   - Para cada veículo cadastrado em `dispositivos`:
     - Se a diferença entre o novo `fix_time` e `ultimo_fix` salvo for grande (ex.: > 5 min), consulta `GET /events/interval/...` para recuperar os pontos intermediários (evitando perder entregas feitas durante período sem sinal).
     - Envia a lista ordenada para a mesma `gravar_posicoes()` (reaproveitando deduplicação `ON CONFLICT`, `geofence.py`, `entregas`, `alertas` e Telegram).
4. **Sincronização opcional de cadastros:**
   - Rota administrativa `POST /integracoes/fulltrack/sincronizar` (e botão na tela `Motoristas`) para importar veículos (`Vehicles | All`) e motoristas (`Drivers | Client`) sem digitação manual.
5. **Testes obrigatórios:**
   - Parser com payload real anonimizado, coordenadas inválidas (`"2799007260"`), velocidade negativa (`-49`), conversão de fuso e recuperação via `/events/interval`.
