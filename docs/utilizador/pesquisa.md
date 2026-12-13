# Pesquisar ficheiros

## O ecrã

| Zona | O que mostra |
|---|---|
| Barra superior | caminho da pasta atual, caixa de pesquisa e filtros (tipo e datas) |
| Esquerda | árvore de pastas; um clique abre a pasta |
| Direita | lista de pastas e ficheiros: nome, pasta, tamanho e data; clicar num título de coluna ordena |

## Pesquisar

1. Escolher na árvore a pasta onde começar. A pesquisa inclui todas as subpastas.
2. Escrever o nome ou parte do nome. Maiúsculas e acentos não contam.
3. Se quiser, escolher o tipo e o intervalo de datas.
4. Carregar em **Enter** ou em **Pesquisar**.

### Caracteres especiais

| Escrever | Encontra |
|---|---|
| `relatorio` | qualquer ficheiro com "relatorio" no nome |
| `*.pdf` | ficheiros que terminam em `.pdf` |
| `relat*2026*` | nomes que começam por "relat" e têm "2026" depois |

### Pesquisa rápida e pesquisa em tempo real

- **Rápida** (por defeito): usa um índice atualizado a cada 30 minutos. Responde de imediato, mas pode
  estar até 30 minutos atrasada: um ficheiro acabado de criar pode ainda não aparecer, e um ficheiro
  apagado pode ainda aparecer (ao descarregá-lo, a ferramenta avisa que já não existe). O ecrã mostra
  quando o índice foi atualizado pela última vez.
- **Em tempo real**: percorre as pastas no momento. Vê sempre o estado atual, mas é mais lenta em
  pastas grandes. Os resultados aparecem à medida que são encontrados e pode carregar em **Parar**.

### Pastas nos resultados

Quando não escolhe nenhum tipo de ficheiro, a pesquisa também encontra **pastas** pelo nome (por exemplo
`viana do castelo`). As pastas aparecem primeiro; abrir uma pasta mostra o seu conteúdo.

## Com um resultado

| Ação | Como |
|---|---|
| Descarregar | duplo clique no ficheiro |
| Abrir a pasta onde está | botão **Abrir pasta** |
| Copiar o caminho (`\\ndgfs01\DATA$\...`) | botão **Copiar caminho**; colar na barra do Explorer do Windows |
