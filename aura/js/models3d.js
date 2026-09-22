/* AURA 3D Models — search/create + three.js viewer.
   Talks to the backend only through localActions.model3d* (same gated
   transport as every other AURA action). three.js + GLTFLoader are the
   vendored offline copies, loaded lazily on first view.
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
  t._h = setTimeout(function () { t.classList.add('hidden'); }, 3600);
}

function actions() {
  return localActions;
}

function withTimeout(promise, ms, label) {
  var timer = null;
  var gate = new Promise(function (_, reject) {
    timer = setTimeout(function () { reject(new Error(label + " timed out")); }, ms);
  });
  return Promise.race([promise, gate]).then(function (v) {
    clearTimeout(timer); return v;
  }, function (e) { clearTimeout(timer); throw e; });
}

function fmtBytes(n) {
  n = Number(n) || 0;
  if (n < 1024) return n + ' B';
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1048576).toFixed(1) + ' MB';
}

function fmtDate(ts) {
  try { return new Date(ts * 1000).toLocaleString(); }
  catch (e) { return ''; }
}

/* ── providers + create + library search ─────────────────────────── */

function renderProviders(caps) {
  var host = document.getElementById('providers');
  var p = (caps && caps.providers) || {};
  function chip(id, extra) {
    var v = p[id] || {};
    var state = v.needsKey ? (v.configured ? 'key ✓' : 'needs key')
      : (id === 'ollama' ? (v.running ? 'running' : 'down') : 'ready');
    var cls = (v.needsKey && !v.configured) || (id === 'ollama' && !v.running) ? 'chip warn' : 'chip ok';
    return '<span class="' + cls + '" title="' + esc(v.label || id) + '">' + esc(id) + ' · ' + esc(state + (extra || '')) + '</span>';
  }
  host.innerHTML = chip('sketchfab') + chip('khronos', p.khronos && p.khronos.models ? ' · ' + p.khronos.models : '')
    + chip('meshy') + chip('ollama') + '<span class="chip">timeout ' + esc(caps.timeoutSec || 600) + 's</span>';
}

function setBusy(busy, note) {
  document.getElementById('go').disabled = !!busy;
  document.getElementById('find').disabled = !!busy;
  document.getElementById('progress').textContent = busy ? (note || 'Working…') : '';
}

function doCreate() {
  var q = document.getElementById('q').value.trim();
  if (!q) { toast('Describe the model first.'); return; }
  var prefer = document.getElementById('prefer').value || null;
  setBusy(true, 'Searching libraries, may AI-build — this can take minutes for fresh generations…');
  actions().model3dCreate(q, prefer).then(function (res) {
    setBusy(false);
    if (!res || res.ok !== true) {
      document.getElementById('results').innerHTML =
        '<p class="muted">Build failed: ' + esc((res && res.message) || 'unknown error') + '</p>';
      return;
    }
    toast('Built "' + (res.model.name || 'model') + '" via ' + res.model.provider);
    loadModels();
    openViewer(res.model.id);
  }).catch(function (e) {
    setBusy(false);
    toast('Build failed: ' + e.message);
  });
}

function doSearch() {
  var q = document.getElementById('q').value.trim();
  if (!q) { toast('Describe the model first.'); return; }
  setBusy(true, 'Searching libraries…');
  actions().model3dSearch(q).then(function (res) {
    setBusy(false);
    var host = document.getElementById('results');
    if (!res || res.ok !== true) {
      host.innerHTML = '<p class="muted">Search failed: ' + esc((res && res.message) || '?') + '</p>';
      return;
    }
    var list = res.results || [];
    if (!list.length) {
      host.innerHTML = '<p class="muted">No library matches. Press <b>Build model</b> to AI-generate or sketch it instead.</p>';
      return;
    }
    host.innerHTML = '';
    list.forEach(function (r) {
      var card = document.createElement('div');
      card.className = 'card';
      card.innerHTML = '<h3>' + esc(r.name) + '</h3>'
        + '<p class="desc"><span class="tag">' + esc(r.provider) + '</span> '
        + esc(r.author || r.detail || '') + '</p>'
        + '<button class="btn small fetch">Fetch this one</button>';
      card.querySelector('.fetch').addEventListener('click', function () {
        setBusy(true, 'Fetching "' + r.name + '"…');
        actions().model3dFetch(r.provider, r.id).then(function (fr) {
          setBusy(false);
          if (!fr || fr.ok !== true) { toast('Fetch failed: ' + ((fr && fr.message) || '?')); return; }
          toast('Fetched "' + (fr.model.name || 'model') + '"');
          loadModels();
          openViewer(fr.model.id);
        }).catch(function (e) { setBusy(false); toast('Fetch failed: ' + e.message); });
      });
      host.appendChild(card);
    });
  }).catch(function (e) { setBusy(false); toast('Search failed: ' + e.message); });
}

/* ── my models ───────────────────────────────────────────────────── */

function renderModels(list) {
  var host = document.getElementById('models');
  document.getElementById('count').textContent = list.length ? '(' + list.length + ')' : '';
  if (!list.length) {
    host.innerHTML = '<p class="muted">No models yet — build one above, or say "create a 3D model of…".</p>';
    return;
  }
  host.innerHTML = '';
  list.forEach(function (m) {
    var card = document.createElement('div');
    card.className = 'card';
    var at = m.attribution || {};
    card.innerHTML = '<h3>' + esc(m.name) + '</h3>'
      + '<p class="desc"><span class="tag">' + esc(m.provider) + '</span> '
      + esc(at.author ? 'by ' + at.author : (m.source || '')) + '</p>'
      + '<p class="meta">' + esc(fmtBytes(m.bytes)) + ' · ' + esc(fmtDate(m.created_at)) + '</p>'
      + '<div class="row"><button class="btn small view">View</button>'
      + '<button class="btn small danger">Delete</button></div>';
    card.querySelector('.view').addEventListener('click', function () { openViewer(m.id); });
    card.querySelector('.danger').addEventListener('click', function () {
      if (!window.confirm('Delete "' + m.name + '"?')) return;
      actions().model3dDelete(m.id).then(function (res) {
        if (!res || res.ok !== true) { toast('Delete failed.'); return; }
        if (currentId === m.id) closeViewer();
        loadModels();
      }).catch(function (e) { toast('Delete failed: ' + e.message); });
    });
    host.appendChild(card);
  });
}

function loadModels() {
  actions().model3dList().then(function (res) {
    if (!res || res.ok !== true) {
      document.getElementById('models').innerHTML =
        '<p class="muted">List unavailable: ' + esc((res && res.message) || 'pipeline off?') + '</p>';
      return;
    }
    renderModels(res.models || []);
  }).catch(function (e) {
    document.getElementById('models').innerHTML =
      '<p class="muted">List unavailable: ' + esc(e.message) + '</p>';
  });
}

/* ── viewer (lazy three.js, manual orbit) ──────────────────────────── */

var THREE = null, GLTFLoader = null;
var renderer = null, scene = null, camera = null, root = null, mixer = null;
var orbit = { theta: 0.7, phi: 1.05, dist: 6, auto: true };
var target = null, currentId = null, clockT = 0;

async function ensure3D() {
  if (!THREE) THREE = await import('../vendor/three.module.js');
  if (!GLTFLoader) {
    var mod = await import('../vendor/loaders/GLTFLoader.js');
    GLTFLoader = mod.GLTFLoader;
  }
}

function orbitPos() {
  var sp = Math.sin(orbit.phi), t = target || new THREE.Vector3();
  return new THREE.Vector3(
    t.x + orbit.dist * sp * Math.sin(orbit.theta),
    t.y + orbit.dist * Math.cos(orbit.phi),
    t.z + orbit.dist * sp * Math.cos(orbit.theta));
}

function frameObject(obj) {
  var box = new THREE.Box3().setFromObject(obj);
  var size = box.getSize(new THREE.Vector3()).length();
  var center = box.getCenter(new THREE.Vector3());
  target = center;
  orbit.dist = Math.max(size * 1.9, 0.5);
  orbit.theta = 0.7; orbit.phi = 1.05;
}

function disposeRoot() {
  if (!root) return;
  scene.remove(root);
  root.traverse(function (o) {
    if (o.geometry) o.geometry.dispose();
    if (o.material) {
      var mats = Array.isArray(o.material) ? o.material : [o.material];
      mats.forEach(function (m) {
        Object.keys(m).forEach(function (k) {
          if (m[k] && m[k].isTexture) m[k].dispose();
        });
        m.dispose();
      });
    }
  });
  root = null; mixer = null;
}

function initGL() {
  var vp = document.getElementById('viewport');
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  vp.appendChild(renderer.domElement);
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(45, 1, 0.01, 1000);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x223355, 1.1));
  var k = new THREE.DirectionalLight(0xffffff, 2.2);
  k.position.set(4, 6, 3);
  scene.add(k);
  var f = new THREE.DirectionalLight(0x88aaff, 0.8);
  f.position.set(-5, 2, -4);
  scene.add(f);
  var grid = new THREE.GridHelper(10, 10, 0x2a3560, 0x1a2340);
  scene.add(grid);
  function resize() {
    var w = vp.clientWidth || 640, h = vp.clientHeight || 440;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  window.addEventListener('resize', resize);
  resize();
  var drag = null;
  renderer.domElement.style.touchAction = 'none';
  renderer.domElement.addEventListener('pointerdown', function (e) {
    drag = { x: e.clientX, y: e.clientY };
    renderer.domElement.setPointerCapture(e.pointerId);
  });
  renderer.domElement.addEventListener('pointermove', function (e) {
    if (!drag) return;
    orbit.theta -= (e.clientX - drag.x) * 0.008;
    orbit.phi = Math.max(0.15, Math.min(Math.PI - 0.15, orbit.phi - (e.clientY - drag.y) * 0.008));
    drag = { x: e.clientX, y: e.clientY };
  });
  renderer.domElement.addEventListener('pointerup', function () { drag = null; });
  renderer.domElement.addEventListener('wheel', function (e) {
    e.preventDefault();
    orbit.dist = Math.max(0.3, Math.min(200, orbit.dist * Math.pow(1.0015, e.deltaY)));
  }, { passive: false });
  var last = performance.now();
  renderer.setAnimationLoop(function (now) {
    var dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    clockT += dt;
    if (orbit.auto) orbit.theta += dt * 0.45;
    if (mixer) mixer.update(dt);
    camera.position.copy(orbitPos());
    camera.lookAt(target || new THREE.Vector3());
    renderer.render(scene, camera);
  });
}

function setStatus(t) {
  document.getElementById('v-status').textContent = t;
}

function renderInfo(m) {
  var at = m.attribution || {};
  var rows = [
    ['Source', esc(m.source || '') + ' · ' + esc(m.provider || '')],
    ['Entry', esc(m.entry || '') + ' (' + (m.files || []).length + ' files, ' + esc(fmtBytes(m.bytes)) + ')'],
    ['Made', esc(fmtDate(m.created_at))],
  ];
  if (at.author) rows.push(['Author', esc(at.author) + (at.authorUrl ? ' (<a href="' + esc(at.authorUrl) + '" target="_blank" rel="noopener">profile</a>)' : '')]);
  if (at.license) rows.push(['License', esc(at.license) + (at.licenseUrl ? ' (<a href="' + esc(at.licenseUrl) + '" target="_blank" rel="noopener">terms</a>)' : '')]);
  if (at.url || at.viewerUrl) rows.push(['Origin', '<a href="' + esc(at.url || at.viewerUrl) + '" target="_blank" rel="noopener">' + esc(at.url || at.viewerUrl) + '</a>']);
  var steps = (m.steps || []).map(function (s) {
    return '<div>• ' + (s.ok ? '✓' : '✗') + ' <b>' + esc(s.source) + '</b> — ' + esc(s.detail) + '</div>';
  }).join('');
  document.getElementById('v-info').innerHTML =
    rows.map(function (r) { return '<div><b>' + r[0] + ':</b> ' + r[1] + '</div>'; }).join('')
    + (steps ? '<details><summary>How this was built</summary>' + steps + '</details>' : '');
}

function openViewer(id) {
  document.getElementById('viewer-sec').classList.remove('hidden');
  document.getElementById('viewer-sec').scrollIntoView({ behavior: 'smooth', block: 'start' });
  setStatus('Loading model…');
  actions().model3dGet(id).then(async function (res) {
    if (!res || res.ok !== true) { setStatus('Model unavailable.'); return; }
    var m = res.model;
    currentId = m.id;
    document.getElementById('v-name').textContent = '— ' + (m.name || '');
    renderInfo(m);
    try {
      await ensure3D();
    } catch (e) {
      setStatus('3D engine unavailable: ' + e.message);
      return;
    }
    if (!renderer) initGL();
    setStatus('Loading mesh…');
    disposeRoot();
    new GLTFLoader().load(m.viewUrl, function (gltf) {
      root = gltf.scene || gltf.scenes[0];
      scene.add(root);
      frameObject(root);
      if (gltf.animations && gltf.animations.length && THREE.AnimationMixer) {
        mixer = new THREE.AnimationMixer(root);
        gltf.animations.forEach(function (clip) { mixer.clipAction(clip).play(); });
      }
      setStatus('Drag to orbit · scroll to zoom' + (mixer ? ' · animated ✓' : ''));
    }, function (ev) {
      if (ev.total) setStatus('Loading mesh… ' + Math.round(ev.loaded / ev.total * 100) + '%');
    }, function (err) {
      setStatus('Could not render this file: ' + (err && err.message ? err.message : 'parse error'));
    });
  }).catch(function (e) { setStatus('Model unavailable: ' + e.message); });
}

function closeViewer() {
  currentId = null;
  document.getElementById('viewer-sec').classList.add('hidden');
  if (scene) disposeRoot();
}

/* ── boot ──────────────────────────────────────────────────────────── */

async function boot() {
  try {
    await withTimeout(actions().init(), 10000, 'Action bridge');
  } catch (e) {
    var msg = 'Studio unavailable: ' + e.message + ' \u2014 is serve.py running with --allow-actions?';
    document.getElementById('providers').innerHTML = '<span class="muted">' + esc(msg) + '</span>';
    document.getElementById('models').innerHTML = '<p class="muted">' + esc(msg) + '</p>';
    return;
  }
  document.getElementById('go').addEventListener('click', doCreate);
  document.getElementById('find').addEventListener('click', doSearch);
  document.getElementById('q').addEventListener('keydown', function (e) {
    if (e.key === 'Enter') doCreate();
  });
  document.getElementById('v-spin').addEventListener('click', function () {
    orbit.auto = !orbit.auto;
    this.textContent = '⟳ auto-spin: ' + (orbit.auto ? 'on' : 'off');
  });
  document.getElementById('v-reset').addEventListener('click', function () {
    if (root) frameObject(root);
  });
  document.querySelectorAll('[data-key]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var prov = btn.getAttribute('data-key');
      var input = document.getElementById('key-' + prov);
      var key = (input.value || '').trim();
      if (!key) { toast('Paste a key first.'); return; }
      actions().model3dSetKey(prov, key).then(function (res) {
        if (!res || res.ok !== true) { toast('Key save failed: ' + ((res && res.message) || '?')); return; }
        input.value = '';
        toast(prov + ' key saved to the vault.');
        refreshCaps();
      }).catch(function (e) { toast('Key save failed: ' + e.message); });
    });
  });
  refreshCaps();
  loadModels();
  var m = new URLSearchParams(window.location.search).get('m');
  if (m) openViewer(m);
}

function refreshCaps() {
  actions().model3dCapabilities().then(function (res) {
    if (!res || res.ok !== true) {
      document.getElementById('providers').innerHTML =
        '<span class="muted">Providers unavailable: ' + esc((res && res.message) || 'pipeline off?') + '</span>';
      return;
    }
    renderProviders(res);
  }).catch(function () {
    document.getElementById('providers').innerHTML = '<span class="muted">Providers unavailable.</span>';
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', boot);
} else {
  boot();
}
