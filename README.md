# GEX Microservices Platform

Este projeto é uma plataforma de microservices composta por diferentes aplicações Python, integradas via **RabbitMQ**, banco de dados **MySQL** e serviços auxiliares em container.

O ambiente completo é orquestrado via **Docker Compose**, permitindo subir toda a infraestrutura com um único comando.


## 🚀 Arquitetura do sistema

O sistema é composto pelos seguintes serviços:

- **webhook** → Recebe eventos externos e inicia o fluxo
- **consumer** → Consome mensagens de leads e processa regras de negócio
- **distributor** → Responsável por distribuição e orquestração de mensagens
- **mockoon** → Simula endpoints externos para testes de webhook
- **mysql** → Banco de dados principal
- **rabbitmq** → Mensageria assíncrona entre serviços


## 📌 Requisitos

Antes de rodar o projeto, você precisa ter instalado:

- Docker
- Docker Compose


## 🔐 Configuração de segredos

Nenhum segredo real é versionado. Antes de subir a stack, crie o arquivo local `.env` na raiz a partir do exemplo:

```bash
cp .env.example .env
# edite o .env e defina os valores reais
```

O `.env` é ignorado pelo Git e não deve ser versionado; o `.env.example` contém apenas placeholders.

Variáveis obrigatórias no `.env` da raiz:

- `GRUMER_SECRET_KEY`: chave em hexadecimal com 64 caracteres (32 bytes), usada para descriptografar os payloads Grummer. Gere uma chave nova com `openssl rand -hex 32`. O serviço `webhook` não inicia sem ela e o `docker compose` falha com uma mensagem explícita caso ela não esteja definida.
- `MYSQL_ROOT_PASSWORD`: senha do usuário `root` do MySQL.
- `RABBITMQ_DEFAULT_PASS`: senha do usuário do RabbitMQ.
- `RABBITMQ_DEFAULT_USER`: usuário do RabbitMQ (opcional; o padrão é `guest`).

Para rodar as aplicações fora do Docker, use o `.env.example` de cada app como base e crie o `.env` local correspondente (por exemplo, `apps/webhook/.env`).

> ⚠️ **Rotação de chave:** a chave Grummer que já foi versionada neste repositório deve ser considerada **comprometida**. Ela foi removida dos arquivos versionados e deve ser revogada/rotacionada no gateway Grummer e em todos os ambientes. Nunca reutilize a chave antiga em produção. Se o repositório já foi exposto publicamente, avalie com o time a limpeza do histórico Git; a rotação no gateway é obrigatória de qualquer forma.

## ⚙️ Como rodar o projeto

### 1. Subir toda a infraestrutura

Na raiz do projeto, execute:

```bash
docker compose up -d --build
````

### 2. Verificar serviços rodando

```bash
docker ps
```

### 3. Derrubar ambiente

```bash
docker compose down
```

## 🌐 Endpoints dos serviços

| Serviço     | URL local                                             |
| ----------- | ------------------------------------------------------|
| Webhook     | [http://localhost:9000](http://localhost:9000/docs)   |
| Consumer    |                                                       |
| Distributor |                                                       |
| Mockoon     |                                                       |
| RabbitMQ UI | [http://localhost:15672](http://localhost:15672)      |


## 🧪 Testes

Cada aplicação é independente e possui sua própria suíte de testes.

Para rodar os testes, entre na pasta do serviço desejado:

### Exemplo (Consumer)

```bash
cd apps/consumer
uv sync
make unit-tests
```

### Exemplo (Distributor)

```bash
cd apps/distributor
uv sync
make unit-tests
```

### Exemplo (Webhook)

```bash
cd apps/webhook
uv sync
make unit-tests
```


## 🗄️ Banco de dados

* MySQL roda na porta `3306`
* Database padrão: `gex`
* Scripts de inicialização ficam em:

```text
/sql
```


## 📡 Mensageria

* RabbitMQ disponível na porta `5672`
* Management UI: `http://localhost:15672`

  * user: `guest` (ou o valor de `RABBITMQ_DEFAULT_USER`)
  * password: definida em `RABBITMQ_DEFAULT_PASS` no `.env` da raiz


## 🔧 Mock de integração externa

O serviço **Mockoon** simula APIs externas usadas pelos webhooks.

* URL base: `http://localhost:12000`
* Endpoint principal: `/webhook`


## 🧠 Observações importantes

* Toda infraestrutura é gerenciada via Docker
* Não é necessário instalar dependências Python globalmente
* Cada serviço é independente e pode ser executado separadamente
* Os testes devem ser executados dentro de cada app individual
* O sistema foi projetado para simular um ambiente distribuído real


## 📦 Subindo o projeto completo (resumo)

```bash
docker compose up -d --build
```