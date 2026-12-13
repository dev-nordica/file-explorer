// Página de login. Depois de entrar, volta à interface com o mesmo endereço (#path=..., se havia),
// que o browser mantém ao ser redirecionado de / para /login.

const form = document.getElementById('login-form');
const username = document.getElementById('username');
const password = document.getElementById('password');
const error = document.getElementById('login-error');
const button = document.getElementById('btn-login');

function showError(message) {
  error.textContent = message;
  error.hidden = !message;
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (username.value.trim().length < 2 || password.value.length < 3) {
    showError('Indique o utilizador e a palavra-passe.');
    (username.value.trim().length < 2 ? username : password).focus();
    return;
  }
  button.disabled = true;
  showError('');
  try {
    const response = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: username.value.trim(), password: password.value }),
    });
    if (response.ok) {
      location.replace(`/${location.hash}`);
      return;
    }
    let message = 'Não foi possível entrar.';
    try {
      const body = await response.json();
      if (typeof body.detail === 'string') message = body.detail;
    } catch {
      // sem JSON: fica a mensagem genérica
    }
    showError(message);
    password.value = '';
    password.focus();
  } catch {
    showError('Sem ligação ao servidor. Tente de novo.');
  } finally {
    button.disabled = false;
  }
});

username.focus();
