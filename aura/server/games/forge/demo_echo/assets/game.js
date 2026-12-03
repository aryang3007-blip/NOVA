/* ECHO — first-person time-loop puzzle (demo project for NOVA Game Forge).
   Vanilla JS, no dependencies, no network. WASD + mouse + Space + E + R. */
(function () {
  "use strict";

  var MAP = [
    "################",
    "#..............#",
    "#..p...........#",
    "#..............#",
    "#....######....#",
    "#....#....#....#",
    "#....#.E..#....#",
    "#....#....#....#",
    "#....###D##....#",
    "#..............#",
    "#.........p....#",
    "#..............#",
    "#....S.........#",
    "#..............#",
    "################",
    "################"
  ];

  var W = MAP[0].length, H = MAP.length;
  var CELL = { WALL: "#", DOOR: "D", EXIT: "E", PLATE: "p", SPAWN: "S" };

  var canvas = document.getElementById("view");
  var ctx = canvas.getContext("2d");
  var hud = {
    plates: document.getElementById("plates"),
    resets: document.getElementById("resets"),
    objective: document.getElementById("hud-objective")
  };
  var banner = document.getElementById("banner");
  var lockOverlay = document.getElementById("lock");
  var doneOverlay = document.getElementById("done");
  var doneStats = document.getElementById("done-stats");

  function cellAt(x, z) {
    if (x < 0 || z < 0 || x >= W || z >= H) return "#";
    return MAP[Math.floor(z)].charAt(Math.floor(x));
  }
  function isWall(x, z) {
    var c = cellAt(x, z);
    return c === "#" || (c === "D" && !door.open);
  }

  var SPAWN = { x: 5.5, z: 12.5 };
  var PLATES = [];
  for (var z = 0; z < H; z++) {
    for (var x = 0; x < W; x++) {
      if (MAP[z].charAt(x) === "p") {
        PLATES.push({ x: x + 0.5, z: z + 0.5, pressed: false, glow: 0 });
      }
    }
  }
  var door = { open: false, x: 0, z: 0 };
  for (z = 0; z < H; z++) {
    for (x = 0; x < W; x++) {
      if (MAP[z].charAt(x) === "D") { door.x = x + 0.5; door.z = z + 0.5; }
    }
  }

  var state = {
    running: false, locked: false, won: false,
    resets: 0, started: 0, elapsed: 0,
    lastNotice: 0, notice: ""
  };

  var player = {
    x: SPAWN.x, z: SPAWN.z, dir: -Math.PI / 2,
    bob: 0, jump: 0, speed: 2.6, turnLock: 0
  };

  var echoes = [];          // [{samples:[{t,x,z,a}], length, tint}]
  var recording = [];       // current attempt samples
  var recStart = 0;
  var MAX_ECHOES = 4;

  /* ── audio: procedural, never a downloaded asset ─────────────────── */
  var audio = null;
  function beep(freq, dur, gain, type) {
    try {
      if (!audio) audio = new (window.AudioContext || window.webkitAudioContext)();
      var osc = audio.createOscillator(), g = audio.createGain();
      osc.type = type || "sine";
      osc.frequency.value = freq;
      g.gain.value = gain || 0.04;
      osc.connect(g); g.connect(audio.destination);
      var t = audio.currentTime;
      g.gain.setValueAtTime(g.gain.value, t);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      osc.start(t); osc.stop(t + dur);
    } catch (e) { /* audio is a nicety; the game runs without it */ }
  }

  /* ── timeline ───────────────────────────────────────────────────── */
  function resetRoom() {
    if (state.won) return;
    if (recording.length > 12) {
      echoes.push({
        samples: recording.slice(),
        length: recording[recording.length - 1].t,
        tint: ["#7fd6ff", "#b7a6ff", "#7dffcf", "#ffd083"][echoes.length % 4]
      });
      if (echoes.length > MAX_ECHOES) echoes.shift();
    }
    recording = [];
    recStart = state.elapsed;
    player.x = SPAWN.x; player.z = SPAWN.z; player.dir = -Math.PI / 2;
    player.bob = 0; player.jump = 0;
    state.resets += 1;
    hud.resets.textContent = String(state.resets);
    notice(echoes.length ? "An echo remains." : "The room forgets.");
    beep(190, 0.28, 0.05, "triangle");
  }

  function notice(text) {
    state.notice = text;
    state.lastNotice = state.elapsed;
    banner.textContent = text;
    banner.classList.remove("hidden");
  }

  function echoAt(echo, t) {
    var s = echo.samples;
    if (!s.length) return null;
    if (t >= echo.length) return s[s.length - 1];
    var lo = 0, hi = s.length - 1;
    while (lo < hi) {
      var mid = (lo + hi) >> 1;
      if (s[mid].t < t) lo = mid + 1; else hi = mid;
    }
    return s[lo];
  }

  function updatePlates() {
    var pressedAll = true;
    for (var i = 0; i < PLATES.length; i++) {
      var p = PLATES[i], was = p.pressed, hit = false;
      if (Math.abs(player.x - p.x) < 0.55 && Math.abs(player.z - p.z) < 0.55) hit = true;
      if (!hit) {
        for (var e = 0; e < echoes.length; e++) {
          var at = echoAt(echoes[e], state.elapsed - recStart);
          if (at && Math.abs(at.x - p.x) < 0.55 && Math.abs(at.z - p.z) < 0.55) { hit = true; break; }
        }
      }
      p.pressed = hit;
      p.glow = hit ? 1 : Math.max(0, p.glow - 0.04);
      if (hit !== was) beep(hit ? 640 : 320, 0.14, 0.035, "square");
      if (!hit) pressedAll = false;
    }
    var open = PLATES.length > 0 && pressedAll;
    if (open !== door.open) {
      door.open = open;
      beep(open ? 420 : 220, 0.5, 0.05, "sine");
      notice(open ? "The door exhales open." : "The door closes.");
    }
    hud.plates.textContent = PLATES.filter(function (p) { return p.pressed; }).length +
      " / " + PLATES.length;
  }

  /* ── input ───────────────────────────────────────────────────────── */
  var keys = {};
  document.addEventListener("keydown", function (ev) {
    var k = ev.key.toLowerCase();
    if (["w", "a", "s", "d", " ", "r", "e"].indexOf(k) >= 0) ev.preventDefault();
    if (k === "r") { resetRoom(); return; }
    if (k === "e") { inspect(); return; }
    keys[k] = true;
  });
  document.addEventListener("keyup", function (ev) { keys[ev.key.toLowerCase()] = false; });

  function inspect() {
    var best = null, bestD = 2.2;
    for (var i = 0; i < PLATES.length; i++) {
      var d = Math.hypot(PLATES[i].x - player.x, PLATES[i].z - player.z);
      if (d < bestD) { bestD = d; best = PLATES[i]; }
    }
    if (best) {
      notice(best.pressed ? "The plate sinks under your weight." : "A dormant pressure plate.");
    } else if (Math.hypot(door.x - player.x, door.z - player.z) < 3) {
      notice(door.open ? "The way is open." : "Sealed. Both plates must be held at once.");
    } else {
      notice("Nothing within reach.");
    }
    beep(280, 0.08, 0.03, "sine");
  }

  canvas.addEventListener("click", function () {
    if (!state.running) return;
    if (canvas.requestPointerLock) canvas.requestPointerLock();
  });
  document.addEventListener("pointerlockchange", function () {
    state.locked = document.pointerLockElement === canvas;
  });
  document.addEventListener("mousemove", function (ev) {
    if (!state.locked) return;
    player.dir += ev.movementX * 0.0023;
  });

  document.getElementById("begin").addEventListener("click", start);
  document.getElementById("again").addEventListener("click", function () {
    window.location.reload();
  });

  function start() {
    lockOverlay.classList.add("hidden");
    state.running = true;
    state.started = performance.now();
    state.elapsed = 0;
    recStart = 0;
    notice("Press R to leave an echo behind.");
    if (canvas.requestPointerLock) {
      try { canvas.requestPointerLock(); } catch (e) { /* keyboard look fallback */ }
    }
    beep(520, 0.3, 0.04, "sine");
  }

  /* ── simulation ──────────────────────────────────────────────────── */
  function move(dt) {
    var turn = 0;
    if (keys["arrowleft"]) turn -= 1;
    if (keys["arrowright"]) turn += 1;
    player.dir += turn * 1.9 * dt;

    var fwd = 0, strafe = 0;
    if (keys["w"] || keys["arrowup"]) fwd += 1;
    if (keys["s"] || keys["arrowdown"]) fwd -= 1;
    if (keys["a"]) strafe -= 1;
    if (keys["d"]) strafe += 1;
    var len = Math.hypot(fwd, strafe);
    if (len > 0) {
      fwd /= len; strafe /= len;
      var speed = player.speed * (keys["shift"] ? 1.45 : 1);
      var nx = player.x + (Math.cos(player.dir) * fwd + Math.cos(player.dir + Math.PI / 2) * strafe) * speed * dt;
      var nz = player.z + (Math.sin(player.dir) * fwd + Math.sin(player.dir + Math.PI / 2) * strafe) * speed * dt;
      if (!isWall(nx, player.z)) player.x = nx;
      if (!isWall(player.x, nz)) player.z = nz;
      player.bob += dt * speed * 4.2;
    }
    if (keys[" "]) {
      if (player.jump <= 0) beep(300, 0.07, 0.02, "sine");
      player.jump = Math.min(1, player.jump + dt * 5);
    } else {
      player.jump = Math.max(0, player.jump - dt * 5);
    }

    recording.push({ t: state.elapsed - recStart, x: player.x, z: player.z, a: player.dir });

    var here = cellAt(player.x, player.z);
    if (here === "E") win();
  }

  function win() {
    if (state.won) return;
    state.won = true;
    var secs = Math.round((performance.now() - state.started) / 1000);
    doneStats.textContent = "Cleared in " + secs + " s with " + state.resets +
      " reset" + (state.resets === 1 ? "" : "s") + " and " + echoes.length +
      " echo" + (echoes.length === 1 ? "" : "es") + " left behind.";
    doneOverlay.classList.remove("hidden");
    beep(660, 0.5, 0.06, "sine");
    setTimeout(function () { beep(880, 0.7, 0.05, "sine"); }, 260);
  }

  /* ── render: raycaster ──────────────────────────────────────────── */
  var zbuf = new Float32Array(canvas.width);

  function render() {
    var w = canvas.width, h = canvas.height;
    var horizon = h * 0.5 + Math.sin(player.bob) * 3 - player.jump * 14;

    var sky = ctx.createLinearGradient(0, 0, 0, horizon);
    sky.addColorStop(0, "#070b12"); sky.addColorStop(1, "#101b28");
    ctx.fillStyle = sky; ctx.fillRect(0, 0, w, horizon);

    var floor = ctx.createLinearGradient(0, horizon, 0, h);
    floor.addColorStop(0, "#0b1219"); floor.addColorStop(1, "#050709");
    ctx.fillStyle = floor; ctx.fillRect(0, horizon, w, h - horizon);

    var dirX = Math.cos(player.dir), dirZ = Math.sin(player.dir);
    var planeX = -dirZ * 0.66, planeZ = dirX * 0.66;

    for (var col = 0; col < w; col++) {
      var camX = (2 * col) / w - 1;
      var rayX = dirX + planeX * camX;
      var rayZ = dirZ + planeZ * camX;
      var mapX = Math.floor(player.x), mapZ = Math.floor(player.z);
      var deltaX = Math.abs(1 / (rayX || 1e-9)), deltaZ = Math.abs(1 / (rayZ || 1e-9));
      var stepX = rayX < 0 ? -1 : 1, stepZ = rayZ < 0 ? -1 : 1;
      var sideX = rayX < 0 ? (player.x - mapX) * deltaX : (mapX + 1 - player.x) * deltaX;
      var sideZ = rayZ < 0 ? (player.z - mapZ) * deltaZ : (mapZ + 1 - player.z) * deltaZ;
      var side = 0, hit = false, guard = 0, ch = "#";
      while (!hit && guard++ < 64) {
        if (sideX < sideZ) { sideX += deltaX; mapX += stepX; side = 0; }
        else { sideZ += deltaZ; mapZ += stepZ; side = 1; }
        ch = cellAt(mapX, mapZ);
        hit = ch === "#" || (ch === "D" && !door.open);
      }
      var dist = side === 0 ? (sideX - deltaX) : (sideZ - deltaZ);
      dist = Math.max(0.05, dist);
      zbuf[col] = dist;

      var lineH = Math.min(h * 2, h / dist);
      var y0 = horizon - lineH / 2;
      var shade = Math.max(0.16, Math.min(1, 1.35 / (1 + dist * 0.28)));
      var tone = side === 1 ? 0.78 : 1;
      ctx.fillStyle = "rgba(" + Math.round(120 * shade * tone) + "," +
        Math.round(170 * shade * tone) + "," + Math.round(205 * shade * tone) + ",1)";
      ctx.fillRect(col, y0, 1, lineH);
    }

    // sprites: plates, echoes, exit glow, door frame
    var sprites = [];
    for (var i = 0; i < PLATES.length; i++) {
      sprites.push({ x: PLATES[i].x, z: PLATES[i].z, size: 0.22, kind: "plate",
        glow: PLATES[i].pressed ? 1 : 0.35, tint: PLATES[i].pressed ? "#8affd2" : "#2f6a7f" });
    }
    for (var e = 0; e < echoes.length; e++) {
      var at = echoAt(echoes[e], state.elapsed - recStart);
      if (!at) continue;
      sprites.push({ x: at.x, z: at.z, size: 1.0, kind: "echo", glow: 0.5, tint: echoes[e].tint });
    }
    sprites.push({ x: door.x, z: door.z, size: door.open ? 0.2 : 0.6, kind: "door",
      glow: door.open ? 0.9 : 0.4, tint: door.open ? "#9ef7c4" : "#3b5568" });

    sprites.sort(function (a, b) {
      return Math.hypot(b.x - player.x, b.z - player.z) - Math.hypot(a.x - player.x, a.z - player.z);
    });

    var invDet = 1 / (planeX * dirZ - dirX * planeZ);
    for (var s = 0; s < sprites.length; s++) {
      var sp = sprites[s];
      var rx = sp.x - player.x, rz = sp.z - player.z;
      var tx = invDet * (dirZ * rx - dirX * rz);
      var ty = invDet * (-planeZ * rx + planeX * rz);
      if (ty <= 0.1) continue;
      var screenX = Math.round((w / 2) * (1 + tx / ty));
      var sizePx = Math.abs(h / ty) * sp.size;
      var top = horizon - sizePx * (sp.kind === "echo" ? 0.95 : 0.28);
      var x0 = Math.max(0, Math.floor(screenX - sizePx / 2));
      var x1 = Math.min(w - 1, Math.ceil(screenX + sizePx / 2));
      for (var px = x0; px <= x1; px += 2) {
        if (ty > zbuf[px]) continue;
        ctx.globalAlpha = sp.kind === "echo" ? 0.34 : 0.85;
        ctx.fillStyle = sp.tint;
        if (sp.kind === "echo") {
          ctx.fillRect(px, top, 2, sizePx);
        } else if (sp.kind === "plate") {
          ctx.fillRect(px, horizon + sizePx * 0.28, 2, Math.max(2, sizePx * 0.12));
        } else {
          ctx.fillRect(px, horizon - sizePx / 2, 2, sizePx);
        }
        ctx.globalAlpha = 1;
      }
    }

    // vignette + reticle
    var vig = ctx.createRadialGradient(w / 2, h / 2, h * 0.3, w / 2, h / 2, h * 0.85);
    vig.addColorStop(0, "rgba(0,0,0,0)");
    vig.addColorStop(1, "rgba(0,0,0,0.62)");
    ctx.fillStyle = vig; ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "rgba(190,230,255,0.5)";
    ctx.fillRect(w / 2 - 1, h / 2 - 1, 2, 2);
  }

  /* ── loop ───────────────────────────────────────────────────────── */
  var last = 0;
  function frame(now) {
    if (!last) last = now;
    var dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    if (state.running && !state.won) {
      state.elapsed += dt;
      move(dt);
      updatePlates();
      if (state.notice && state.elapsed - state.lastNotice > 2.6) {
        banner.classList.add("hidden");
        state.notice = "";
      }
      if (state.elapsed - recStart > 0.05) {
        hud.objective.textContent = door.open
          ? "The door is open — reach the exit."
          : "Plates held: " + PLATES.filter(function (p) { return p.pressed; }).length +
            " / " + PLATES.length + ". Press R to leave an echo.";
      }
    }
    render();
    requestAnimationFrame(frame);
  }

  requestAnimationFrame(frame);
})();
