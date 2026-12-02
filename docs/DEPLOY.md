# Implantação da plataforma

A plataforma tem três partes, todas na mesma imagem Docker:

| Serviço | Comando | Função |
| --- | --- | --- |
| `web` | `radar-transparencia servidor` | Telas, login e API interna (porta 8000) |
| `worker` | `radar-transparencia worker` | Executa as verificações da fila e agenda as semanais |
| `db` | PostgreSQL 17 | Órgãos, usuários, unidades, histórico e pendências |

O web só coloca a verificação na fila. Quem visita o portal é o worker, porque uma verificação leva minutos (o Radar espera pelo menos 1 segundo entre páginas, por respeito aos portais).

## Opção 1: servidor com Docker Compose (recomendada)

Serve para VPS, servidor do órgão ou qualquer máquina com Docker.

```bash
git clone https://github.com/caio-machado-dev/radar-transparencia.git
cd radar-transparencia
cp .env.example .env
# edite o .env: SECRET_KEY, POSTGRES_PASSWORD e URL_BASE
docker compose up -d --build

# primeiro órgão e administrador (a senha é pedida no terminal)
docker compose run --rm web radar-transparencia criar-admin \
  --orgao "Controladoria-Geral do Estado" --nome "Seu nome" --email voce@orgao.se.gov.br
```

Configure o proxy com HTTPS (abaixo), abra `https://radar.seu-orgao.gov.br` e entre com o e-mail criado. Os outros usuários são adicionados pela tela **Equipe**.

Com `AMBIENTE=producao`, o login só funciona por HTTPS: o navegador recusa o cookie de sessão em HTTP e o formulário responde "O formulário expirou". Para um teste rápido em `http://localhost:8000`, use `AMBIENTE=desenvolvimento` no `.env`. Por padrão a porta 8000 só aceita conexões da própria máquina (`PORTA=127.0.0.1:8000`).

### HTTPS

Em produção (`AMBIENTE=producao`) o cookie de sessão só trafega por HTTPS. Ponha um proxy reverso na frente da porta 8000. Exemplo com Caddy, que emite o certificado sozinho:

```
radar.seu-orgao.gov.br {
    reverse_proxy localhost:8000
}
```

Com nginx, repasse `X-Forwarded-For` e `X-Forwarded-Proto`. Defina `FORWARDED_ALLOW_IPS` com o IP do proxy (visto de dentro do container, em geral o gateway da rede Docker) para o limite de tentativas de login enxergar o IP real. Se a porta 8000 só for acessível pelo proxy, `FORWARDED_ALLOW_IPS=*` também serve. Nesse caso, publique a porta só para a máquina: `PORTA=127.0.0.1:8000`.

### Atualizar para uma versão nova

```bash
git pull
docker compose up -d --build   # o serviço "migrar" aplica as migrações antes do web subir
```

### Backup

```bash
docker compose exec db pg_dump -U radar radar > backup-$(date +%F).sql
```

## Opção 2: plataformas gerenciadas (Railway, Render, Fly.io)

Crie dois serviços a partir deste repositório, os dois com o `Dockerfile`, e um PostgreSQL gerenciado:

- **web**: comando padrão da imagem. Comando de release ou pré-deploy: `radar-transparencia migrar`.
- **worker**: comando `radar-transparencia worker`, sem porta pública e sem healthcheck HTTP.
- Variáveis nos dois: as do `.env.example`, com `DATABASE_URL` apontando para o PostgreSQL (o formato `postgres://...` é aceito).
- No web, `FORWARDED_ALLOW_IPS=*`: essas plataformas já entregam o HTTPS por um proxy próprio, e é ele que informa o IP real de quem acessa.

A Vercel não serve para o worker: a verificação passa do tempo máximo de uma função.

## Opção 3: uma máquina só, sem PostgreSQL

Para testar ou para uso pequeno, o SQLite basta. Web e worker precisam ver o mesmo arquivo:

```bash
docker build -t radar-transparencia .
docker volume create radar-dados
docker run --rm -v radar-dados:/dados -e SECRET_KEY=... radar-transparencia radar-transparencia migrar
docker run -d --name radar-web -p 8000:8000 -v radar-dados:/dados --env-file .env radar-transparencia
docker run -d --name radar-worker -v radar-dados:/dados --env-file .env radar-transparencia radar-transparencia worker
```

## Sem Docker (desenvolvimento)

```bash
uv sync --extra web
uv run radar-transparencia migrar                 # cria ./radar.db
uv run radar-transparencia criar-admin --orgao "Órgão" --nome "Nome" --email voce@orgao.gov.br
uv run radar-transparencia servidor --recarregar  # http://localhost:8000
uv run radar-transparencia worker                 # em outro terminal
```

## Variáveis de ambiente

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `AMBIENTE` | `desenvolvimento` | `producao` exige `SECRET_KEY` forte e cookie só por HTTPS |
| `SECRET_KEY` | (de desenvolvimento) | Assina a sessão. Pelo menos 32 caracteres aleatórios |
| `DATABASE_URL` | `sqlite:///./radar.db` | SQLite ou PostgreSQL |
| `URL_BASE` | `http://localhost:8000` | Endereço público, usado nos e-mails |
| `DOMINIOS_PERMITIDOS` | `.gov.br,.leg.br,.jus.br,.mp.br,.def.br,.tc.br` | Só esses domínios podem ser verificados |
| `INTERVALO_AGENDAMENTO_DIAS` | `7` | Dias entre verificações automáticas |
| `INTERVALO_ENTRE_REQUISICOES` | `1` | Segundos entre páginas (mínimo 1) |
| `FUSO` | `America/Sao_Paulo` | Fuso das datas na tela |
| `INSTITUICAO_NOME` | vazio | Texto da barra azul do topo (ex.: nome do governo e do órgão) |
| `INSTITUICAO_LOGO` | vazio | Caminho de um logo PNG, SVG ou WebP exibido no cabeçalho |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | IPs do proxy reverso confiáveis para `X-Forwarded-*` |
| `SMTP_HOST`, `SMTP_PORTA`, `SMTP_USUARIO`, `SMTP_SENHA`, `SMTP_REMETENTE` | vazio | Aviso por e-mail de apontamento novo (opcional) |

## Segurança

- **Isolamento por órgão**: cada consulta filtra pelo órgão de quem está logado. Um usuário não vê, nem por URL, as unidades de outro órgão.
- **Proteção de rede (SSRF)**: o servidor só acessa domínios da lista permitida e só IPs públicos, inclusive nos redirecionamentos. Isso impede usar a plataforma para alcançar a rede interna ou os metadados da nuvem.
- **Senhas** com scrypt, limite de 5 tentativas de login em 15 minutos por e-mail e IP, CSRF em todos os formulários, CSP restrita e cookies `HttpOnly` e `SameSite=Lax`.
- O limite de tentativas fica na memória do processo. Com várias réplicas do web, limite também no proxy.

## Primeira execução no servidor

Alguns portais recusam acessos vindos de servidores na nuvem ou do exterior. Na primeira verificação de cada unidade, confira se ela concluiu. Se aparecer "o portal recusou o acesso automático", rode a plataforma num servidor no Brasil ou na rede do próprio órgão.
