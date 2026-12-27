/* TarelGo AIA — minimal client helpers. HTMX does the heavy lifting. */

// v0.4.0: live server clock in the sidebar. The server renders its own UTC
// time (the very clock all logs/journals/runs are stamped with) and the page
// ticks it forward every second — no client timezone confusion.
(function () {
  var el = document.getElementById('srv-clock');
  if (!el) return;
  var t0 = parseInt(el.dataset.epoch, 10);
  if (!t0) return;
  function two(n) { return (n < 10 ? '0' : '') + n; }
  function render(sec) {
    var d = new Date(sec * 1000);
    el.textContent = d.getUTCFullYear() + '-' + two(d.getUTCMonth() + 1) + '-' +
      two(d.getUTCDate()) + ' ' + two(d.getUTCHours()) + ':' +
      two(d.getUTCMinutes()) + ':' + two(d.getUTCSeconds()) + ' UTC';
  }
  var base = Math.floor(Date.now() / 1000);
  render(t0);
  setInterval(function () { render(t0 + Math.floor(Date.now() / 1000) - base); }, 1000);
})();

// v0.4.0: bulk selection. The bulk form sits outside the table (HTML
// forbids nested forms); row checkboxes join it via the form="id" attribute.
// app.js drives the select-all + counter + confirm on form.bulk-form.
function bulkBoxes(form) {
  return Array.prototype.slice.call(
    document.querySelectorAll('input[type=checkbox][name=sel]'))
    .filter(function (b) { return b.form === form; });
}

document.addEventListener('change', function (ev) {
  var t = ev.target;
  if (!t.matches('input[type=checkbox]')) return;
  var form = (t.form && t.form.classList.contains('bulk-form')) ? t.form
    : (t.closest ? t.closest('form.bulk-form') : null);
  if (!form) return;
  var boxes = bulkBoxes(form);
  if (t.classList.contains('check-all')) {
    boxes.forEach(function (b) { b.checked = t.checked; });
  }
  var n = boxes.filter(function (b) { return b.checked; }).length;
  var all = form.querySelector('.check-all');
  if (all) all.checked = n > 0 && n === boxes.length;
  var count = form.querySelector('.bulk-count');
  if (count) count.textContent = n ? n + ' selected' : 'nothing selected';
  var btn = form.querySelector('.bulk-submit');
  if (btn) {
    btn.disabled = n === 0;
    var label = btn.dataset.label || btn.textContent;
    btn.dataset.label = label;
    btn.textContent = n ? label + ' (' + n + ')' : label;
  }
});

// Guard: the bulk form is only submitted with something selected.
document.addEventListener('submit', function (ev) {
  var form = ev.target;
  if (!form.matches || !form.matches('form.bulk-form')) return;
  var n = bulkBoxes(form).filter(function (b) { return b.checked; }).length;
  if (!n) { ev.preventDefault(); return; }
  if (form.dataset.confirm && !window.confirm(form.dataset.confirm.replace('{n}', n))) {
    ev.preventDefault();
  }
});

// v0.3.4: the admin can switch tooltips off in Settings (kv ui_tooltips).
// Native title attributes cannot be hidden via CSS, so we strip them early.
if (document.body && document.body.dataset.tips === 'off') {
  document.querySelectorAll('[title]').forEach(function (el) {
    el.removeAttribute('title');
  });
  document.querySelectorAll('details.help-card').forEach(function (el) {
    el.style.display = 'none';
  });
}

function toast(message, ok) {
  var el = document.createElement('div');
  el.className = 'flash ' + (ok === false ? 'err' : 'ok');
  el.textContent = message;
  el.style.position = 'fixed';
  el.style.right = '18px';
  el.style.top = '18px';
  el.style.zIndex = '999';
  el.style.maxWidth = '380px';
  document.body.appendChild(el);
  setTimeout(function () { el.remove(); }, 4000);
}

function copyText(text) {
  navigator.clipboard.writeText(text).then(function () {
    toast('Copied to clipboard');
  }).catch(function () {
    toast('Copy failed — select manually', false);
  });
}

function submitSetup(panel) {
  var p1 = document.getElementById('p1').value;
  var p2 = document.getElementById('p2').value;
  var code = document.getElementById('code').value;
  if (!p1 || p1.length < 16) { toast('Passphrase must be at least 16 characters', false); return; }
  if (p1 !== p2) { toast('Passphrases do not match', false); return; }
  if (!/^\d{6}$/.test(code)) { toast('Enter the 6-digit TOTP code', false); return; }
  var f = document.getElementById('setupForm');
  f.passphrase.value = p1;
  f.passphrase2.value = p2;
  f.code.value = code;
  f.submit();
}

document.addEventListener('click', function (ev) {
  var el = ev.target.closest('.copyable');
  if (el) copyText(el.getAttribute('data-copy') || el.textContent);
});

// v1.8.1 — THE WELCOME TOUR: a 4-step first-run wizard (vanilla JS).
// Step 2 is the primary setting: pick a provider (local host or a cloud
// API), TEST it live against POST /welcome/test (FormData + _csrf, nothing
// persisted), then save via the normal CSRF-guarded form POST. The deck of
// steps never blocks navigation — every step can be skipped with the dots.
(function () {
  var wiz = document.getElementById('wizard');
  if (!wiz) return;
  var PANEL = wiz.dataset.panel || '';
  var CSRF = wiz.dataset.csrf || '';
  var start = parseInt(wiz.dataset.start || '1', 10) || 1;
  var currentKind = wiz.dataset.current || '';
  var steps = Array.prototype.slice.call(wiz.querySelectorAll('.wiz-step'));
  var dots = Array.prototype.slice.call(wiz.querySelectorAll('.wiz-dot'));
  var DEFAULT_MODELS = {
    local: 'llama3.1',
    gemini: 'gemini-2.5-flash',
    groq: 'llama-3.3-70b-versatile',
    openrouter: 'google/gemma-4-31b-it:free'
  };
  var kind = '';

  function show(n) {
    steps.forEach(function (s) {
      s.classList.toggle('hidden', s.dataset.step !== String(n));
    });
    dots.forEach(function (d) {
      var v = parseInt(d.dataset.go, 10);
      d.classList.toggle('on', v === n);
      d.classList.toggle('done', v < n);
    });
    try { window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) { window.scrollTo(0, 0); }
  }

  function pickKind(k) {
    kind = k;
    wiz.querySelectorAll('.prov-card').forEach(function (c) {
      c.classList.toggle('on', c.dataset.kind === k);
    });
    var form = document.getElementById('prov-form');
    if (form) form.classList.remove('hidden');
    var baseRow = document.getElementById('pf-base');
    var keyRow = document.getElementById('pf-key');
    var baseIn = document.getElementById('pf-base-in');
    var modelIn = document.getElementById('pf-model-in');
    var hint = document.getElementById('pf-model-hint');
    if (baseRow && baseIn) {
      baseRow.classList.remove('hidden');
      baseIn.placeholder = k === 'local' ? 'http://127.0.0.1:11434' : 'optional — custom https endpoint';
    }
    if (keyRow) keyRow.classList.toggle('hidden', k === 'local');
    if (modelIn) {
      if (!modelIn.value || Object.values(DEFAULT_MODELS).indexOf(modelIn.value) >= 0) {
        modelIn.value = DEFAULT_MODELS[k] || '';
      }
      if (hint) hint.textContent = k === 'openrouter'
        ? ' — e.g. google/gemma-4-31b-it:free (a :free model costs nothing)'
        : ' — the model id the provider receives';
    }
    setLamp('idle', 'test with the values above');
  }

  function setLamp(state, text) {
    var lamp = document.getElementById('wiz-lamp');
    if (!lamp) return;
    if (state) lamp.dataset.state = state;
    var t = lamp.querySelector('.lamp-preview-txt');
    if (t && typeof text === 'string') t.textContent = text;
  }

  function testProvider(btn) {
    if (!kind) { toast('Pick a provider first', false); return; }
    setLamp('busy', 'probing ' + kind + '…');
    if (btn) btn.disabled = true;
    var fd = new FormData();
    fd.append('_csrf', CSRF);
    fd.append('kind', kind);
    var model = document.getElementById('pf-model-in');
    var key = document.getElementById('pf-key-in');
    var base = document.getElementById('pf-base-in');
    if (model) fd.append('model', model.value);
    if (key && kind !== 'local') fd.append('key', key.value);
    if (base) fd.append('base', base.value);
    fetch(PANEL + '/welcome/test', { method: 'POST', body: fd, credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.ok) {
          var left = d.balance && typeof d.balance.remaining === 'number'
            ? ' · ' + d.balance.remaining.toFixed(2) + ' ' + (d.balance.unit || '') + ' left' : '';
          setLamp('ok', 'OK · ' + d.latency_ms + 'ms' + left + ' — ' + (d.detail || 'the pride can think'));
        } else {
          setLamp('err', (d.status || 'down') + ' — ' + (d.detail || 'no answer'));
        }
      })
      .catch(function () { setLamp('err', 'network error — is the kernel up?'); })
      .finally(function () { if (btn) btn.disabled = false; });
  }

  function saveProvider() {
    if (!kind) { toast('Pick a provider first', false); return; }
    var key = document.getElementById('pf-key-in');
    var base = document.getElementById('pf-base-in');
    if (kind !== 'local' && key && !key.value.trim()) {
      toast('An API key is required for ' + kind, false);
      return;
    }
    if (kind === 'local' && base && !base.value.trim()) {
      toast('A base URL is required for a local host', false);
      return;
    }
    var f = document.getElementById('wiz-save');
    if (!f) return;
    f.kind.value = kind;
    var model = document.getElementById('pf-model-in');
    f.model.value = model ? model.value : '';
    f.key.value = (kind !== 'local' && key) ? key.value : '';
    f.base.value = base ? base.value : '';
    f.submit();
  }

  document.addEventListener('click', function (ev) {
    var el = ev.target.closest('[data-go], .prov-card, #pf-test, #wiz-save-btn');
    if (!el) return;
    if (el.classList.contains('prov-card')) { pickKind(el.dataset.kind); return; }
    if (el.id === 'pf-test') { testProvider(el); return; }
    if (el.id === 'wiz-save-btn') { saveProvider(); return; }
    var n = parseInt(el.dataset.go, 10);
    if (n) show(n);
  });

  // entry: preselect the provider that already heads the chain (if any),
  // open the requested (or first) step.
  if (currentKind && wiz.querySelector('.prov-card[data-kind="' + currentKind + '"]')) {
    pickKind(currentKind);
  }
  show(start);
})();
