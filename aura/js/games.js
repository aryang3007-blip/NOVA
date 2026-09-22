/* AURA Game Studio — gallery frontend. Talks to the backend only through
   localActions.game* (same gated transport as every other AURA action).
   Standalone page: imports + inits the client itself. */
import { localActions } from './actions/local-actions.js';

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function toast(msg) {
  var t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(t._h);
  t._h = setTimeout(function () { t.classList.add('hidden'); }, 3200);
}

function actions() {
  return localActions;
}

function paramField(spec) {
  var id = 'p-' + spec.name;
  var html = '<label class="fld"><span>' + esc(spec.label || spec.name) + '</span>';
  if (spec.type === 'enum' && Array.isArray(spec.options)) {
    html += '<select id="' + id + '" data-param="' + esc(spec.name) + '">';
    spec.options.forEach(function (o) {
      var sel = o === spec.default ? ' selected' : '';
      html += '<option value="' + esc(o) + '"' + sel + '>' + esc(o) + '</option>';
    });
    html += '</select>';
  } else if (spec.type === 'int') {
    html += '<input id="' + id + '" data-param="' + esc(spec.name) + '" type="number"'
      + ' min="' + spec.min + '" max="' + spec.max + '" value="' + spec.default + '">';
  } else {
    html += '<input id="' + id + '" data-param="' + esc(spec.name) + '" type="text"'
      + ' maxlength="' + (spec.maxlen || 60) + '" value="' + esc(spec.default || '') + '">';
  }
  return html + '</label>';
}

function renderTemplates(list) {
  var host = document.getElementById('templates');
  if (!list.length) {
    host.innerHTML = '<p class="muted">No templates available.</p>';
    return;
  }
  host.innerHTML = '';
  list.forEach(function (t) {
    var card = document.createElement('div');
    card.className = 'card';
    var form = t.params.map(paramField).join('');
    card.innerHTML = '<h3>' + esc(t.name) + '</h3><p class="desc">' + esc(t.desc) + '</p>'
      + '<div class="form">' + form + '</div>'
      + '<button class="btn create">Create game</button>';
    card.querySelector('.create').addEventListener('click', function () {
      createGame(t, card);
    });
    host.appendChild(card);
  });
}

function createGame(t, card) {
  var params = {};
  card.querySelectorAll('[data-param]').forEach(function (el) {
    var v = el.value;
    params[el.getAttribute('data-param')] = el.type === 'number' ? Number(v) : v;
  });
  actions().gameCreate(t.id, params).then(function (res) {
    if (!res || res.ok !== true) {
      toast('Could not create game: ' + ((res && res.message) || 'unknown error'));
      return;
    }
    toast('Created "' + (res.game.title || t.name) + '"');
    loadGames();
    openPreview(res.game);
  }).catch(function (e) {
    toast('Could not create game: ' + e.message);
  });
}

function fmtDate(ts) {
  try {
    return new Date(ts * 1000).toLocaleString();
  } catch (e) { return ''; }
}

function renderGames(list) {
  var host = document.getElementById('games');
  document.getElementById('count').textContent = list.length ? '(' + list.length + ')' : '';
  if (!list.length) {
    host.innerHTML = '<p class="muted">No games yet — create one above.</p>';
    return;
  }
  host.innerHTML = '';
  list.forEach(function (g) {
    var card = document.createElement('div');
    card.className = 'card game';
    card.innerHTML = '<h3>' + esc(g.title) + '</h3>'
      + '<p class="desc"><span class="tag">' + esc(g.template) + '</span>'
      + ' <span class="tag">' + esc(g.theme) + '</span></p>'
      + '<p class="meta">' + esc(fmtDate(g.created_at)) + '</p>'
      + '<div class="row">'
      + '<button class="btn small preview">Preview</button>'
      + '<a class="btn small ghost" href="' + esc(g.playUrl) + '" target="_blank" rel="noopener">Play ↗</a>'
      + '<button class="btn small danger">Delete</button>'
      + '</div>';
    card.querySelector('.preview').addEventListener('click', function () { openPreview(g); });
    card.querySelector('.danger').addEventListener('click', function () {
      if (!window.confirm('Delete "' + g.title + '"?')) return;
      actions().gameDelete(g.id).then(function (res) {
        if (!res || res.ok !== true) {
          toast('Delete failed: ' + ((res && res.message) || 'unknown error'));
          return;
        }
        loadGames();
      }).catch(function (e) { toast('Delete failed: ' + e.message); });
    });
    host.appendChild(card);
  });
}

function openPreview(g) {
  document.getElementById('preview-title').textContent = g.title || 'Preview';
  var frame = document.getElementById('preview-frame');
  frame.removeAttribute('src');
  frame.setAttribute('src', g.previewUrl);
  document.getElementById('preview-play').setAttribute('href', g.playUrl);
  document.getElementById('preview-modal').classList.remove('hidden');
}

function closePreview() {
  document.getElementById('preview-modal').classList.add('hidden');
  document.getElementById('preview-frame').removeAttribute('src');
}

function loadGames() {
  actions().gameList().then(function (res) {
    if (!res || res.ok !== true) {
      document.getElementById('games').innerHTML =
        '<p class="muted">Game list unavailable: ' + esc((res && res.message) || 'pipeline off?') + '</p>';
      return;
    }
    renderGames(res.games || []);
  }).catch(function (e) {
    document.getElementById('games').innerHTML =
      '<p class="muted">Game list unavailable: ' + esc(e.message) + '</p>';
  });
}

async function boot() {
  await actions().init();
  document.getElementById('preview-close').addEventListener('click', closePreview);
  document.getElementById('preview-modal').addEventListener('click', function (e) {
    if (e.target.id === 'preview-modal') closePreview();
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') closePreview();
  });
  actions().gameCapabilities().then(function (res) {
    if (!res || res.ok !== true) {
      document.getElementById('templates').innerHTML =
        '<p class="muted">Studio unavailable: ' + esc((res && res.message) || 'pipeline off?') + '</p>';
      return;
    }
    renderTemplates(res.templates || []);
  }).catch(function (e) {
    document.getElementById('templates').innerHTML =
      '<p class="muted">Studio unavailable: ' + esc(e.message) + '</p>';
  });
  loadGames();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', boot);
} else {
  boot();
}
