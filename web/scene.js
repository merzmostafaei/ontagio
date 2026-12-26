// The 3D map: world (declared destinations) and internal network (services seen by the agents). Look from design/soc-v2.
const T = window.THREE, R = 1.5;
const reduce = matchMedia('(prefers-reduced-motion:reduce)').matches;
const C = h => new T.Color(h), TEAL = C('#35e0c0'), CYAN = C('#4fd0ff'), ALERT = C('#f7613a'), EDGE = C('#2b4650'), OFF = C('#55626d');

export function createScene(holder) {
  const canvas = holder.querySelector('canvas'), labels = holder.querySelector('.labels, #labels');
  let renderer;
  try { renderer = new T.WebGLRenderer({canvas, alpha: true, antialias: true}); } catch { return null; }
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new T.Scene(), cam = new T.PerspectiveCamera(48, 1, .1, 100);
  scene.add(new T.AmbientLight(0xffffff, .55));
  for (const [c, i, p] of [[0x9fe8ff, 1.3, [3, 4, 6]], [0x35e0c0, .5, [-4, -2, 2]]]) { const l = new T.PointLight(c, i); l.position.set(...p); scene.add(l); }

  let radius = 4.1, theta = .5, phi = 1.05, drag = null, auto = !reduce, pinch = 0, view = 'world', running = false, dirty = true, last = 0;
  const zoom = k => { dirty = true; radius = Math.max(2.2, Math.min(8.5, radius * k)); };
  canvas.addEventListener('pointerdown', e => { drag = [e.clientX, e.clientY]; auto = false; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener('pointerup', () => { drag = null; });
  canvas.addEventListener('pointercancel', () => { drag = null; });
  canvas.addEventListener('pointermove', e => { if (!drag || pinch) return; dirty = true; theta -= (e.clientX - drag[0]) * .005; phi = Math.max(.35, Math.min(2.8, phi - (e.clientY - drag[1]) * .005)); drag = [e.clientX, e.clientY]; });
  canvas.addEventListener('wheel', e => { e.preventDefault(); zoom(1 + e.deltaY * .0012); }, {passive: false});
  const dist = e => Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
  canvas.addEventListener('touchstart', e => { if (e.touches.length === 2) pinch = dist(e); }, {passive: true});
  canvas.addEventListener('touchmove', e => { if (e.touches.length === 2) e.preventDefault(); if (pinch && e.touches.length === 2) { const d = dist(e); zoom(pinch / d); pinch = d; } }, {passive: false});
  canvas.addEventListener('touchend', e => { if (e.touches.length < 2) pinch = 0; });

  const base = new T.Group(), world = new T.Group(), graph = new T.Group();
  base.add(world); scene.add(base, graph);
  const N = 1600, pts = new Float32Array(N * 3), golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < N; i++) { const y = 1 - i / (N - 1) * 2, r = Math.sqrt(1 - y * y); pts.set([Math.cos(i * golden) * r * R, y * R, Math.sin(i * golden) * r * R], i * 3); }
  base.add(new T.Points(new T.BufferGeometry().setAttribute('position', new T.BufferAttribute(pts, 3)), new T.PointsMaterial({color: C('#15323a'), size: .02})));
  base.add(new T.Mesh(new T.SphereGeometry(R * .985, 48, 48), new T.MeshBasicMaterial({color: C('#071519'), transparent: true, opacity: .7})));
  base.add(new T.Mesh(new T.SphereGeometry(R * 1.13, 32, 32), new T.MeshBasicMaterial({color: TEAL, transparent: true, opacity: .05, side: T.BackSide})));
  const ll = (lat, lon, r = R) => { const p = (90 - lat) * Math.PI / 180, t = (lon + 180) * Math.PI / 180; return new T.Vector3(-r * Math.sin(p) * Math.cos(t), r * Math.cos(p), r * Math.sin(p) * Math.sin(t)); };
  fetch('/static/world.json').then(r => r.json()).then(d => {
    const seg = [];                                   // one object for all borders: far fewer draw calls
    for (const ring of d.rings) for (let i = 1; i < ring.length; i++) seg.push(ll(ring[i - 1][1], ring[i - 1][0], R * 1.004), ll(ring[i][1], ring[i][0], R * 1.004));
    base.add(new T.LineSegments(new T.BufferGeometry().setFromPoints(seg), new T.LineBasicMaterial({color: C('#2f7d80'), transparent: true, opacity: .55})));
    dirty = true;
  }).catch(() => {});

  let marks = [], pulses = [], sig = '';
  const label = (text, hot) => { const d = document.createElement('div'); d.className = 'lab'; d.hidden = !text; d.textContent = text; if (hot) d.style.color = '#f7613a'; labels.appendChild(d); return d; };
  function ball(par, pos, col, size, text, hot, front) {
    const m = new T.Mesh(new T.SphereGeometry(size, 20, 20), new T.MeshStandardMaterial({color: col, emissive: col.clone().multiplyScalar(.35), roughness: .4, metalness: .25}));
    const g = new T.Mesh(new T.SphereGeometry(size * 2.4, 14, 14), new T.MeshBasicMaterial({color: col, transparent: true, opacity: .22, blending: T.AdditiveBlending, depthWrite: false}));
    m.position.copy(pos); g.position.copy(pos); par.add(m, g); marks.push({m, g, par, hot, front, lab: label(text, hot)});
  }
  function line(par, curve, col, moving) {
    par.add(new T.Line(new T.BufferGeometry().setFromPoints(curve.getPoints(40)), new T.LineBasicMaterial({color: col, transparent: true, opacity: .6})));
    if (!moving || reduce) return;
    const m = new T.Mesh(new T.SphereGeometry(.028, 8, 8), new T.MeshBasicMaterial({color: col === EDGE ? TEAL : col, transparent: true, opacity: .95, blending: T.AdditiveBlending, depthWrite: false}));
    par.add(m); pulses.push({m, curve, par, t: Math.random(), sp: .008 + Math.random() * .01});
  }
  function clear(g) { for (const o of [...g.children]) { g.remove(o); o.geometry.dispose(); o.material.dispose(); } }

  // hot: set of "agentId:service" with an open serious ticket. incident ({paths: [{agent, service, from}]}): everything else
  // goes grey, and each address that a serious ticket names is drawn with its way to the service.
  function setData(agents, hot, incident = null) {
    const next = JSON.stringify([agents.map(a => [a.id, a.name, a.status, a.snapshot.location, a.snapshot.destinations, services(a)]), [...hot], incident]);
    if (next === sig) return;
    sig = next; clear(world); clear(graph); labels.textContent = ''; marks = []; pulses = []; dirty = true;
    const placed = agents.filter(a => a.snapshot.location);
    for (const a of placed) {              // servers first: a destination at the same place gets no second label
      const l = a.snapshot.location, bad = [...hot].some(h => h.startsWith(a.id + ':'));
      ball(world, ll(l.lat, l.lon), a.status === 'silent' ? OFF : bad ? ALERT : CYAN, .045, `${a.name} · ${l.label}`, bad, true);
    }
    for (const a of placed) {
      const p = ll(a.snapshot.location.lat, a.snapshot.location.lon);
      for (const d of a.snapshot.destinations || []) {
        const q = ll(d.lat, d.lon), mid = p.clone().add(q).multiplyScalar(.5);
        if (mid.length() < .05) mid.set(0, 1, 0);
        mid.normalize().multiplyScalar(R * (1.1 + p.distanceTo(q) * .28));
        if (!marks.some(m => m.front && m.m.position.distanceTo(q) < .06)) ball(world, q, TEAL, .026, d.label, false, true);
        line(world, new T.QuadraticBezierCurve3(p, mid, q), TEAL, a.status === 'active');
      }
    }
    agents.forEach((a, i) => {
      const n = agents.length, ang = i / n * Math.PI * 2, hub = n === 1 ? new T.Vector3() : new T.Vector3(Math.cos(ang) * 1.45, 0, Math.sin(ang) * 1.45);
      const list = services(a);
      const paths = incident ? incident.paths.filter(p => p.agent === a.id) : [], drawn = new Set();
      ball(graph, hub, a.status === 'active' && (!incident || paths.length) ? TEAL : OFF, .13, a.name, false);
      // the way from an address: to the service, or to the server itself when the service is not one of the drawn ones
      const source = (from, to, k) => {
        if (!from || drawn.size >= 6 || drawn.has(from + to.x + to.y)) return;
        drawn.add(from + to.x + to.y);
        const out = to.clone().sub(hub);
        if (out.lengthSq() < .01) out.set(0, 1, 0);
        const q = to.clone().add(out.normalize().multiplyScalar(.9)).add(new T.Vector3(0, .45 + k * .28, 0));
        ball(graph, q, ALERT, .06, from, true); line(graph, new T.LineCurve3(q, to), ALERT, true);
      };
      paths.filter(p => !list.some(s => s.name === p.service)).forEach((p, k) => source(p.from, hub, k));
      list.forEach((s, k) => {
        const y = list.length === 1 ? 0 : 1 - k / (list.length - 1) * 2, r = Math.sqrt(1 - y * y * .8), d = n === 1 ? 1.35 : .85;
        const p = hub.clone().add(new T.Vector3(Math.cos(k * golden + ang) * r * d, y * d * .85, Math.sin(k * golden + ang) * r * d));
        const bad = hot.has(a.id + ':' + s.name);
        ball(graph, p, bad ? ALERT : s.up === false || incident ? OFF : TEAL, .08, s.name, bad);
        line(graph, new T.LineCurve3(hub, p), bad ? ALERT : EDGE, s.flow && a.status === 'active' && (!incident || bad));
        paths.filter(x => x.service === s.name).forEach((x, j) => source(x.from, p, j));
      });
    });
    setView(view);
  }
  function setView(v, near) { if (v !== view) radius = near || (v === 'world' ? 4.1 : 5); view = v; dirty = true; base.visible = v === 'world'; graph.visible = v === 'graph'; }
  function resize() { const w = holder.clientWidth, h = holder.clientHeight; if (!w || !h) return; renderer.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix(); dirty = true; }
  new ResizeObserver(resize).observe(holder);

  const v = new T.Vector3();
  let t = 0;
  function frame(time = 0) {
    if (!running) return;
    requestAnimationFrame(frame);
    // 30 pictures a second at most, and none at all while nothing moves.
    if (!holder.clientWidth || time - last < 30 || (reduce && !dirty)) return;
    last = time; dirty = false; t += .033;
    if (auto && !drag) theta += .003;
    const far = radius * Math.max(1, .95 / cam.aspect);          // a tall screen: further away, so that the globe fits
    cam.position.set(far * Math.sin(phi) * Math.cos(theta), far * Math.cos(phi), far * Math.sin(phi) * Math.sin(theta)); cam.lookAt(0, 0, 0);
    const active = view === 'world' ? world : graph;
    for (const p of pulses) if (p.par === active) { p.t = (p.t + p.sp) % 1; p.m.position.copy(p.curve.getPoint(p.t)); }
    marks.forEach((k, i) => {
      if (k.par !== active) { k.lab.style.opacity = 0; return; }
      if (!reduce) k.g.scale.setScalar(1 + Math.sin(t * (k.hot ? 5 : 1.6) + i) * (k.hot ? .35 : .1));
      const behind = k.front && k.m.position.dot(cam.position) < R * R * .9;      // on the far side of the globe
      v.copy(k.m.position).project(cam);
      k.lab.style.left = (v.x * .5 + .5) * holder.clientWidth + 'px'; k.lab.style.top = (-v.y * .5 + .5) * holder.clientHeight - 14 + 'px';
      k.lab.style.opacity = behind ? 0 : 1;
    });
    renderer.render(scene, cam);
  }
  // For the public first page: a few places joined by moving lines. Decoration: they stand for nothing, so they have no names.
  function decorate() {
    const places = [[40.4, -3.7], [50.1, 8.7], [38.9, -77], [37.4, -122], [19.4, -99.1], [-23.5, -46.6], [25.2, 55.3], [19.1, 72.9], [1.35, 103.8], [35.7, 139.7], [-26.2, 28], [-33.9, 151.2]].map(p => ll(...p));
    places.forEach((p, i) => ball(world, p, i ? TEAL : CYAN, i ? .022 : .038, '', false, true));
    const arc = (a, b) => { const p = places[a], q = places[b], mid = p.clone().add(q).multiplyScalar(.5).normalize().multiplyScalar(R * (1.1 + p.distanceTo(q) * .28));
      line(world, new T.QuadraticBezierCurve3(p, mid, q), TEAL, true); };
    for (let i = 1; i < places.length; i++) arc(0, i);
    arc(2, 8); arc(9, 3);
    setView('world'); radius = 4.9; dirty = true;
  }
  return {decorate, setData, setView, resize, zoom: k => { auto = false; zoom(k); },
    run(on) { if (on && !running) { running = true; resize(); frame(); } else if (!on) running = false; }};
}

// Services of an agent: the checked ones, plus what listens on a public port.
export function services(a) {
  const out = new Map();
  for (const s of a.snapshot.services || []) out.set(s.name, {name: s.name, up: s.up, flow: false});
  for (const p of a.snapshot.ports || []) if (p.public && p.process && out.size < 14 && !out.has(p.process) && !(p.process === 'sshd' && out.has('ssh'))) out.set(p.process, {name: p.process, up: true, flow: false});
  for (const name of Object.keys(a.flows)) { if (name === 'host') continue; const s = out.get(name) || {name, up: null}; s.flow = true; out.set(name, s); }
  return [...out.values()];
}
