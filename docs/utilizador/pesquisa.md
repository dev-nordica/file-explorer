# Pesquisar ficheiros

## O ecrã

| Zona | O que mostra |
|---|---|
| Barra superior | botões Anterior, Seguinte, Subir e Atualizar; caminho da pasta atual (clicar numa parte abre essa pasta); caixa de pesquisa |
| Filtros | tipo de ficheiro e datas de modificação |
| Esquerda | árvore de pastas; um clique abre a pasta, a seta mostra as subpastas |
| Direita | pastas e ficheiros: nome, botões Abrir e Pré-visualização, data, tipo e tamanho; clicar num título de coluna ordena, outro clique inverte |

## Pesquisar

1. Escolher na árvore a pasta onde começar. A pesquisa inclui todas as subpastas.
2. Escrever o nome ou parte do nome. Maiúsculas e acentos não contam.
3. Se quiser, escolher o tipo e o intervalo de datas (se o menu Tipo mostrar só um tipo, a pesquisa procura
   sempre esse). Em **Tipo → Outro…** pode escrever extensões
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
- Não funciona com `*` ou `?`.
- Um PDF novo ou alterado só é encontrado pelo texto depois de o índice o ler (normalmente menos de uma hora).

### Caracteres especiais

| Escrever | Encontra |
|---|---|
| `relatorio` | qualquer ficheiro com "relatorio" no nome |
| `*.pdf` | ficheiros que terminam em `.pdf` |
| `relat*2026*` | nomes que começam por "relat" e têm "2026" depois (só no nome) |

### Atualização dos resultados

A pesquisa usa um índice atualizado a cada 30 minutos. Responde de imediato, mas pode estar até 30 minutos
atrasada: um ficheiro acabado de criar pode ainda não aparecer, e um ficheiro apagado pode ainda aparecer (ao
descarregá-lo, a ferramenta avisa que já não existe). A barra inferior mostra quando o índice foi atualizado.
Enquanto não há índice (por exemplo, logo depois de instalar), a pesquisa percorre as pastas no momento: é mais
lenta e a barra avisa.

### Pastas nos resultados

Quando não escolhe nenhum tipo de ficheiro, a pesquisa também encontra **pastas** pelo nome (por exemplo
`viana do castelo`). As pastas aparecem primeiro; abrir uma pasta mostra o seu conteúdo.

## Com um resultado

| Ação | Como |
|---|---|
| Abrir no browser | botão do documento ao lado do nome, duplo clique ou Enter: PDF, imagens e texto abrem num separador novo do browser, não no programa do Windows. Para guardar uma cópia, use o botão de download do próprio browser |
| Ver sem abrir | botão do olho ao lado do nome, ou a tecla **Espaço**: abre um cartão com a primeira página (PDF) ou a imagem |
| Word, Excel e outros | o browser não os mostra: o botão ao lado do nome tem uma seta e descarrega o ficheiro |
| Abrir uma pasta | botão ao lado do nome, duplo clique ou Enter |
| Copiar o caminho (`\\ndgfs01\DATA$\...`) | botão **Copiar caminho** no cartão de pré-visualização; colar na barra do Explorer do Windows |

Passar o rato sobre uma linha mostra o caminho completo.

No cartão, ← → passam ao ficheiro anterior ou seguinte, Enter abre e Esc (ou um clique fora) fecha. Alguns
ficheiros não têm pré-visualização (danificados, protegidos ou muito grandes): o cartão mostra o ícone.

Se o browser bloquear o separador novo, permita as janelas de pop-up para a NORDICA-LIB (ícone na barra de
endereço).

## Atalhos de teclado

| Tecla | Ação |
|---|---|
| ↑ ↓ Home End | mudar de linha (↓ na caixa de pesquisa salta para os resultados) |
| Enter | abrir a pasta, ou abrir o ficheiro no browser (os outros tipos descarregam-se) |
| Espaço | pré-visualização (cartão) do ficheiro selecionado |
| Backspace ou Alt+↑ | subir uma pasta |
| Alt+← / Alt+→ | anterior / seguinte |
| Ctrl+F ou F3 | ir para a caixa de pesquisa |
| Esc | parar a pesquisa |
| F5 | atualizar a lista |

O endereço da página guarda a pasta e a pesquisa: pode guardá-lo nos favoritos ou enviá-lo a um colega.
