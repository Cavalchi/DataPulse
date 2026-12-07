<div align="center">

# DataPulse

**Descubra o que há de errado na sua planilha.**

Envie um CSV ou Excel. O DataPulse encontra linhas repetidas, valores suspeitos e campos vazios,
dá uma nota de qualidade e mostra em 3D o caminho de cada linha, sem alterar o arquivo original.

![Python](https://img.shields.io/badge/Python-3.10+-0b5fd9?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3-0b5fd9?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-local-0b5fd9?logo=sqlite&logoColor=white)
![Three.js](https://img.shields.io/badge/Three.js-0.170-0b5fd9?logo=threedotjs&logoColor=white)

<img src="docs/datapulse.gif" alt="Animação 3D: as linhas saem do arquivo, passam pela limpeza, e as repetidas e suspeitas caem em bandejas separadas" width="900">

[Como rodar](#como-rodar) · [Como usar](#como-usar) · [Como funciona](#como-funciona) · [API](#api) · [Testes](#testes)

</div>

---

## Por que existe

Planilhas chegam com linhas duplicadas, preços negativos e datas que não existem. Quase sempre isso só aparece quando o relatório já saiu errado. O DataPulse verifica os dados antes, e explica o resultado de um jeito que qualquer pessoa entende.

## O que ele faz

| | |
|---|---|
| **Lê arquivos do mundo real** | CSV e Excel (`.xlsx`) com várias abas. Detecta codificação, separador, números como `1.234,56` e datas brasileiras. CEP e CPF com zero à esquerda continuam como texto. |
| **Separa sem apagar** | Linhas idênticas saem. Valores suspeitos são marcados e ficam fora dos resultados, mas nunca são alterados. |
| **Dá uma nota de 0 a 100** | Cinco critérios: preenchimento, valores válidos, registros mantidos, repetição e atualidade. |
| **Mostra o caminho em 3D** | Cada cubo representa um grupo de linhas, do arquivo ao resultado. |
| **Avisa quando algo muda** | Alertas de nota baixa, coluna que mudou, volume fora do normal e falha no processamento. |
| **Deixa investigar** | Amostra e perfil de cada coluna, histórico de execuções e consulta SQL somente leitura. |

A interface funciona no computador e no celular, em português, inglês e espanhol.

<table>
  <tr>
    <td width="72%"><img src="docs/visao-geral.png" alt="Visão geral: 99,7% das linhas prontas para uso, nota 84 de 100 e o caminho dos dados em 3D"></td>
    <td width="28%" rowspan="2"><img src="docs/celular.png" alt="A mesma tela no celular, com o caminho na vertical"></td>
  </tr>
  <tr>
    <td><img src="docs/caminho.png" alt="Caminho de cada arquivo, com a quantidade de linhas repetidas e suspeitas"></td>
  </tr>
</table>

## Como rodar

**Você precisa de:** [Python 3.10 ou mais novo](https://www.python.org/downloads/) e [Git](https://git-scm.com/downloads). Não precisa instalar banco de dados nem Node.

### Windows (PowerShell)

```powershell
git clone https://github.com/Cavalchi/DataPulse.git
cd DataPulse
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

### Linux e macOS

```bash
git clone https://github.com/Cavalchi/DataPulse.git
cd DataPulse
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Abra **http://localhost:5000** no navegador. Para parar, aperte `Ctrl+C` no terminal.

> [!IMPORTANT]
> O repositório já vem com um banco de exemplo, processado por uma versão anterior. Na primeira vez, clique em **Reprocessar** para ver os números certos.

### Começar com o banco vazio

A variável `DATAPULSE_DB` define qual arquivo de banco usar. Se ele não existir, é criado na hora.

```powershell
# Windows (PowerShell)
$env:DATAPULSE_DB = "meus_dados.db"
.venv\Scripts\python app.py
```

```bash
# Linux e macOS
DATAPULSE_DB=meus_dados.db .venv/bin/python app.py
```

### Se algo der errado

| Problema | Solução |
|---|---|
| `python` não é reconhecido no Windows | Use `py` no lugar de `python`, ou reinstale o Python marcando **Add python.exe to PATH**. |
| `No module named 'flask'` | Rode o `pip install` e o `app.py` com o mesmo Python, o da pasta `.venv`, como nos comandos acima. |
| A porta 5000 está em uso | Troque `port=5000` na última linha de `app.py`. No macOS, o AirPlay costuma usar essa porta. |
| O 3D, o gráfico ou as fontes não aparecem | Eles são carregados da internet. Sem conexão, os números continuam funcionando. |
| A tela parece antiga depois de atualizar | Reinicie o servidor e recarregue a página com `Ctrl+F5`. |

## Como usar

1. Clique em **Enviar arquivo** e solte um CSV ou Excel de até 50 MB. Para só conhecer, gere a loja de exemplo na mesma tela.
2. Leia a conclusão na **Visão geral**: quantas linhas estão prontas, quantas saíram e por quê.
3. Abra **Caminho** para ver cada arquivo em 3D. Arraste para girar e clique numa etapa para entender o que acontece nela.
4. Em **Qualidade** e **Alertas**, veja o que merece atenção.
5. Em **Tabelas**, confira os dados de cada etapa ou faça uma consulta SQL.

## Como funciona

O DataPulse usa a arquitetura medalhão, com três camadas de dados no SQLite:

```mermaid
flowchart LR
    A["Arquivo<br/>CSV ou Excel"] --> B["Bronze<br/>cópia original"]
    B --> C["Silver<br/>dados organizados"]
    C --> D["Gold<br/>resultados"]
    B -. linhas idênticas .-> E["Removidas"]
    C -. valores suspeitos .-> F["Marcadas e fora<br/>dos resultados"]
```

| Camada | Na tela | O que acontece |
|---|---|---|
| Bronze | Originais | Guarda os dados como chegaram. É daqui que o reprocessamento parte. |
| Silver | Organizadas | Detecta números e datas, remove linhas idênticas e marca as suspeitas na coluna `_issues`. |
| Gold | Resultados | Resume vendas, clientes, produtos e pagamentos, só com linhas sem suspeita. Hoje é gerada para a loja de exemplo. |

### A nota de qualidade

| Critério | Peso | O que mede |
|---|:---:|---|
| Preenchimento | 25% | Quanto dos campos está preenchido |
| Valores válidos | 25% | Preços, quantidades, idades, e-mails e telefones que fazem sentido |
| Mantidos | 20% | Quantos registros do arquivo continuam depois da limpeza |
| Sem repetição | 15% | Se há registros repetidos |
| Atualidade | 15% | Nota cheia no primeiro dia, zero depois de uma semana |

### Estrutura do projeto

```text
DataPulse/
├── app.py                  Servidor Flask e API
├── database.py             Modelos e conexão com o SQLite
├── pipeline/
│   ├── cleaning.py         Leitura de arquivos e detecção de tipos
│   ├── engine.py           Etapas Bronze, Silver e Gold
│   ├── quality.py          Nota de qualidade
│   ├── alerting.py         Alertas
│   ├── insights.py         Filtros por arquivo e caminho dos dados
│   ├── profiler.py         Perfil de cada coluna
│   ├── schema_tracker.py   Mudanças de colunas
│   └── demo_data.py        Loja de exemplo
├── static/                 CSS, JavaScript, traduções e cena 3D
├── templates/index.html    Interface
└── test_datapulse.py       Testes
```

## API

A interface usa uma API JSON que você também pode chamar. Estas são as rotas principais:

| Método | Rota | O que faz |
|---|---|---|
| `POST` | `/api/upload` | Envia um CSV ou Excel no campo `file` |
| `POST` | `/api/pipeline/run` | Reprocessa tudo a partir da camada Bronze |
| `POST` | `/api/demo/load` | Cria a loja de exemplo |
| `GET` | `/api/overview` | Resumo geral |
| `GET` | `/api/quality` | Notas por tabela |
| `GET` | `/api/alerts` | Alertas ativos |
| `GET` | `/api/lineage` | Caminho dos dados |
| `GET` | `/api/export/<tabela>` | Baixa uma tabela em CSV |
| `POST` | `/api/sql` | Consulta `SELECT`, até 500 linhas e 5 segundos |

```bash
curl -F "file=@vendas.csv" http://localhost:5000/api/upload
```

## Testes

```powershell
# Windows (PowerShell)
.venv\Scripts\python -m unittest
```

```bash
# Linux e macOS
.venv/bin/python -m unittest
```

São 31 testes, que usam um banco temporário e não tocam nos seus dados.

## Segurança

O DataPulse ainda não tem login, por isso só aceita conexões do próprio computador. Não o exponha na internet. As consultas SQL usam uma conexão somente leitura.

## Créditos

Os arquivos `olist_*` são do [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), publicado sob CC BY-NC-SA 4.0.

Feito por [Cavalchi](https://github.com/Cavalchi).
