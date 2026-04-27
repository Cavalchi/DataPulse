# 📊 DataPulse — Pipeline Intelligence Platform

> **Plataforma SaaS de observabilidade e monitoramento em tempo real para pipelines de dados com arquitetura Medallion (Bronze → Silver → Gold).**

---

## 🎯 Problema

Empresas que operam pipelines de dados (ETL/ELT) sofrem com:

1. **Falta de visibilidade** — Ninguém sabe se os dados estão frescos, corretos ou se um job falhou silenciosamente
2. **Debugging reativo** — Só descobrem que a `gold_revenue` está errada quando o CEO reclama do dashboard
3. **Sem padrão de qualidade** — Dados duplicados, nulls, schema drift passam despercebidos por semanas
4. **Custo oculto** — Pipelines ineficientes rodam queries caras sem ninguém monitorar

**Ferramentas existentes (Monte Carlo, Atlan, Great Expectations) são enterprise demais** — caras, pesadas, e com setup de semanas. Falta uma solução **indie, visual, e acessível** para times de 1-20 data engineers.

---

## 💡 Solução: DataPulse

Uma plataforma web **dark-themed e premium** (inspirada em dashboards quantitativos de trading) que monitora **todo o ciclo de vida dos dados** através das camadas Medallion:

```
  ┌──────────┐      ┌──────────┐      ┌──────────┐
  │  BRONZE  │ ───▶ │  SILVER  │ ───▶ │   GOLD   │
  │ Raw Data │      │ Cleaned  │      │ Business │
  │ Ingestion│      │ Enriched │      │ Analytics│
  └──────────┘      └──────────┘      └──────────┘
       ▲                 ▲                  ▲
       └─────────── DataPulse Monitoring ───┘
```

---

## 🏗️ Funcionalidades Core (MVP)

### 1. Pipeline Health Dashboard
- **Success rate** em tempo real de todos os jobs
- **Latência média** de processamento por camada
- **Contagem de runs** diários com trend
- **Alertas ativos** com severidade (info/warning/error)

### 2. Medallion Architecture Flow
- Visualização animada do fluxo **Bronze → Silver → Gold**
- Row counts por camada atualizando em tempo real
- Status indicators (🟢 healthy / 🟡 warning / 🔴 error)
- Partículas animadas representando o fluxo de dados

### 3. Throughput Over Time
- Gráfico de séries temporais (24h) mostrando **rows processadas/hora**
- Linhas separadas por camada com preenchimento
- Padrão realista: baixo à noite, pico durante horário comercial

### 4. Data Quality Scoring
- **Score geral de 0-100** para o pipeline inteiro
- **Radar chart** com 5 dimensões:
  - Completeness (% de campos não-null)
  - Accuracy (% de registros válidos)
  - Consistency (% de dados consistentes entre tabelas)
  - Freshness (quão recentes são os dados)
  - Uniqueness (% sem duplicatas)

### 5. Volume Breakdown
- **Doughnut chart** mostrando distribuição de dados por camada
- Visualiza desbalanceamento (ex: Bronze 60%, Silver 30%, Gold 10%)

### 6. Pipeline Run History
- Tabela com as **últimas 12 execuções**
- Colunas: Pipeline, Horário, Duração, Rows, Status
- Color-coded por status (success/warning/failed)

### 7. Alert Feed
- Feed em tempo real de alertas
- Categorias: schema drift, freshness violations, latency spikes, failures
- Severidade visual (borda colorida por nível)

---

## 🎨 Design & Estética

### Princípios Visuais
O DataPulse segue a estética de **dashboards quantitativos de trading** — denso em informação, escuro, profissional, e vivo:

| Elemento | Especificação |
|---|---|
| **Background** | Navy ultra-escuro (`#060a13`) |
| **Cards** | Dark card (`#0d1117`) com borda sutil |
| **Accent primário** | Cyan/Teal (`#00e5c8`) |
| **Tipografia dados** | JetBrains Mono (monospace) |
| **Tipografia UI** | Inter (sans-serif) |
| **Animações** | Partículas de fluxo, pulse glow, value flash |
| **Layout** | CSS Grid 3 colunas (260px / 1fr / 280px) |

---

## 🔧 Stack Técnica

### MVP (Atual)
| Camada | Tecnologia |
|---|---|
| **Backend** | Python + Flask |
| **Frontend** | HTML5 + CSS3 + JavaScript vanilla |
| **Charts** | Chart.js 4.x |
| **Tipografia** | Google Fonts (JetBrains Mono, Inter) |
| **Dados** | Mock data com jitter realístico |
| **Porta** | `localhost:5000` |

### Evolução (v2 — SaaS)
| Camada | Tecnologia |
|---|---|
| **Backend** | FastAPI + Celery (workers assíncronos) |
| **Database** | PostgreSQL + TimescaleDB (séries temporais) |
| **Cache** | Redis (métricas real-time) |
| **Frontend** | Next.js + D3.js (visualizações avançadas) |
| **Auth** | Clerk / Auth0 |
| **Infra** | Docker + Railway / Fly.io |
| **Integrações** | Airflow API, dbt Cloud API, Spark REST, Snowflake API |

### Evolução (v3 — Enterprise)
| Camada | Tecnologia |
|---|---|
| **Real-time** | WebSockets + Server-Sent Events |
| **ML** | Anomaly detection (Isolation Forest) nos dados |
| **3D** | Three.js para visualizações 3D (regime trajectory, signal surfaces) |
| **Multi-tenant** | Row-level security no PostgreSQL |
| **Billing** | Stripe |

---

## 📅 Roadmap

### Fase 1: MVP Demo (Semana 1-2) ← ESTAMOS AQUI
- [x] Backend Flask com mock data endpoints
- [x] Dashboard completo com 3 colunas
- [x] Gráficos: Throughput (line), Quality (radar), Volume (doughnut)
- [x] Medallion Flow animado com partículas
- [x] Auto-refresh a cada 5 segundos
- [x] Tabela de runs recentes
- [x] Feed de alertas
- [ ] Polimento visual e testes no browser

### Fase 2: Dados Reais (Semana 3-4)
- [ ] Conectar a um pipeline real (ex: Airflow local)
- [ ] Persistência com SQLite/PostgreSQL
- [ ] Histórico de métricas (não só snapshot)
- [ ] Dashboard de detalhamento por tabela (drill-down)
- [ ] Configuração de thresholds de alerta

### Fase 3: SaaS (Mês 2-3)
- [ ] Migrar frontend para Next.js
- [ ] Sistema de autenticação
- [ ] Multi-tenant (cada cliente vê seus pipelines)
- [ ] Integrações: Airflow, dbt, Spark, Snowflake, BigQuery
- [ ] Onboarding wizard
- [ ] Landing page

### Fase 4: Monetização (Mês 4+)
- [ ] Plano Free (1 pipeline, 7 dias de histórico)
- [ ] Plano Pro ($29/mês — 10 pipelines, 90 dias, alertas Slack/email)
- [ ] Plano Team ($79/mês — ilimitado, SSO, audit log)
- [ ] Anomaly detection com ML (feature premium)

---

## 💰 Modelo de Negócio

### Pricing Proposto

| Plano | Preço | Pipelines | Histórico | Alertas | Extras |
|---|---|---|---|---|---|
| **Free** | $0 | 1 | 7 dias | Dashboard | — |
| **Pro** | $29/mês | 10 | 90 dias | Slack, Email | Quality Score |
| **Team** | $79/mês | Ilimitado | 1 ano | Todos | SSO, Audit, API |
| **Enterprise** | Custom | Custom | Custom | Custom | On-prem, SLA |

### Mercado Alvo
- **Startups** com 1-5 data engineers que usam Airflow/dbt
- **Scale-ups** que precisam de observabilidade mas Monte Carlo é caro demais
- **Freelancers** e consultores de dados que querem impressionar clientes

---

## 🏆 Diferenciais Competitivos

| DataPulse | Monte Carlo | Great Expectations | Atlan |
|---|---|---|---|
| 🟢 Setup em 5 min | 🔴 Semanas | 🟡 Horas | 🔴 Semanas |
| 🟢 $29/mês | 🔴 Enterprise $$$ | 🟢 Open source | 🔴 $$$ |
| 🟢 UI premium | 🟡 Funcional | 🔴 Sem UI nativa | 🟡 OK |
| 🟢 Medallion-first | 🟡 Genérico | 🟡 Só quality | 🟡 Catálogo |
| 🟢 Self-hosted option | 🔴 Cloud only | 🟢 Self-hosted | 🔴 Cloud |

---

## 📁 Estrutura do Projeto

```
DataPulse/
├── app.py                          # Flask backend + API endpoints
├── requirements.txt                # Python dependencies
├── PROPOSTA_DATAPULSE.md           # Este documento
├── templates/
│   └── index.html                  # Dashboard principal
├── static/
│   ├── css/
│   │   └── style.css               # Dark premium theme
│   └── js/
│       └── dashboard.js            # Charts + auto-refresh logic
└── 1776708663122.jpg               # Referência visual (dashboard BTC)
```

---

## 🚀 Como Rodar

```bash
# 1. Instalar dependências
pip install -r requirements.txt

# 2. Iniciar o servidor
python app.py

# 3. Abrir no browser
# http://localhost:5000
```

---

> **DataPulse** — *See your data breathe.* 🫁📊
