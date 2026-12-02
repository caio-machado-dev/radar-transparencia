# Já existe algo parecido? Pesquisa e proposta

Data da pesquisa: 2 de dezembro de 2026.

## Resposta curta

**Sim, existem soluções que fazem partes disso, inclusive um robô oficial em Sergipe.** Não encontrei uma ferramenta que reúna, ao mesmo tempo: código aberto, vários estados, avaliação sob demanda sem cadastro, critérios editáveis e link de evidência por item. "Não encontrei" não é o mesmo que "não existe": a busca foi pela web, não foi exaustiva, e não testei nenhum dos produtos.

Um avaliador genérico a mais seria, em boa parte, retrabalho. O espaço que sobra é mais estreito: apoio aberto e gratuito ao controle interno **entre** as avaliações oficiais.

## O que já existe

### Programa oficial nacional

O PNTP, coordenado pela Atricon, avalia portais com autoavaliação do controle interno e validação pelos Tribunais de Contas, e divulga os resultados no [Radar da Transparência Pública](https://radardatransparencia.atricon.org.br) ([TCU](https://portal.tcu.gov.br/imprensa/noticias/pntp-2026-entra-na-fase-de-garantia-da-qualidade)). O sistema de avaliação é o Avalia, com cadastro.

**Atenção ao nome:** "Radar Transparência" é quase igual a "Radar da Transparência Pública". Antes do deploy, vale trocar o nome para não parecer um serviço oficial.

### Robôs de Tribunais de Contas

| Robô | Estado | O que se sabe |
| --- | --- | --- |
| Serigy (TCE-SE) | SE | Avalia automaticamente o PETP. Em 2026, 43 unidades gestoras, janela prevista de 27/10 a 29/11, com revisão da área técnica ([notícia de 25/08/2026](https://www.tce.se.gov.br/SitePages/noticia.aspx?postID=3266)) |
| Turmalina (TCE-PB) | PB | Monitora despesas, receitas, contratos, licitações, pessoal e outros itens (visto só em resultados de busca) |
| Cazumbá (TCE-MA) | MA | Começou verificando se os portais estão no ar ([TCE-MA](https://www.tcema.tc.br/index.php/noticias/3069-tecnologia-robo-cazumba-vai-monitorar-portais-da-transparencia-de-todo-o-estado), visto só em resultados de busca) |

Detalhes do Serigy que afetam este projeto:

- Os gestores recebem avaliações com os pontos a corrigir e há resultados consolidados no Observatório do TCE-SE. Uma notícia de 2025 falava em avaliação quinzenal, a de [maio de 2026](https://www.tce.se.gov.br/SitePages/noticia.aspx?postID=3223) fala em mensal.
- O TCE-SE publica um esquema de marcação HTML para os portais, o [Serigy Schema](https://serigy.tce.se.gov.br/). Não confirmei se a marcação é obrigatória nem como o robô a usa.
- Há execução sob demanda (Invoker), restrita a unidades cadastradas, com CPF do responsável e um código inserido no portal.

### Produtos comerciais

Resumo do que cada página afirma sobre si mesma:

| Produto | O que é | Preço publicado |
| --- | --- | --- |
| [Câmara Digital](https://camaradigital.app/) | Varredura automática de portais de câmaras. Tem [diagnóstico gratuito](https://camaradigital.app/diagnostico) com URL e e-mail, mais um simulado manual de 7 critérios essenciais | A partir de R$ 1.490/mês |
| [Softagon PNTP](https://softagon.com.br/produto/pntp-softagon) | Nota calculada a partir do que o órgão preenche | Não informado |
| [Pórtico e-Gov](https://www.portico.app.br/e-gov) | Portal de transparência hospedado, com painel de critérios e evidências | Não informado |
| [Minas Transparente](https://minastransparente.com.br/) | Portal em SaaS com checklist de conformidade | Não informado |

O Câmara Digital é o mais próximo da ideia de "colar a URL e ver o diagnóstico".

### Academia e código aberto

- [Torres et al., UFCG e IFPB, 2026](https://sol.sbc.org.br/index.php/wcge/article/view/43605): scraping com GPT-5 em câmaras do Acre, só o item "disponibilidade". Acurácia de 85,81%, precisão de 95,72% e recall de 74,60% contra avaliadores humanos. Não vi código publicado.
- [Costa et al., UFF, 2023](https://sol.sbc.org.br/index.php/wcge/article/view/24863): ferramenta web que apoia a avaliação com um guia de 268 itens. [Código](https://github.com/flaviabernardini/edgaNiteroi) sem atualização desde 2023 e sem licença detectada.
- [Analise_PNTP_Transparencia](https://github.com/relitosouza/Analise_PNTP_Transparencia): painel e scrapers voltados a Osasco, sem licença detectada.

## Onde o projeto está hoje

Situação no momento da pesquisa: triagem por palavras-chave, sem medição de precisão, sem respeitar o `robots.txt` e sem teste em portais reais. O trabalho de 2026 com LLM é uma referência a perseguir.

Depois da pesquisa, no mesmo dia, entraram o respeito ao `robots.txt`, a distinção entre link e menção no texto, correções vindas de testes em portais reais e o painel estático. A precisão continua sem medição.

## Proposta

### Fase 0: base de confiança

1. Escolher outro nome.
2. Respeitar o `robots.txt`.
3. Conferir à mão de 5 a 10 portais e medir precisão e recall da ferramenta.
4. Conversar com 2 ou 3 pessoas de controle interno: o que o Avalia e o robô do tribunal não resolvem para elas?

### Fase 1: pipeline e front, sem servidor

- GitHub Actions agendado roda o `lote` sobre uma lista curada de órgãos e guarda o histórico em JSON.
- Site estático no GitHub Pages mostra, por órgão, os itens, o link de evidência e a evolução no tempo.
- Sem custo de servidor para um repositório público.
- Antes de contar com isso, fazer uma rodada de teste: alguns portais podem bloquear IPs de nuvem ou do exterior.
- Não publicar ranking com nomes de órgãos enquanto a precisão não for medida. Mostrar "indícios encontrados", não um veredito.

### Fase 2: avaliação sob demanda

"Cole a URL e veja o resultado" exige API, fila, limite de requisições, lista de domínios permitidos (por exemplo `.gov.br` e `.leg.br`) e proteção contra SSRF. Sem isso, um endpoint público pode ser usado para atacar redes internas ou sobrecarregar portais.

### Mudança no roadmap

O item "critérios do PETP Sergipe" se sobrepõe ao Serigy. Alternativas mais úteis:

- reconhecer a marcação do Serigy Schema, quando houver, como evidência forte;
- ligar cada critério ao número do item na matriz pública do PNTP.

## O que não consegui verificar

- Se o Radar da Atricon oferece download dos dados: a página recusou a leitura automática (erro 403). Vale abrir no navegador, porque isso permitiria comparar a ferramenta com avaliações oficiais.
- A lista de critérios usada pelo Serigy.
- Como os produtos comerciais funcionam na prática.
- Se outros tribunais têm robôs semelhantes.
