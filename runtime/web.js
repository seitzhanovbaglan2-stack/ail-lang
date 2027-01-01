// Starts a program that AIL made for browsers (ail build prog.ail -o prog.wasm) in a <canvas>:
//   const p = await ailStart(canvas, bytes, {files: {'scene.txt': text}})
//   p.play(3) plays until second 3, stops there and calls p.onstop(3); p.play() goes on to the end; p.time = 0 goes back;
//   p.pause(); p.length: seconds of a film; p.end() before another program starts in the same canvas
// bytes: an ArrayBuffer or a compiled WebAssembly.Module, so that many scenes share one player.
async function ailStart(canvas, bytes, options = {}) {
  const gl = canvas.getContext('webgl2', {alpha: false, antialias: false, powerPreference: 'high-performance', ...options.gl});
  if (!gl) throw new Error('this browser has no WebGL 2');
  gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float');
  gl.getExtension('OES_texture_float_linear');
  const sharper = gl.getExtension('EXT_texture_filter_anisotropic');
  gl.getExtension('KHR_parallel_shader_compile');
  // What another program may have left in this canvas.
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.useProgram(null);
  for (let i = 0; i < 8; i++) gl.disableVertexAttribArray(i);
  for (const what of [gl.BLEND, gl.CULL_FACE, gl.DEPTH_TEST, gl.POLYGON_OFFSET_FILL, gl.SCISSOR_TEST]) gl.disable(what);
  gl.activeTexture(gl.TEXTURE0);
  gl.depthMask(true);
  gl.colorMask(true, true, true, true);
  gl.depthFunc(gl.LESS);
  gl.clearColor(0, 0, 0, 0);
  const files = {}, reader = new TextDecoder(), writer = new TextEncoder();
  for (const name in options.files || {}) {
    const f = options.files[name];
    files[name] = typeof f === 'string' ? writer.encode(f) : new Uint8Array(f);
  }
  const player = {canvas, gl, paused: false, time: 0, length: Infinity, until: Infinity, onstop: null, onerror: null, words: ''};
  let ail, U8 = new Uint8Array(0), I32, F32, held, running = true, last = null, begun = performance.now(), line = '';
  const keys = {};

  // The memory of the program; it moves when it grows.
  const look = () => {
    if (U8.buffer !== ail.memory.buffer) {
      U8 = new Uint8Array(ail.memory.buffer);
      I32 = new Int32Array(ail.memory.buffer);
      F32 = new Float32Array(ail.memory.buffer);
    }
  };
  const text = p => {
    look();
    let end = p;
    while (U8[end]) end++;
    return p ? reader.decode(U8.subarray(p, end)) : '';
  };
  const fail = e => {
    running = false;
    player.error = e;
    if (e && e.finished !== undefined) return;
    const bytes = [...String(e && e.stack).matchAll(/wasm-function\[\d+\]:0x([0-9a-f]+)/gi)].map(x => parseInt(x[1], 16));
    console.error(e, bytes.length ? '\nfind the lines: ail where program.ail ' + bytes.slice(0, 5).join(' ') : '');
    if (player.onerror) player.onerror(e);
  };

  // Things of the graphics card are numbers in the program: 0 is none.
  const things = [null], places = [null];
  const keep = x => things.push(x) - 1;
  const drop = (n, p, remove) => {
    look();
    for (let i = 0; i < n; i++) {
      const id = I32[(p >> 2) + i];
      if (id) { gl[remove](things[id]); things[id] = null; }
    }
  };
  const make = (n, p, create) => {
    const made = [];
    for (let i = 0; i < n; i++) made.push(keep(gl[create]()));
    look();
    I32.set(made, p >> 2);
  };
  const names = new Map();                 // uniform places by program and address of the name
  // The graphics card makes several programs at the same time, as long as nobody asks about one of them: whether it was accepted and where its uniforms are
  // is asked when it is used for the first time.
  const making = new Set();
  const made = p => {
    if (!making.delete(p)) return;
    if (gl.getProgramParameter(things[p], gl.LINK_STATUS)) { gl.getUniformLocation(things[p], 'p'); return; }     // the first question brings all places
    const said = [gl.getProgramInfoLog(things[p]), ...(gl.getAttachedShaders(things[p]) || []).map(s => gl.getShaderInfoLog(s))].filter(x => x).join('\n');
    throw new Error('The graphics card rejected a program: ' + said);
  };
  const place = l => {
    const x = places[l];
    return x && x.of ? places[l] = gl.getUniformLocation(things[x.of], x.name) : x;
  };
  let now = 0, unit = 0, strength = 1, at = [0, 0], color = [1, 1, 1, 1];
  const bound = [];

  // The language of shaders: from GLSL 1.20 to that of WebGL 2.
  const translate = (source, vertex) => {
    let s = source.replace(/#version 120\s*/, '').replace(/#extension[^\n]*\n/g, '');
    s = s.replace(/\btexture2D(Lod)?\b/g, 'texture$1').replace(/\bvarying\b/g, vertex ? 'out' : 'in').replace(/\battribute\b/g, 'in');
    let head = '#version 300 es\nprecision highp float;precision highp int;precision highp sampler2D;\n';
    if (!vertex) {
      if (/gl_FragData/.test(s)) head += 'layout(location=0) out vec4 ail0;layout(location=1) out vec4 ail1;\n';
      else head += 'out vec4 ail0;\n';
      s = s.replace(/gl_FragData\[(\d)\]/g, 'ail$1').replace(/gl_FragColor/g, 'ail0');
    }
    return head + s;
  };

  // A picture straight onto the screen: letters and plain boxes.
  let flat = null;
  const quad = (x, y, w, h, texture, tint) => {
    if (!flat) {
      const part = (kind, source) => { const s = gl.createShader(kind); gl.shaderSource(s, '#version 300 es\n' + source); gl.compileShader(s); return s; };
      const p = gl.createProgram();
      gl.attachShader(p, part(gl.VERTEX_SHADER, 'uniform vec4 r;out vec2 g;void main(){g=vec2(gl_VertexID&1,gl_VertexID>>1);gl_Position=vec4(r.xy+g*r.zw,0.,1.);}'));
      gl.attachShader(p, part(gl.FRAGMENT_SHADER, 'precision highp float;uniform sampler2D t;uniform vec4 c;in vec2 g;out vec4 o;void main(){o=texture(t,g)*c;}'));
      gl.linkProgram(p);
      flat = {p, r: gl.getUniformLocation(p, 'r'), c: gl.getUniformLocation(p, 'c'), a: gl.createVertexArray(), white: gl.createTexture()};
      gl.bindTexture(gl.TEXTURE_2D, flat.white);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));
    }
    gl.useProgram(flat.p);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texture || flat.white);
    gl.uniform4f(flat.r, x, y, w, h);
    gl.uniform4fv(flat.c, tint);
    gl.bindVertexArray(flat.a);
    const culled = gl.isEnabled(gl.CULL_FACE);
    gl.disable(gl.CULL_FACE);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    if (culled) gl.enable(gl.CULL_FACE);
    gl.bindVertexArray(null);
    gl.bindTexture(gl.TEXTURE_2D, things[bound[0] || 0]);
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.useProgram(things[now]);
  };
  // Points as blue, green, red and solidity, as red, green, blue.
  const swapped = (p, n) => {
    const out = new Uint8Array(n * 4);
    for (let i = 0; i < n * 4; i += 4) {
      out[i] = U8[p + i + 2];
      out[i + 1] = U8[p + i + 1];
      out[i + 2] = U8[p + i];
      out[i + 3] = U8[p + i + 3];
    }
    return out;
  };
  const hidden = document.createElement('canvas').getContext('2d', {willReadFrequently: true});

  const functions = {
    // --- functions ---
    web_print(p, n) {
      look();
      const said = reader.decode(U8.slice(p, p + n));
      player.words += said;
      const parts = (line + said).split('\n');
      line = parts.pop();
      for (const x of parts) console.log(x);
    },
    web_time: () => performance.now() - begun,
    web_now: () => Date.now(),
    web_date(p) {
      const d = new Date();
      look();
      [d.getFullYear(), d.getMonth() + 1, d.getDay(), d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds(), d.getMilliseconds()]
        .forEach((n, i) => { U8[p + 2 * i] = n; U8[p + 2 * i + 1] = n >> 8; });
    },
    web_seed: () => Math.random() * 0x7FFFFFFF | 0,
    web_file_size(name) { const f = files[text(name)]; return f ? f.length : -1; },
    web_file_read(name, p) { const f = files[text(name)]; look(); U8.set(f, p); },
    web_window(title) { player.title = text(title); return 1; },
    web_length(s) { player.length = s; },
    // Waits for some of them, the last one first, while the others are made beside it. COMPLETION_STATUS_KHR would say it without waiting,
    // but Chrome and Edge do not keep a program that was asked so: it would be made anew at every visit.
    web_ready() {
      const from = performance.now();
      for (const p of [...making].reverse()) {
        made(p);
        if (performance.now() - from > 50) break;
      }
      return making.size ? 0 : 1;
    },
    web_wide: () => canvas.width,
    web_high: () => canvas.height,
    web_letters(t, high, size, points) {
      const s = text(t), h = Math.ceil(high * 1.33);
      hidden.font = `600 ${high}px "Segoe UI",system-ui,sans-serif`;
      const w = Math.max(Math.ceil(hidden.measureText(s).width), 1);
      look();
      I32[size >> 2] = w;
      I32[(size >> 2) + 1] = h;
      if (!points) return 1;
      hidden.canvas.width = w;
      hidden.canvas.height = h;
      hidden.font = `600 ${high}px "Segoe UI",system-ui,sans-serif`;
      hidden.fillStyle = '#fff';
      hidden.textBaseline = 'alphabetic';
      hidden.fillText(s, 0, high * 1.05);
      U8.set(hidden.getImageData(0, 0, w, h).data, points);
      return 1;
    },
    ExitProcess(code) { throw Object.assign(new Error('the program ended with ' + code), {finished: code}); },
    MessageBoxW(w, t) { const s = text(t); console.warn(s); player.words += s + '\n'; return 1; },
    GetAsyncKeyState: k => keys[k] ? 0x8000 : 0,
    ReleaseCapture: () => 1,
    sin: Math.sin,
    cos: Math.cos,
    tan: Math.tan,
    atan2: Math.atan2,
    exp: Math.exp,
    log: Math.log,
    pow: Math.pow,
    fmod: (a, b) => a % b,
    atof(p) { return parseFloat(text(p)) || 0; },
    _gcvt(x, digits, p) {
      let s = x.toPrecision(digits);
      if (s.includes('.') && !s.includes('e')) s = s.replace(/0+$/, '');
      if (!/[.en]/i.test(s)) s += '.';
      s = s.replace(/\.?0*e/, '.e');
      look();
      const b = writer.encode(s);
      U8.set(b, p);
      U8[p + b.length] = 0;
      return p;
    },
    glCreateShader: kind => keep(Object.assign(gl.createShader(kind), {vertex: kind === gl.VERTEX_SHADER})),
    glShaderSource(s, n, list) { look(); gl.shaderSource(things[s], translate(text(I32[list >> 2]), things[s].vertex)); },
    glCompileShader: s => gl.compileShader(things[s]),
    glCreateProgram: () => keep(gl.createProgram()),
    glAttachShader: (p, s) => gl.attachShader(things[p], things[s]),
    glBindAttribLocation: (p, i, name) => gl.bindAttribLocation(things[p], i, text(name)),
    glLinkProgram(p) { gl.linkProgram(things[p]); making.add(p); },
    glGetProgramiv(p, what, to) { const v = what === 0x91B1 ? !making.has(p) : what === gl.LINK_STATUS && making.has(p) ? 1 : gl.getProgramParameter(things[p], what); look(); I32[to >> 2] = v; },
    glGetProgramInfoLog(p, n, done, to) { const b = writer.encode(gl.getProgramInfoLog(things[p]) || '').subarray(0, n - 1); look(); U8.set(b, to); U8[to + b.length] = 0; },
    glGetShaderInfoLog(s, n, done, to) { const b = writer.encode(gl.getShaderInfoLog(things[s]) || '').subarray(0, n - 1); look(); U8.set(b, to); U8[to + b.length] = 0; },
    glUseProgram(p) { made(p); now = p; gl.useProgram(things[p]); },
    glGetUniformLocation(p, name) {
      let known = names.get(p);
      if (!known) names.set(p, known = {});
      const s = name < held ? name : text(name);
      if (known[s] === undefined) known[s] = places.push({of: p, name: text(name)}) - 1;
      return known[s];
    },
    glUniform1i: (l, v) => gl.uniform1i(place(l), v),
    glUniform1f: (l, v) => gl.uniform1f(place(l), v),
    glUniform3f: (l, a, b, c) => gl.uniform3f(place(l), a, b, c),
    glUniform3fv: (l, n, p) => { look(); gl.uniform3fv(place(l), F32, p >> 2, n * 3); },
    glUniform4fv: (l, n, p) => { look(); gl.uniform4fv(place(l), F32, p >> 2, n * 4); },
    glUniformMatrix4fv: (l, n, t, p) => { look(); gl.uniformMatrix4fv(place(l), !!t, F32, p >> 2, n * 16); },
    glGenBuffers: (n, p) => make(n, p, 'createBuffer'),
    glDeleteBuffers: (n, p) => drop(n, p, 'deleteBuffer'),
    glBindBuffer: (kind, b) => gl.bindBuffer(kind, things[b]),
    glBufferData(kind, n, p, use) { look(); p ? gl.bufferData(kind, U8, use, p, n) : gl.bufferData(kind, n, use); },
    glGetBufferSubData(kind, from, n, p) { look(); gl.getBufferSubData(kind, from, U8, p, n); },
    glEnableVertexAttribArray: i => gl.enableVertexAttribArray(i),
    glDisableVertexAttribArray: i => gl.disableVertexAttribArray(i),
    glVertexAttribPointer: (i, n, kind, whole, step, from) => gl.vertexAttribPointer(i, n, kind, !!whole, step, from),
    glVertexAttrib3f: (i, a, b, c) => gl.vertexAttrib3f(i, a, b, c),
    glDrawArrays: (kind, from, n) => gl.drawArrays(kind, from, n),
    glDrawElements: (kind, n, type, from) => gl.drawElements(kind, n, type, from),
    glGenTextures: (n, p) => make(n, p, 'createTexture'),
    glDeleteTextures: (n, p) => drop(n, p, 'deleteTexture'),
    glActiveTexture(u) { unit = u - 0x84C0; gl.activeTexture(u); },
    glBindTexture(kind, t) { bound[unit] = t; gl.bindTexture(kind, things[t]); },
    glGetIntegerv(what, p) {
      look();
      if (what === 0x8069) I32[p >> 2] = bound[unit] || 0;
      else if (what === 0x8CA6) I32[p >> 2] = things.indexOf(gl.getParameter(gl.FRAMEBUFFER_BINDING));
      else if (what === 0x8B8D) I32[p >> 2] = now;
      else {
        const v = gl.getParameter(what);
        if (v && v.length) I32.set(v, p >> 2);
        else I32[p >> 2] = typeof v === 'number' || typeof v === 'boolean' ? v : 0;
      }
    },
    glIsEnabled: what => gl.isEnabled(what) ? 1 : 0,
    glTexImage2D(kind, level, inside, w, h, border, format, type, p) {
      look();
      if (inside === 0x81A6) return gl.texImage2D(kind, level, inside, w, h, 0, gl.DEPTH_COMPONENT, gl.UNSIGNED_INT, null);
      if (inside === 0x881A) return gl.texImage2D(kind, level, inside, w, h, 0, gl.RGBA, p ? gl.FLOAT : gl.HALF_FLOAT, p ? F32.subarray(p >> 2, (p >> 2) + w * h * 4) : null);
      if (inside === 0x8814) return gl.texImage2D(kind, level, inside, w, h, 0, gl.RGBA, gl.FLOAT, p ? F32.subarray(p >> 2, (p >> 2) + w * h * 4) : null);
      const points = !p ? null : format === 0x80E1 ? swapped(p, w * h) : U8.slice(p, p + w * h * 4);
      gl.texImage2D(kind, level, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, points);
    },
    glTexParameteri: (kind, what, v) => { if (what >= 0x2800 && what <= 0x2803 || what === 0x813D) gl.texParameteri(kind, what, v); },
    glTexParameterf: (kind, what, v) => { if (what === 0x84FE && sharper) gl.texParameterf(kind, what, Math.min(v, gl.getParameter(sharper.MAX_TEXTURE_MAX_ANISOTROPY_EXT))); },
    glGenerateMipmap: kind => gl.generateMipmap(kind),
    glGenFramebuffers: (n, p) => make(n, p, 'createFramebuffer'),
    glDeleteFramebuffers: (n, p) => drop(n, p, 'deleteFramebuffer'),
    glBindFramebuffer: (kind, f) => gl.bindFramebuffer(kind, things[f]),
    glFramebufferTexture2D: (kind, place, of, t, level) => gl.framebufferTexture2D(kind, place, of, things[t], level),
    glCheckFramebufferStatus: kind => gl.checkFramebufferStatus(kind),
    glDrawBuffer: what => gl.drawBuffers([what || gl.NONE]),
    glReadBuffer: what => gl.readBuffer(what || gl.NONE),
    glDrawBuffers(n, p) { look(); gl.drawBuffers([...I32.subarray(p >> 2, (p >> 2) + n)]); },
    glReadPixels(x, y, w, h, format, type, p) {
      look();
      gl.readPixels(x, y, w, h, gl.RGBA, gl.UNSIGNED_BYTE, U8, p);
      if (format === 0x80E1) U8.set(swapped(p, w * h), p);
    },
    glViewport: (x, y, w, h) => gl.viewport(x, y, w, h),
    glClear: what => gl.clear(what),
    glFlush: () => gl.flush(),
    glClearColor: (r, g, b, a) => gl.clearColor(r, g, b, a),
    glEnable: what => { if (what !== 0x809D) gl.enable(what); },
    glDisable: what => { if (what !== 0x809D) gl.disable(what); },
    glBlendFunc: (a, b) => gl.blendFunc(a, b),
    glDepthMask: on => gl.depthMask(!!on),
    glDepthFunc: rule => gl.depthFunc(rule),
    glColorMask: (r, g, b, a) => gl.colorMask(!!r, !!g, !!b, !!a),
    glPolygonOffset: (a, b) => gl.polygonOffset(a, b),
    glPixelTransferf(what, v) { strength = v; },
    glWindowPos2i(x, y) { at = [x, y]; },
    glColor4f(r, g, b, a) { color = [r, g, b, a]; },
    glRectf(x, y, to_x, to_y) { quad(x, y, to_x - x, to_y - y, null, color); },
    glDrawPixels(w, h, format, type, p) {
      look();
      const t = gl.createTexture(), v = gl.getParameter(gl.VIEWPORT);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, swapped(p, w * h));
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
      quad(at[0] / v[2] * 2 - 1, at[1] / v[3] * 2 - 1, w / v[2] * 2, h / v[3] * 2, t, [1, 1, 1, strength]);
      gl.deleteTexture(t);
    },
    // --- end of functions ---
  };

  const size = () => {
    const detail = player.paused && player.time > 0 ? options.pauseScale || 1 : 1;
    const scale = Math.min(Math.max(window.devicePixelRatio || 1, detail), options.sharp || 2);
    let w = Math.max(canvas.clientWidth * scale, 16), h = Math.max(canvas.clientHeight * scale, 16);
    const most = options.points || 1280 * 720, k = Math.min(1, Math.sqrt(most / (w * h)));
    w = Math.round(w * k / 2) * 2;
    h = Math.round(h * k / 2) * 2;
    if (canvas.width !== w) canvas.width = w;
    if (canvas.height !== h) canvas.height = h;
  };
  // A picture that stands still gets finer for a while; then there is nothing to draw until something changes.
  let still = 0, seen = '';
  const picture = t => {
    if (!running) return;
    requestAnimationFrame(picture);
    const dt = last === null ? 0 : Math.min((t - last) / 1000, 0.25);
    last = t;
    if (!player.paused) player.time += dt;
    const what = player.time + ' ' + canvas.clientWidth + ' ' + canvas.clientHeight;
    still = what === seen ? still + 1 : 0;
    seen = what;
    if (still > 45) return;
    const end = Math.min(player.until, player.length);
    if (!player.paused && player.time >= end) {
      player.time = end;
      player.until = Infinity;
      player.paused = true;
      if (player.onstop) player.onstop(player.time);
    }
    player.show();
  };
  // Draws the picture of this moment, also when it is paused.
  player.show = () => {
    size();
    try { ail.frame(player.time); } catch (e) { fail(e); }
  };
  player.play = until => { player.until = until === undefined ? Infinity : until; player.paused = false; };
  player.pause = () => { player.paused = true; };
  // Another film with other files, in the same picture: the graphics card gives everything back.
  player.end = () => {
    running = false;
    for (const x of things) {
      if (!x) continue;
      if (x instanceof WebGLTexture) gl.deleteTexture(x);
      else if (x instanceof WebGLBuffer) gl.deleteBuffer(x);
      else if (x instanceof WebGLFramebuffer) gl.deleteFramebuffer(x);
      else if (x instanceof WebGLProgram) gl.deleteProgram(x);
      else if (x instanceof WebGLShader) gl.deleteShader(x);
    }
    if (flat) { gl.deleteProgram(flat.p); gl.deleteVertexArray(flat.a); gl.deleteTexture(flat.white); }
    stop.abort();
  };

  const tell = (what, a, b) => { try { ail.event(what, a, b); } catch (e) { fail(e); } };
  const stop = new AbortController(), until = {signal: stop.signal};
  if (!options.still) {
    const place = e => [e.offsetX * canvas.width / canvas.clientWidth | 0, e.offsetY * canvas.height / canvas.clientHeight | 0];
    canvas.addEventListener('pointerdown', e => { canvas.setPointerCapture(e.pointerId); tell(1, ...place(e)); }, until);
    canvas.addEventListener('pointerup', e => tell(2, ...place(e)), until);
    canvas.addEventListener('pointermove', e => tell(3, ...place(e)), until);
    canvas.addEventListener('wheel', e => { e.preventDefault(); tell(4, -e.deltaY | 0, 0); }, {passive: false, ...until});
    addEventListener('keydown', e => { keys[e.keyCode] = true; }, until);
    addEventListener('keyup', e => { keys[e.keyCode] = false; }, until);
    addEventListener('blur', () => { for (const k in keys) keys[k] = false; }, until);
  }

  const module = bytes instanceof WebAssembly.Module ? bytes : await WebAssembly.compile(bytes);
  const instance = await WebAssembly.instantiate(module, {ail: functions});
  player.module = module;
  ail = instance.exports;
  held = ail.memory.buffer.byteLength - 65536;   // texts of the program itself lie below: they never change
  look();
  size();
  try {
    if (ail.begin) ail.begin();
    player.code = ail.main();
    if (making.size) {
      const later = () => new Promise(r => setTimeout(r, 20));
      ail.frame(0);                              // a film begins now all programs that it needs, and draws when they are there
      while (running && !functions.web_ready()) {
        await later();
        ail.frame(0);                            // it paints meanwhile what it can
      }
      ail.frame(0);                              // some are finished only when the card knows what they draw into
      const drawn = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
      gl.flush();
      while (running && gl.getSyncParameter(drawn, gl.SYNC_STATUS) === gl.UNSIGNALED) await later();
      gl.deleteSync(drawn);
    }
    player.started = performance.now() - begun;
    requestAnimationFrame(picture);
  } catch (e) { fail(e); }
  return player;
}
