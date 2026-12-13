// Corre no <head>, antes de a página aparecer (para não piscar):
// - tema: o escolhido no botão ☾/☀; sem escolha, o CSS segue o tema do sistema;
// - empresa: a da sessão, que o servidor põe em <html data-company> (cores, fonte e logótipos vêm do CSS);
//   aqui só se troca o ícone do separador. A página de login é neutra (data-company="mixed").
{
  const COMPANIES = ['ica', 'nordigal'];
  const root = document.documentElement;
  try {
    const theme = localStorage.getItem('explorer-theme');
    if (theme === 'light' || theme === 'dark') root.dataset.theme = theme;
  } catch {
    // localStorage bloqueado: fica o tema do sistema
  }
  if (COMPANIES.includes(root.dataset.company)) {
    for (const link of document.querySelectorAll('link[data-icon]')) {
      link.href = `/static/brand/${root.dataset.company}/${link.dataset.icon}`;
    }
  }
}
