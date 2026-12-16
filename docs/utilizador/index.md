# Guia do utilizador

!!! info "Em construção"
    A navegação, a pesquisa, a pré-visualização e o login já funcionam. Falta o endereço definitivo.

## Para que serve

A NORDICA-LIB encontra ficheiros na partilha de rede da empresa (`\\ndgfs01\DATA$`) sem ser preciso
abrir pasta a pasta. Pode procurar por:

- **nome ou parte do nome** (por exemplo `fatura` encontra `Fatura_2026_03.pdf`);
- **tipo de ficheiro** (por exemplo só `pdf` ou `xlsx`);
- **data de modificação** (entre duas datas).

Também procura **dentro do texto dos PDF**. Depois de encontrar um ficheiro, pode pré-visualizá-lo (as
primeiras páginas, ao passar o rato no olho) ou abri-lo no browser. Word, Excel e outros tipos que o browser
não mostra são descarregados.

## Como aceder

1. Estar na rede da empresa ou ligado à VPN.
2. Abrir no browser o endereço da ferramenta *(a definir)*.
3. Entrar com o utilizador e a palavra-passe do Windows (por exemplo `jose.ferreira`; também
   serve `PSM\jose.ferreira`). O email não serve como utilizador. *(Nesta fase de testes pode ainda haver
   utilizadores de teste.)* O olho no campo da palavra-passe mostra ou oculta o que se escreveu. A sessão dura 8 horas; para sair, botão **Sair** no canto superior direito.
   As cores e o logótipo são os da sua empresa (ICA ou Nordigal). O botão ☾/☀ ao lado muda entre tema claro e
   escuro; sem escolha, segue o tema do Windows.
4. Depois de 3 palavras-passe erradas, é preciso esperar 30 minutos. É uma proteção: o Windows bloqueia a
   conta ao fim de 5 erros, e assim a NORDICA-LIB nunca a bloqueia sozinha.
5. Se a palavra-passe tiver expirado, a NORDICA-LIB avisa: mude-a no Windows (Ctrl+Alt+Del, "Alterar uma
   palavra-passe") e entre de novo.

## O que a ferramenta não mostra

- Ficheiros e pastas **ocultos** no Windows (e o que estiver dentro de uma pasta oculta), como o
  Explorador do Windows. Inclui os temporários do Office (`~$...`) e os `Thumbs.db`.
- Pastas reservadas pela administração da aplicação.

## O que a ferramenta não faz

- Não altera, move nem apaga ficheiros.
- Não abre ficheiros no Word, no Excel ou noutros programas: PDF, imagens e texto abrem no browser; os outros
  tipos descarregam-se.
- Todos os utilizadores veem as mesmas pastas, as que a conta de serviço da ferramenta consegue ler.

## Mais

- [Pesquisar ficheiros](pesquisa.md)
- [Perguntas frequentes](faq.md)
