# Pesquisar ficheiros

## O ecrã

| Zona | O que mostra |
|---|---|
| Barra superior | botões Anterior, Seguinte, Subir e Atualizar; caminho da pasta atual (clicar numa parte abre essa pasta); caixa de pesquisa |
| Filtros | tipo de ficheiro, datas de modificação e **Pesquisa em tempo real** |
| Esquerda | árvore de pastas; um clique abre a pasta, a seta mostra as subpastas |
| Direita | pastas e ficheiros: nome, data, tipo e tamanho (e a pasta de cada resultado, numa pesquisa); clicar num título de coluna ordena, outro clique inverte |
| Barra inferior | número de itens, botões para o item selecionado e quando o índice foi atualizado |

## Pesquisar

1. Escolher na árvore a pasta onde começar. A pesquisa inclui todas as subpastas.
2. Escrever o nome ou parte do nome. Maiúsculas e acentos não contam.
3. Se quiser, escolher o tipo e o intervalo de datas. Em **Tipo → Outro…** pode escrever extensões
   (por exemplo `dwg, xml`). Não há botão "aplicar": cada filtro aplica-se assim que o muda.
4. Os resultados aparecem enquanto escreve, a partir da 3.ª letra (os primeiros 200). Carregue em
   **Enter** ou em **Pesquisar** para ver todos.

Também pode pesquisar só por tipo ou por datas, sem escrever nada: escolher **PDF** mostra logo todos os
PDF da pasta e das subpastas. **Limpar filtros** tira os filtros e mostra outra vez a pasta (ou a pesquisa
pelo nome, se escreveu algum). Para sair da pesquisa, clique numa pasta ou em **Subir**.

### Pesquisa dentro dos PDF

A mesma caixa procura também **dentro do texto dos PDF**. Primeiro aparecem os ficheiros e pastas encontrados
pelo nome; depois, os PDF que têm as palavras no texto, com um excerto por baixo do nome e as palavras
realçadas. A barra inferior diz quantos foram encontrados pelo texto.

- Todas as palavras têm de estar no texto, por qualquer ordem. Maiúsculas e acentos não contam, e o início de
  uma palavra chega (`fatur` encontra "fatura" e "faturação").
- PDF digitalizados (imagens de papel) não têm texto e só são encontrados pelo nome.
- Não funciona na pesquisa em tempo real, nem com `*` ou `?`.
- Um PDF novo ou alterado só é encontrado pelo texto depois de o índice o ler (normalmente menos de uma hora).

### Caracteres especiais

| Escrever | Encontra |
|---|---|
| `relatorio` | qualquer ficheiro com "relatorio" no nome |
| `*.pdf` | ficheiros que terminam em `.pdf` |
| `relat*2026*` | nomes que começam por "relat" e têm "2026" depois (só no nome) |

### Pesquisa rápida e pesquisa em tempo real

- **Rápida** (por defeito): usa um índice atualizado a cada 30 minutos. Responde de imediato, mas pode
  estar até 30 minutos atrasada: um ficheiro acabado de criar pode ainda não aparecer, e um ficheiro
  apagado pode ainda aparecer (ao descarregá-lo, a ferramenta avisa que já não existe). O ecrã mostra
  quando o índice foi atualizado pela última vez.
- **Em tempo real**: percorre as pastas no momento. Vê sempre o estado atual, mas é mais lenta em
  pastas grandes. Os resultados aparecem à medida que são encontrados e pode carregar em **Parar**.

Marcar **Pesquisa em tempo real** repete logo a pesquisa atual dessa forma, e mudar um filtro também.
Enquanto está marcada, escrever na caixa não pesquisa a cada letra: carregue em Enter, porque percorre as
pastas no momento e demora mais.

### Pastas nos resultados

Quando não escolhe nenhum tipo de ficheiro, a pesquisa também encontra **pastas** pelo nome (por exemplo
`viana do castelo`). As pastas aparecem primeiro; abrir uma pasta mostra o seu conteúdo.

## Com um resultado

| Ação | Como |
|---|---|
| Descarregar | duplo clique no ficheiro, ou selecionar e **Descarregar** |
| Abrir uma pasta | duplo clique, ou selecionar e **Abrir** |
| Abrir a pasta onde está | botão **Abrir pasta** (só numa pesquisa) |
| Copiar o caminho (`\\ndgfs01\DATA$\...`) | botão **Copiar caminho**; colar na barra do Explorer do Windows |

Passar o rato sobre uma linha mostra o caminho completo.

## Atalhos de teclado

| Tecla | Ação |
|---|---|
| ↑ ↓ Home End | mudar de linha (↓ na caixa de pesquisa salta para os resultados) |
| Enter | abrir a pasta ou descarregar o ficheiro |
| Backspace ou Alt+↑ | subir uma pasta |
| Alt+← / Alt+→ | anterior / seguinte |
| Ctrl+F ou F3 | ir para a caixa de pesquisa |
| Esc | parar a pesquisa |
| Ctrl+C | copiar o caminho do item selecionado |
| F5 | atualizar a lista |

O endereço da página guarda a pasta e a pesquisa: pode guardá-lo nos favoritos ou enviá-lo a um colega.
