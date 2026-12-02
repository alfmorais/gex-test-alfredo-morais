# Consumer Service

Este projeto é um backend em Python voltado para consumo e processamento de eventos de leads via mensageria (RabbitMQ), utilizando arquitetura baseada em **Domain-Driven Design (DDD)** com separação clara entre domínio, aplicação e infraestrutura.

O sistema recebe mensagens de leads, valida dados, processa regras de negócio e persiste informações em banco de dados MySQL de forma assíncrona.


## 🚀 Tecnologias utilizadas

- Python 3.13
- FastAPI
- Docker
- Docker Compose
- UV (gerenciador de dependências)
- SQLModel
- AsyncMy
- RabbitMQ
- Loguru
- Pytest


## 📌 Requisitos

Antes de iniciar, você precisa ter instalado:

- Python 3.13+
- Docker
- Docker Compose
- UV (>= 0.11.11)


## 📦 Instalação do projeto

### 1. Instalar dependências

```bash
uv sync
```

## 🐳 Rodando com Docker

### 1. Build da imagem

```bash
docker build -t consumer .
```

## ⚙️ Rodando localmente (sem Docker)

### 1. Instalar dependências

```bash
uv sync
```

### 2. Rodar aplicação

```bash
make run
```

## 🧪 Rodando testes

### Executar testes unitários

```bash
make unit-tests
```

Ou manualmente:

```bash
uv run pytest -vvv --cov=src --cov-report=term-missing
```

## 📁 Estrutura do projeto

O projeto segue arquitetura baseada em DDD:

```text
src/
├── application
│   ├── messages        # DTOs de entrada (mensagens de lead)
│   └── use_cases      # Casos de uso (regras de negócio)
│
├── domain
│   ├── entities        # Entidades de domínio
│   ├── enum            # Enums de negócio
│   ├── publishers      # Interfaces de mensageria
│   ├── repositories    # Contratos de persistência
│
├── infrastructure
│   ├── database        # Implementações MySQL (SQLModel)
│   ├── messaging       # RabbitMQ consumer/publisher
│   ├── log             # Logging
│
├── workers            # Workers de consumo de mensagens
├── main.py            # Entry point da aplicação
└── settings.py        # Configurações
```

## 🧠 Arquitetura

Fluxo principal do sistema:

```text
RabbitMQ → Consumer → Use Case → Domain → Repository → MySQL
```

### Responsabilidades

* **Consumer Worker**: escuta fila RabbitMQ
* **Application Layer**: orquestra casos de uso
* **Domain Layer**: regras de negócio puras
* **Infrastructure Layer**: banco, mensageria e integrações

## 🛠️ Qualidade de código

### Lint e formatação

```bash
make check
make format
```

### Tipagem

```bash
make mypy-check
```

### Pipeline completa

```bash
make all
```

## 📄 Observações

Não commitar exports de DLQ. Use `scripts/replay_dlq.py --dry-run` (task 0038) para inspeção local.

### Telefone normalizado e validade

O consumer usa `normalized_phone` (E.164) em `leads.phone` e nos payloads
`dist.*`. Quando `phone_valid=false`, `leads.phone` fica `NULL` (não gravamos o
telefone bruto) e a flag `phone_valid` é propagada para que o distributor
decida o que fazer com o lead.

Migração correspondente: `sql/008_leads_phone_valid.sql`. A stored procedure
v2 (`sql/006_sp_insert_lead_v2.sql`) recebe o parâmetro `p_phone_valid`; em
bancos já existentes, aplique os dois scripts manualmente (ver abaixo).

### Stored procedure `sp_insert_lead`

A versão vigente está em `sql/006_sp_insert_lead_v2.sql`. Ela substitui
`sql/002_stored_procedure.sql` (mantida como histórico) e só é aplicada
automaticamente quando o volume do MySQL é criado do zero.

Em banco existente, a partir da raiz do repositório, aplique primeiro a
coluna `phone_valid` (se ainda não existir) e depois a procedure:

```bash
mysql -h 127.0.0.1 -u root -p gex < sql/008_leads_phone_valid.sql
mysql -h 127.0.0.1 -u root -p gex < sql/006_sp_insert_lead_v2.sql
```

A v2 faz upsert de lead e pedido com
`INSERT ... ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id)`, tem
`EXIT HANDLER FOR SQLEXCEPTION` com `ROLLBACK` e `RESIGNAL` e retorna
`is_new_event` (1 = evento inserido, 0 = duplicado). A duplicata de evento é
detectada por um `CONTINUE HANDLER FOR 1062` escopado no insert de
`lead_events`: o SQLAlchemy liga `CLIENT_FOUND_ROWS` em toda conexão MySQL e,
nesse modo, `ROW_COUNT()` retorna 1 tanto para inserção quanto para duplicata
sem alteração em `ON DUPLICATE KEY UPDATE id = id`.

O `name`, `phone` e `phone_valid` do lead são gravados apenas na criação.
Atualizar o telefone de um lead existente é uma decisão de negócio de outro
fluxo e não é feita por esta procedure.

Teste de integração da procedure (com `DATABASE_*` apontando para o MySQL):

```bash
uv run pytest tests/integration/test_sp_insert_lead.py -m integration
```

* Projeto utiliza UV para gerenciamento de dependências
* Arquitetura desacoplada e orientada a eventos
* Processamento assíncrono via RabbitMQ
* Foco em escalabilidade e resiliência
