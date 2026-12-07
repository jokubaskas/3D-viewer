// Prisijungimas, slaptažodžio nusistatymas pagal kvietimą (#invite=…), vartotojo meniu.
import { api } from './api.js';
import { logoSvg } from '../logo.js';
import { t } from '../i18n.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

function screen(inner) {
  const el = document.createElement('div');
  el.className = 'auth-screen';
  el.innerHTML = `<form class="auth-card" autocomplete="on" novalidate>${logoSvg('auth-logo')}<div class="auth-sub">3D Matuoklis</div>${inner}<div class="auth-err" hidden></div></form>`;
  document.body.append(el);
  return el;
}

/** Prisijungimo langas; grąžina pažadą, kuris išsipildo prisijungus (puslapis perkraunamas). */
export function showLogin() {
  const el = screen(`
    <h1>Prisijungimas</h1>
    <label>El. paštas<input name="email" type="email" autocomplete="username" required autofocus /></label>
    <label>Slaptažodis<input name="password" type="password" autocomplete="current-password" required /></label>
    <label data-mfa hidden>${t('Kodas iš autentifikavimo programėlės')}<input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" pattern="[0-9 ]*" /></label>
    <button class="btn btn-primary" type="submit">Prisijungti</button>
    <button class="btn btn-ghost btn-sm" type="button" data-forgot>Pamiršote slaptažodį?</button>
    <p class="small muted">Paskyrą sukuria administratorius.</p>`);
  const f = el.querySelector('form');
  el.querySelector('[data-forgot]').addEventListener('click', () => (el.remove(), showForgot(f.email.value)));
  f.addEventListener('submit', async (e) => {
    e.preventDefault();
    const err = el.querySelector('.auth-err');
    err.hidden = true;
    f.querySelector('button').disabled = true;
    try {
      const mfa = !el.querySelector('[data-mfa]').hidden;
      await api('auth/login', { method: 'POST', body: { email: f.email.value, password: f.password.value, ...(mfa ? { code: f.code.value } : {}) } });
      location.reload();
    } catch (ex) {
      err.textContent = t(ex.message);
      err.hidden = false;
      // Dviejų žingsnių prisijungimas: slaptažodis teisingas – prašomas kodas (slaptažodis paliekamas)
      if (ex.data?.mfa) {
        el.querySelector('[data-mfa]').hidden = false;
        f.code.value = '';
        f.code.focus();
      } else {
        f.password.value = '';
        f.password.focus();
      }
    } finally {
      f.querySelector('button').disabled = false;
    }
  });
  // Žymeklis į el. paštą – tik jei vartotojas (ar slaptažodžių tvarkyklė) dar nieko nepradėjo pildyti
  setTimeout(() => !f.contains(document.activeElement) && f.email.focus(), 50);
}

/** Slaptažodžio priminimas: nuoroda el. paštu (jei serveryje įjungti laiškai). */
function showForgot(email = '') {
  const el = screen(`
    <h1>Slaptažodžio keitimas</h1>
    <p class="small">Įveskite paskyros el. paštą – atsiųsime nuorodą naujam slaptažodžiui nustatyti.</p>
    <label>El. paštas<input name="email" type="email" autocomplete="username" required value="${esc(email)}" /></label>
    <button class="btn btn-primary" type="submit">Siųsti nuorodą</button>
    <button class="btn btn-ghost btn-sm" type="button" data-back>Grįžti į prisijungimą</button>
    <p class="small auth-ok" hidden></p>`);
  const f = el.querySelector('form');
  el.querySelector('[data-back]').addEventListener('click', () => (el.remove(), showLogin()));
  f.addEventListener('submit', async (e) => {
    e.preventDefault();
    const err = el.querySelector('.auth-err');
    const ok = el.querySelector('.auth-ok');
    err.hidden = ok.hidden = true;
    if (!f.email.value.includes('@')) {
      err.textContent = t('Įveskite el. paštą');
      err.hidden = false;
      return;
    }
    f.querySelector('button[type=submit]').disabled = true;
    try {
      const r = await api('auth/forgot', { method: 'POST', body: { email: f.email.value } });
      ok.textContent = r.mail
        ? t('Jei tokia paskyra yra, nuoroda išsiųsta. Patikrinkite el. paštą (ir šlamšto aplanką).')
        : t('El. laiškai šiame serveryje neįjungti – kreipkitės į administratorių, jis atsiųs naują nuorodą.');
      ok.hidden = false;
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    } finally {
      f.querySelector('button[type=submit]').disabled = false;
    }
  });
  setTimeout(() => f.email.focus(), 50);
}

/** Serveris (portalas) laikinai nepasiekiamas – bandoma vėl kas 5 s. */
export function showDown() {
  const el = screen(`<h1>Serveris paleidžiamas</h1><p>Paskyrų paslauga dar neatsako. Puslapis atsinaujins automatiškai.</p><button class="btn btn-outline" type="submit">Bandyti dabar</button>`);
  el.querySelector('form').addEventListener('submit', (e) => (e.preventDefault(), location.reload()));
  setTimeout(() => location.reload(), 5000);
}

/** Kvietimo nuoroda: slaptažodžio nusistatymas. */
export async function showInvite(token) {
  let info = null;
  try {
    info = await api(`auth/invite?token=${encodeURIComponent(token)}`);
  } catch (ex) {
    const el = screen(`<h1>Nuoroda negalioja</h1><p>${esc(ex.message)}</p><a class="btn btn-outline" href="./">Į prisijungimą</a>`);
    el.querySelector('form').addEventListener('submit', (e) => e.preventDefault());
    return;
  }
  const el = screen(`
    <h1>${esc(t(info.reset ? 'Naujas slaptažodis' : 'Slaptažodžio nustatymas'))}</h1>
    <p class="small">${esc(info.name ? `${info.name} · ` : '')}${esc(info.email)}</p>
    <input type="email" name="username" autocomplete="username" value="${esc(info.email)}" hidden />
    <label>Naujas slaptažodis<input name="password" type="password" autocomplete="new-password" minlength="10" required /></label>
    <label>Pakartokite<input name="password2" type="password" autocomplete="new-password" required /></label>
    <p class="small muted">Bent 10 simbolių. Geriausia – kelių žodžių frazė.</p>
    <button class="btn btn-primary" type="submit">Išsaugoti ir prisijungti</button>`);
  const f = el.querySelector('form');
  f.addEventListener('submit', async (e) => {
    e.preventDefault();
    const err = el.querySelector('.auth-err');
    err.hidden = true;
    if (f.password.value !== f.password2.value) {
      err.textContent = t('Slaptažodžiai nesutampa');
      err.hidden = false;
      return;
    }
    try {
      await api('auth/invite', { method: 'POST', body: { token, password: f.password.value } });
      history.replaceState(null, '', location.pathname + location.search); // raktas pašalinamas iš adreso
      location.reload();
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    }
  });
  setTimeout(() => !f.contains(document.activeElement) && f.password.focus(), 50);
}

/** Slaptažodžio keitimas (prisijungus). */
export function changePasswordDialog(toast) {
  const d = document.createElement('dialog');
  d.className = 'dialog';
  d.innerHTML = `<form method="dialog" class="auth-dialog">
      <h2>Keisti slaptažodį</h2>
      <input type="text" name="username" autocomplete="username" hidden />
      <label class="row">Dabartinis <input name="current" type="password" autocomplete="current-password" required /></label>
      <label class="row">Naujas <input name="password" type="password" autocomplete="new-password" minlength="10" required /></label>
      <label class="row">Pakartokite <input name="password2" type="password" autocomplete="new-password" required /></label>
      <p class="small muted">Pakeitus kitose naršyklėse ir kompiuteriuose būsite atjungti.</p>
      <div class="auth-err" hidden></div>
      <menu><button class="btn btn-ghost" type="button" data-cancel>Atšaukti</button><button class="btn btn-primary" value="ok">Keisti</button></menu>
    </form>`;
  document.body.append(d);
  const f = d.querySelector('form');
  d.querySelector('[data-cancel]').addEventListener('click', () => d.close());
  f.addEventListener('submit', async (e) => {
    if (e.submitter?.value !== 'ok') return;
    e.preventDefault();
    const err = d.querySelector('.auth-err');
    err.hidden = true;
    if (f.password.value !== f.password2.value) {
      err.textContent = t('Slaptažodžiai nesutampa');
      err.hidden = false;
      return;
    }
    try {
      await api('me/password', { method: 'POST', body: { current: f.current.value, password: f.password.value } });
      d.close();
      toast(t('Slaptažodis pakeistas'), 'success');
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    }
  });
  d.addEventListener('close', () => d.remove());
  d.showModal();
}

/** Dviejų žingsnių prisijungimas (kodas iš telefono programėlės): įjungimas su QR kodu arba išjungimas. */
export function mfaDialog(user, toast, onChange) {
  const d = document.createElement('dialog');
  d.className = 'dialog';
  const on = !!user.mfa;
  d.innerHTML = `<form method="dialog" class="auth-dialog">
      <h2>${t('Dviejų žingsnių prisijungimas')}</h2>
      <input type="text" name="username" autocomplete="username" value="${esc(user.email)}" hidden />
      ${on
        ? `<p class="small">${t('Įjungtas: prisijungiant reikia slaptažodžio ir kodo iš programėlės.')}</p>
           <label class="row">${t('Slaptažodis')} <input name="password" type="password" autocomplete="current-password" required /></label>
           <label class="row">${t('Kodas')} <input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" required /></label>`
        : `<p class="small">${t('Prisijungiant reikės ne tik slaptažodžio, bet ir 6 skaitmenų kodo iš telefono programėlės (Google Authenticator, Microsoft Authenticator ir kt.). Net nutekėjus slaptažodžiui, be telefono prisijungti nepavyks.')}</p>
           <div data-step="1"><label class="row">${t('Slaptažodis')} <input name="password" type="password" autocomplete="current-password" required /></label></div>
           <div data-step="2" hidden>
             <p class="small">${t('1. Programėlėje pridėkite paskyrą nuskenavę QR kodą (arba įveskite raktą ranka).')}</p>
             <div class="mfa-qr" style="background:#fff;padding:8px;width:max-content;margin:6px auto"></div>
             <p class="small muted" style="text-align:center;word-break:break-all"><code data-secret></code></p>
             <p class="small">${t('2. Įveskite programėlės rodomą kodą.')}</p>
             <label class="row">${t('Kodas')} <input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" /></label>
           </div>`}
      <div class="auth-err" hidden></div>
      <menu><button class="btn btn-ghost" type="button" data-cancel>${t('Atšaukti')}</button><button class="btn btn-primary" value="ok">${on ? t('Išjungti') : t('Toliau')}</button></menu>
    </form>`;
  document.body.append(d);
  const f = d.querySelector('form');
  const err = d.querySelector('.auth-err');
  let step = 1;
  d.querySelector('[data-cancel]').addEventListener('click', () => d.close());
  f.addEventListener('submit', async (e) => {
    if (e.submitter?.value !== 'ok') return;
    e.preventDefault();
    err.hidden = true;
    try {
      if (on) {
        const u = await api('me/mfa/disable', { method: 'POST', body: { password: f.password.value, code: f.code.value } });
        onChange?.(u);
        d.close();
        toast(t('Dviejų žingsnių prisijungimas išjungtas'), 'info');
      } else if (step === 1) {
        const r = await api('me/mfa/setup', { method: 'POST', body: { password: f.password.value } });
        const { default: qrcode } = await import('qrcode-generator');
        const qr = qrcode(0, 'M');
        qr.addData(r.uri);
        qr.make();
        d.querySelector('.mfa-qr').innerHTML = qr.createSvgTag({ cellSize: 5, margin: 2 });
        d.querySelector('[data-secret]').textContent = r.secret.replace(/(.{4})/g, '$1 ').trim();
        d.querySelector('[data-step="1"]').hidden = true;
        d.querySelector('[data-step="2"]').hidden = false;
        f.querySelector('[value=ok]').textContent = t('Įjungti');
        step = 2;
        f.code.focus();
      } else {
        const u = await api('me/mfa/enable', { method: 'POST', body: { code: f.code.value } });
        onChange?.(u);
        d.close();
        toast(t('Dviejų žingsnių prisijungimas įjungtas. Kitose naršyklėse prisijunkite iš naujo.'), 'success', 8000);
      }
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    }
  });
  d.addEventListener('close', () => d.remove());
  d.showModal();
}

const AUDIT_LABELS = {
  login: 'prisijungė', login_fail: 'nepavyko prisijungti', login_fail_mfa: 'neteisingas prisijungimo kodas', password_change: 'pakeitė slaptažodį',
  password_forgot: 'slaptažodžio priminimas', invite_accepted: 'priėmė kvietimą', mfa_enable: 'įjungė dviejų žingsnių prisijungimą',
  mfa_disable: 'išjungė dviejų žingsnių prisijungimą', mfa_reset: 'dviejų žingsnių prisijungimas išjungtas serveryje', user_create: 'sukūrė paskyrą', user_update: 'pakeitė paskyrą',
  user_invite: 'išsiuntė kvietimą', user_delete: 'ištrynė paskyrą', item_create: 'sukūrė įrašą', item_update: 'pakeitė įrašą', item_delete: 'ištrynė įrašą',
  file_upload: 'įkėlė failą', file_delete: 'ištrynė failą', file_get: 'atsisiuntė / peržiūrėjo failą', admin_download: 'atsisiuntė serverio rezultatą',
  docks_save: 'pakeitė DBOX zoną', order_create: 'sukūrė užsakymą', order_update: 'pakeitė užsakymą', order_delete: 'ištrynė užsakymą', admin_invite: 'administratoriaus kvietimas (serveryje)',
};

/** Veiksmų žurnalas (administratoriui): kas, kada, iš kur ir ką darė; atsisiuntimas CSV. */
export async function auditDialog(toast) {
  let rows;
  try {
    rows = await api('audit?limit=1000');
  } catch (ex) {
    return toast(ex.message, 'error');
  }
  const d = document.createElement('dialog');
  d.className = 'dialog wide';
  const when = (s) => new Date(s * 1000).toLocaleString();
  const label = (a) => t(AUDIT_LABELS[a] || a);
  d.innerHTML = `<form method="dialog" class="auth-dialog">
      <h2>${t('Veiksmų žurnalas')}</h2>
      <div class="row" style="gap:6px;display:flex"><input type="search" data-q placeholder="${esc(t('Ieškoti (vartotojas, veiksmas, failas, IP)'))}" style="flex:1" /><button class="btn btn-outline btn-sm" type="button" data-csv>${t('Atsisiųsti CSV')}</button></div>
      <div style="max-height:60vh;overflow:auto;margin-top:8px"><table class="small" style="width:100%;border-collapse:collapse"><thead><tr style="text-align:left"><th>${t('Laikas')}</th><th>${t('Vartotojas')}</th><th>${t('Veiksmas')}</th><th>${t('Detalės')}</th><th>IP</th></tr></thead><tbody></tbody></table></div>
      <p class="small muted">${t('Rodoma iki 1000 naujausių įrašų. Senesni – serveryje: docker compose exec portal python app.py audit 365 > zurnalas.csv')}</p>
      <menu><button class="btn btn-primary" value="ok">${t('Uždaryti')}</button></menu>
    </form>`;
  document.body.append(d);
  const tb = d.querySelector('tbody');
  const render = () => {
    const q = d.querySelector('[data-q]').value.trim().toLowerCase();
    tb.innerHTML = rows
      .filter((r) => !q || [r.email, r.action, label(r.action), r.detail, r.ip].some((v) => String(v || '').toLowerCase().includes(q)))
      .map((r) => `<tr style="border-top:1px solid var(--border, #333)"><td style="white-space:nowrap">${esc(when(r.at))}</td><td>${esc(r.email || (r.ip === 'cli' ? t('serveris') : '–'))}</td><td>${esc(label(r.action))}</td><td style="word-break:break-all">${esc(r.detail || '')}</td><td>${esc(r.ip || '')}</td></tr>`)
      .join('');
  };
  d.querySelector('[data-q]').addEventListener('input', render);
  d.querySelector('[data-csv]').addEventListener('click', () => {
    const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const csv = [['laikas', 'vartotojas', 'veiksmas', 'detales', 'ip'].join(','), ...rows.map((r) => [when(r.at), r.email || '', label(r.action), r.detail || '', r.ip || ''].map(q).join(','))].join('\r\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['\ufeff' + csv], { type: 'text/csv' }));
    a.download = `veiksmu-zurnalas-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  render();
  d.addEventListener('close', () => d.remove());
  d.showModal();
}

export async function logout() {
  await api('auth/logout', { method: 'POST' }).catch(() => {});
  location.replace(location.pathname);
}
