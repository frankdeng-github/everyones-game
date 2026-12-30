// Offline zero-dependency WebGL2 .glb 3D Stage for Everyone's Game

function mat4Identity() {
  return new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
}

function mat4Mul(a, b) {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) {
    for (let r = 0; r < 4; r++) {
      out[c * 4 + r] =
        a[0 * 4 + r] * b[c * 4 + 0] +
        a[1 * 4 + r] * b[c * 4 + 1] +
        a[2 * 4 + r] * b[c * 4 + 2] +
        a[3 * 4 + r] * b[c * 4 + 3];
    }
  }
  return out;
}

function mat4FromTRS(t = [0, 0, 0], q = [0, 0, 0, 1], s = [1, 1, 1]) {
  const [x, y, z, w] = q;
  const x2 = x + x, y2 = y + y, z2 = z + z;
  const xx = x * x2, xy = x * y2, xz = x * z2;
  const yy = y * y2, yz = y * z2, zz = z * z2;
  const wx = w * x2, wy = w * y2, wz = w * z2;
  const [sx, sy, sz] = s;
  return new Float32Array([
    (1 - (yy + zz)) * sx, (xy + wz) * sx, (xz - wy) * sx, 0,
    (xy - wz) * sy, (1 - (xx + zz)) * sy, (yz + wx) * sy, 0,
    (xz + wy) * sz, (yz - wx) * sz, (1 - (xx + yy)) * sz, 0,
    t[0], t[1], t[2], 1,
  ]);
}

function mat4RotateX(rad) {
  const c = Math.cos(rad), s = Math.sin(rad);
  return new Float32Array([1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1]);
}

function mat4RotateY(rad) {
  const c = Math.cos(rad), s = Math.sin(rad);
  return new Float32Array([c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1]);
}

function mat4RotateZ(rad) {
  const c = Math.cos(rad), s = Math.sin(rad);
  return new Float32Array([c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
}

function mat4Translate(x, y, z) {
  return new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]);
}

function mat4Scale(sx, sy, sz) {
  return new Float32Array([sx, 0, 0, 0, 0, sy, 0, 0, 0, 0, sz, 0, 0, 0, 0, 1]);
}

function applyAnimEasing(u, easing) {
  const x = Math.max(0, Math.min(1, u));
  if (easing === "step") return x < 1 ? 0 : 1;
  if (easing === "ease_in") return x * x;
  if (easing === "ease_out") return 1 - (1 - x) * (1 - x);
  if (easing === "ease_in_out") return x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2;
  return x;
}

function evalVec3Channel(kfs, field, fallback, t) {
  const pts = [];
  for (const k of kfs) {
    if (k && Array.isArray(k[field]) && k[field].length === 3) {
      pts.push({ t: Number(k.t) || 0, v: k[field], easing: k.easing || "linear" });
    }
  }
  if (!pts.length) return fallback;
  if (pts.length === 1 || t <= pts[0].t) return pts[0].v;
  const last = pts[pts.length - 1];
  if (t >= last.t) return last.v;
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    if (t >= a.t && t <= b.t) {
      const span = b.t - a.t;
      if (span <= 1e-8) return b.v;
      const u = applyAnimEasing((t - a.t) / span, a.easing);
      return [
        a.v[0] + (b.v[0] - a.v[0]) * u,
        a.v[1] + (b.v[1] - a.v[1]) * u,
        a.v[2] + (b.v[2] - a.v[2]) * u,
      ];
    }
  }
  return last.v;
}

function mat4Perspective(fovy, aspect, near, far) {
  const f = 1.0 / Math.tan(fovy / 2);
  const nf = 1 / (near - far);
  return new Float32Array([
    f / aspect, 0, 0, 0,
    0, f, 0, 0,
    0, 0, (far + near) * nf, -1,
    0, 0, 2 * far * near * nf, 0,
  ]);
}

function mat4LookAt(eye, target, up) {
  let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
  let len = Math.hypot(zx, zy, zz) || 1;
  zx /= len; zy /= len; zz /= len;
  let xx = up[1] * zz - up[2] * zy;
  let xy = up[2] * zx - up[0] * zz;
  let xz = up[0] * zy - up[1] * zx;
  len = Math.hypot(xx, xy, xz) || 1;
  xx /= len; xy /= len; xz /= len;
  const yx = zy * xz - zz * xy;
  const yy = zz * xx - zx * xz;
  const yz = zx * xy - zy * xx;
  return new Float32Array([
    xx, yx, zx, 0,
    xy, yy, zy, 0,
    xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]),
    1,
  ]);
}

function parseGLB(arrayBuffer) {
  const dv = new DataView(arrayBuffer);
  if (dv.byteLength < 20 || dv.getUint32(0, true) !== 0x46546c67) {
    throw new Error("Invalid GLB magic header");
  }
  let offset = 12;
  let json = null;
  let bin = null;
  while (offset + 8 <= dv.byteLength) {
    const chunkLen = dv.getUint32(offset, true);
    const chunkType = dv.getUint32(offset + 4, true);
    const chunkStart = offset + 8;
    if (chunkType === 0x4e4f534a) {
      const txt = new TextDecoder().decode(new Uint8Array(arrayBuffer, chunkStart, chunkLen));
      json = JSON.parse(txt);
    } else if (chunkType === 0x004e4942) {
      bin = new Uint8Array(arrayBuffer, chunkStart, chunkLen);
    }
    offset = chunkStart + chunkLen;
  }
  if (!json) throw new Error("Missing glTF JSON chunk");
  return { json, bin: bin || new Uint8Array(0) };
}

function readAccessor(gltf, bin, accIdx) {
  const acc = gltf.accessors[accIdx];
  const bv = gltf.bufferViews[acc.bufferView];
  const compCounts = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT4: 16 };
  const nComp = compCounts[acc.type] || 1;
  const byteOffset = (bv.byteOffset || 0) + (acc.byteOffset || 0);
  const stride = bv.byteStride || 0;

  const ctorMap = {
    5120: Int8Array,
    5121: Uint8Array,
    5122: Int16Array,
    5123: Uint16Array,
    5125: Uint32Array,
    5126: Float32Array,
  };
  const Ctor = ctorMap[acc.componentType] || Float32Array;
  const elemSize = Ctor.BYTES_PER_ELEMENT;
  const total = acc.count * nComp;

  if (!stride || stride === nComp * elemSize) {
    const slice = bin.buffer.slice(bin.byteOffset + byteOffset, bin.byteOffset + byteOffset + total * elemSize);
    return new Ctor(slice);
  }
  const out = new Ctor(total);
  const dv = new DataView(bin.buffer, bin.byteOffset + byteOffset);
  for (let i = 0; i < acc.count; i++) {
    const base = i * stride;
    for (let j = 0; j < nComp; j++) {
      const off = base + j * elemSize;
      if (acc.componentType === 5126) out[i * nComp + j] = dv.getFloat32(off, true);
      else if (acc.componentType === 5123) out[i * nComp + j] = dv.getUint16(off, true);
      else if (acc.componentType === 5125) out[i * nComp + j] = dv.getUint32(off, true);
      else if (acc.componentType === 5121) out[i * nComp + j] = dv.getUint8(off);
    }
  }
  return out;
}

const VS_MESH = `#version 300 es
precision highp float;
layout(location=0) in vec3 aPos;
layout(location=1) in vec3 aNormal;
layout(location=2) in vec2 aUv;
uniform mat4 uProj;
uniform mat4 uView;
uniform mat4 uModel;
out vec3 vNormal;
out vec2 vUv;
void main() {
  vNormal = mat3(uModel) * aNormal;
  vUv = aUv;
  gl_Position = uProj * uView * uModel * vec4(aPos, 1.0);
}`;

const FS_MESH = `#version 300 es
precision highp float;
in vec3 vNormal;
in vec2 vUv;
uniform vec4 uBaseColor;
uniform vec3 uEmissive;
uniform int uHasTex;
uniform sampler2D uTex;
uniform float uHurt;
out vec4 fragColor;
void main() {
  vec3 n = normalize(vNormal);
  vec3 keyDir = normalize(vec3(0.55, 0.85, 0.65));
  vec3 rimDir = normalize(vec3(-0.6, 0.4, -0.7));
  float key = max(dot(n, keyDir), 0.0);
  float rim = max(dot(n, rimDir), 0.0) * 0.25;
  float hemi = 0.36 + 0.16 * (n.y * 0.5 + 0.5);
  vec4 texCol = uHasTex == 1 ? texture(uTex, vUv) : vec4(1.0);
  vec3 albedo = uBaseColor.rgb * texCol.rgb;
  vec3 lit = albedo * (hemi + key * 0.68 + rim) + uEmissive * 0.75;
  lit = mix(lit, vec3(1.0, 0.22, 0.22), uHurt * 0.72);
  fragColor = vec4(pow(clamp(lit, 0.0, 1.0), vec3(1.0 / 2.2)), uBaseColor.a * texCol.a);
}`;

const VS_LINE = `#version 300 es
precision highp float;
layout(location=0) in vec3 aPos;
uniform mat4 uProj;
uniform mat4 uView;
uniform mat4 uModel;
void main() {
  gl_Position = uProj * uView * uModel * vec4(aPos, 1.0);
}`;

const FS_LINE = `#version 300 es
precision highp float;
uniform vec4 uLineColor;
out vec4 fragColor;
void main() {
  fragColor = uLineColor;
}`;

function compileProgram(gl, vsSrc, fsSrc) {
  const compile = (type, src) => {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    return sh;
  };
  const prog = gl.createProgram();
  gl.attachShader(prog, compile(gl.VERTEX_SHADER, vsSrc));
  gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, fsSrc));
  gl.linkProgram(prog);
  return prog;
}

export class VoxelViewer3D {
  constructor(canvas, container) {
    this.canvas = canvas;
    this.container = container || canvas.parentElement;
    this.gl = canvas.getContext("webgl2", { antialias: true, alpha: true });
    this.visible = false;
    this.inViewport = true;
    this.rafId = 0;
    this.animMode = "idle";
    this.clipsById = new Map();
    this.animTime = 0;
    this.lastFrameMs = 0;
    this.playbackSpeed = 1.0;
    this.paused = false;
    this.wireframe = false;
    this.showCollision = true;
    this.collisionSize = { width: 0.6, height: 1.8 };
    this.camera = { yaw: 0.55, pitch: 0.32, dist: 3.1, targetY: 0.85 };
    this.modelData = null;
    this.startTime = performance.now();

    if (!this.gl) return;
    this._initGL();
    this._bindEvents();
  }

  _initGL() {
    const gl = this.gl;
    this.meshProg = compileProgram(gl, VS_MESH, FS_MESH);
    this.lineProg = compileProgram(gl, VS_LINE, FS_LINE);

    // Build ground grid (-2..2)
    const gridVerts = [];
    for (let i = -4; i <= 4; i++) {
      const p = i * 0.5;
      gridVerts.push(p, 0, -2, p, 0, 2);
      gridVerts.push(-2, 0, p, 2, 0, p);
    }
    this.gridVao = gl.createVertexArray();
    gl.bindVertexArray(this.gridVao);
    const gBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, gBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(gridVerts), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    this.gridCount = gridVerts.length / 3;

    // Unit wireframe box for collision preview
    const b = [
      -0.5, 0, -0.5, 0.5, 0, -0.5, 0.5, 0, -0.5, 0.5, 0, 0.5,
      0.5, 0, 0.5, -0.5, 0, 0.5, -0.5, 0, 0.5, -0.5, 0, -0.5,
      -0.5, 1, -0.5, 0.5, 1, -0.5, 0.5, 1, -0.5, 0.5, 1, 0.5,
      0.5, 1, 0.5, -0.5, 1, 0.5, -0.5, 1, 0.5, -0.5, 1, -0.5,
      -0.5, 0, -0.5, -0.5, 1, -0.5, 0.5, 0, -0.5, 0.5, 1, -0.5,
      0.5, 0, 0.5, 0.5, 1, 0.5, -0.5, 0, 0.5, -0.5, 1, 0.5,
    ];
    this.boxVao = gl.createVertexArray();
    gl.bindVertexArray(this.boxVao);
    const bBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, bBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(b), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    this.boxCount = b.length / 3;
    gl.bindVertexArray(null);
  }

  _bindEvents() {
    let dragging = false;
    let lastX = 0;
    let lastY = 0;

    this.canvas.addEventListener("pointerdown", (e) => {
      dragging = true;
      lastX = e.clientX;
      lastY = e.clientY;
      this.canvas.setPointerCapture?.(e.pointerId);
    });
    this.canvas.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      lastX = e.clientX;
      lastY = e.clientY;
      this.camera.yaw -= dx * 0.01;
      this.camera.pitch = Math.max(-1.1, Math.min(1.25, this.camera.pitch + dy * 0.01));
    });
    window.addEventListener("pointerup", () => { dragging = false; });

    this.canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.camera.dist = Math.max(1.2, Math.min(9.0, this.camera.dist + e.deltaY * 0.003));
    }, { passive: false });

    this.canvas.addEventListener("dblclick", () => this.setCameraPreset("iso"));

    if (typeof ResizeObserver !== "undefined") {
      this._ro = new ResizeObserver(() => this._resize());
      this._ro.observe(this.canvas);
    }

    if (this.container) {
      this.container.addEventListener("contentvisibilityautostatechange", (ev) => {
        this.inViewport = !ev.skipped;
        this._syncLoop();
      });
      if (!("contentVisibility" in document.documentElement.style) && typeof IntersectionObserver !== "undefined") {
        const io = new IntersectionObserver((entries) => {
          this.inViewport = entries.some((en) => en.isIntersecting);
          this._syncLoop();
        });
        io.observe(this.container);
      }
    }
  }

  _resize() {
    if (!this.gl) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.floor(this.canvas.clientWidth * dpr));
    const h = Math.max(1, Math.floor(this.canvas.clientHeight * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
    }
  }

  setVisible(on) {
    this.visible = !!on;
    this._syncLoop();
  }

  _syncLoop() {
    const shouldRun = this.visible && this.inViewport && !!this.gl;
    if (shouldRun && !this.rafId) {
      this._resize();
      const tick = () => {
        if (!this.visible || !this.inViewport) {
          this.rafId = 0;
          return;
        }
        this._render();
        this.rafId = requestAnimationFrame(tick);
      };
      this.rafId = requestAnimationFrame(tick);
    } else if (!shouldRun && this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = 0;
    }
  }

  setCollisionBox(width, height) {
    this.collisionSize = {
      width: Math.max(0.2, Number(width) || 0.6),
      height: Math.max(0.3, Number(height) || 1.6),
    };
    this.camera.targetY = this.collisionSize.height * 0.5;
  }

  setCameraPreset(preset) {
    if (preset === "front") {
      this.camera.yaw = 0.0;
      this.camera.pitch = 0.15;
    } else if (preset === "side") {
      this.camera.yaw = Math.PI * 0.5;
      this.camera.pitch = 0.15;
    } else if (preset === "back") {
      this.camera.yaw = Math.PI;
      this.camera.pitch = 0.15;
    } else {
      this.camera.yaw = 0.55;
      this.camera.pitch = 0.32;
    }
  }

  setAnimation(mode) {
    this.animMode = mode || "idle";
    this.animTime = 0;
    this.lastFrameMs = performance.now();
  }
  setClips(clips) {
    this.clipsById.clear();
    if (Array.isArray(clips)) {
      for (const c of clips) {
        if (c && c.id) this.clipsById.set(String(c.id), c);
      }
    }
  }
  setPlaybackSpeed(speed) {
    const s = Number(speed);
    this.playbackSpeed = Number.isFinite(s) && s > 0 ? s : 1.0;
  }
  setPaused(on) {
    this.paused = !!on;
    this.lastFrameMs = performance.now();
  }
  setWireframe(on) { this.wireframe = !!on; }
  setShowCollision(on) { this.showCollision = !!on; }

  _disposeModel() {
    if (!this.gl || !this.modelData) return;
    const gl = this.gl;
    for (const tex of this.modelData.textures || []) {
      if (tex) gl.deleteTexture(tex);
    }
    for (const mesh of this.modelData.meshes || []) {
      for (const prim of mesh.primitives || []) {
        if (prim.vao) gl.deleteVertexArray(prim.vao);
        for (const buf of prim.buffers || []) gl.deleteBuffer(buf);
      }
    }
    this.modelData = null;
  }

  async loadGlb(url) {
    if (!this.gl) return { triangles: 0, vertices: 0, parts: [] };
    this._disposeModel();
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const buf = await res.arrayBuffer();
    const { json, bin } = parseGLB(buf);

    const gl = this.gl;
    const textures = [];
    for (const imgDef of json.images || []) {
      let tex = null;
      if (imgDef.bufferView != null) {
        const bv = json.bufferViews[imgDef.bufferView];
        const slice = bin.slice(bv.byteOffset || 0, (bv.byteOffset || 0) + bv.byteLength);
        const blob = new Blob([slice], { type: imgDef.mimeType || "image/png" });
        const bmp = await createImageBitmap(blob);
        tex = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, bmp);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        bmp.close?.();
      }
      textures.push(tex);
    }

    const materials = (json.materials || []).map((m) => {
      const pbr = m.pbrMetallicRoughness || {};
      const texIdx = pbr.baseColorTexture ? json.textures?.[pbr.baseColorTexture.index]?.source : null;
      return {
        baseColor: pbr.baseColorFactor || [0.85, 0.85, 0.85, 1.0],
        emissive: m.emissiveFactor || [0, 0, 0],
        tex: texIdx != null ? textures[texIdx] : null,
      };
    });

    let totalTris = 0;
    let totalVerts = 0;
    const meshes = (json.meshes || []).map((meshDef) => {
      const primitives = (meshDef.primitives || []).map((prim) => {
        const pos = readAccessor(json, bin, prim.attributes.POSITION);
        let nrm;
        if (prim.attributes.NORMAL != null) {
          nrm = readAccessor(json, bin, prim.attributes.NORMAL);
        } else {
          nrm = new Float32Array(pos.length);
          for (let i = 1; i < nrm.length; i += 3) nrm[i] = 1.0;
        }
        const uv = prim.attributes.TEXCOORD_0 != null ? readAccessor(json, bin, prim.attributes.TEXCOORD_0) : new Float32Array((pos.length / 3) * 2);
        const idx = prim.indices != null ? readAccessor(json, bin, prim.indices) : null;
        totalVerts += pos.length / 3;
        totalTris += idx ? idx.length / 3 : pos.length / 9;

        const buffers = [];
        const vao = gl.createVertexArray();
        gl.bindVertexArray(vao);
        const mkBuf = (loc, data, size) => {
          const b = gl.createBuffer();
          buffers.push(b);
          gl.bindBuffer(gl.ARRAY_BUFFER, b);
          gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
          gl.enableVertexAttribArray(loc);
          gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
        };
        mkBuf(0, pos, 3);
        mkBuf(1, nrm, 3);
        mkBuf(2, uv, 2);

        let ebo = null;
        let idxType = gl.UNSIGNED_SHORT;
        let count = pos.length / 3;
        if (idx) {
          ebo = gl.createBuffer();
          buffers.push(ebo);
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ebo);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
          idxType = idx instanceof Uint32Array ? gl.UNSIGNED_INT : idx instanceof Uint8Array ? gl.UNSIGNED_BYTE : gl.UNSIGNED_SHORT;
          count = idx.length;
        }
        gl.bindVertexArray(null);
        return { vao, buffers, ebo, idxType, count, material: materials[prim.material] || { baseColor: [0.85, 0.85, 0.85, 1], emissive: [0, 0, 0], tex: null } };
      });
      return { primitives };
    });

    const nodes = (json.nodes || []).map((n) => ({
      name: n.name || "",
      mesh: n.mesh,
      children: n.children || [],
      localMat: n.matrix ? new Float32Array(n.matrix) : mat4FromTRS(n.translation, n.rotation, n.scale),
    }));
    const sceneIdx = json.scene || 0;
    const rootNodes = json.scenes?.[sceneIdx]?.nodes || (nodes.length ? [0] : []);
    const parts = nodes.filter((n) => n.mesh != null && n.name).map((n) => n.name);

    this.modelData = { nodes, meshes, rootNodes, textures };
    return { triangles: Math.round(totalTris), vertices: Math.round(totalVerts), parts };
  }

  _nodeAnimTransform(name, t) {
    const clip = this.clipsById.get(this.animMode);
    if (clip && clip.tracks) {
      const kfs = clip.tracks[name];
      if (!Array.isArray(kfs) || kfs.length === 0) return null;
      const dur = Math.max(0.08, Number(clip.duration) || 1.0);
      const localT = clip.loop === false ? Math.min(t, dur) : (t % dur);
      const pos = evalVec3Channel(kfs, "position", null, localT);
      const rotDeg = evalVec3Channel(kfs, "rotation_deg", null, localT);
      const scl = evalVec3Channel(kfs, "scale", null, localT);
      let m = mat4Identity();
      if (pos) m = mat4Mul(m, mat4Translate(pos[0], pos[1], pos[2]));
      if (rotDeg) {
        const d2r = Math.PI / 180;
        if (rotDeg[2]) m = mat4Mul(m, mat4RotateZ(rotDeg[2] * d2r));
        if (rotDeg[1]) m = mat4Mul(m, mat4RotateY(rotDeg[1] * d2r));
        if (rotDeg[0]) m = mat4Mul(m, mat4RotateX(rotDeg[0] * d2r));
      }
      if (scl) m = mat4Mul(m, mat4Scale(scl[0], scl[1], scl[2]));
      return m;
    }

    if (this.animMode === "walk") {
      const sw = Math.sin(t * 8.0) * 0.65;
      if (name === "ArmL") return mat4RotateX(-sw);
      if (name === "ArmR") return mat4RotateX(sw);
      if (name === "LegL") return mat4RotateX(sw);
      if (name === "LegR") return mat4RotateX(-sw);
      if (name === "Root") return mat4Translate(0, Math.abs(Math.sin(t * 8.0)) * 0.04, 0);
    } else if (this.animMode === "jump") {
      const cycle = (t % 0.72) / 0.72;
      const inAir = cycle >= 0.12 && cycle < 0.76;
      const airPhase = inAir ? (cycle - 0.12) / 0.64 : 0;
      const arc = cycle < 0.12
        ? -0.10 * Math.sin((cycle / 0.12) * Math.PI)
        : (inAir ? Math.sin(airPhase * Math.PI) * 0.58 : -0.09 * Math.sin(((cycle - 0.76) / 0.24) * Math.PI));
      const airborne = inAir ? Math.sin(airPhase * Math.PI) : 0;
      if (name === "Root") return mat4Translate(0, arc, 0);
      if (name === "ArmR") return mat4Mul(mat4RotateZ(-0.28 * airborne), mat4RotateX(-2.82 * airborne + 0.55 * (1 - airborne)));
      if (name === "ArmL") return mat4Mul(mat4RotateZ(0.64 * airborne), mat4RotateX(0.76 * airborne - 0.35 * (1 - airborne)));
      if (name === "LegL") return mat4RotateX(-1.18 * airborne);
      if (name === "LegR") return mat4RotateX(0.76 * airborne);
      if (name === "Torso") return mat4Mul(mat4RotateZ(0.12 * airborne), mat4Mul(mat4RotateY(0.24 * airborne), mat4RotateX(0.24 * (1 - airborne) - 0.16 * airborne)));
      if (name === "Head") return mat4Mul(mat4RotateY(-0.17 * airborne), mat4RotateX(-0.22 * airborne));
    } else if (this.animMode === "swim") {
      const stroke = t * 6.5;
      const kick = Math.sin(t * 13.0) * 0.44;
      if (name === "Root") return mat4Mul(mat4Translate(0, 0.72 + Math.sin(stroke) * 0.04, -0.52), mat4Mul(mat4RotateZ(Math.sin(stroke) * 0.07), mat4RotateX(1.30)));
      if (name === "Head") return mat4RotateX(-0.92);
      if (name === "ArmL") return mat4Mul(mat4RotateZ(0.55 + Math.cos(stroke) * 0.35), mat4RotateX(-1.45 - Math.sin(stroke) * 1.15));
      if (name === "ArmR") return mat4Mul(mat4RotateZ(-0.55 + Math.cos(stroke) * 0.35), mat4RotateX(-1.45 + Math.sin(stroke) * 1.15));
      if (name === "LegL") return mat4RotateX(kick);
      if (name === "LegR") return mat4RotateX(-kick);
    } else if (this.animMode === "tread") {
      const bob = Math.sin(t * 3.9);
      const kick = Math.sin(t * 7.8) * 0.34;
      if (name === "Root") return mat4Mul(mat4Translate(0, 0.05 + bob * 0.05, 0), mat4Mul(mat4RotateZ(bob * 0.04), mat4RotateX(-0.08)));
      if (name === "Head") return mat4RotateX(0.07);
      if (name === "ArmL") return mat4Mul(mat4RotateZ(0.95 + Math.sin(t * 3.9) * 0.2), mat4RotateX(-0.48 - Math.cos(t * 3.9) * 0.18));
      if (name === "ArmR") return mat4Mul(mat4RotateZ(-0.95 - Math.cos(t * 3.9) * 0.2), mat4RotateX(-0.48 + Math.sin(t * 3.9) * 0.18));
      if (name === "LegL") return mat4RotateX(kick);
      if (name === "LegR") return mat4RotateX(-kick);
    } else if (this.animMode === "attack") {
      if (name === "ArmR") return mat4RotateX(-1.35 + Math.sin(t * 16.0) * 0.45);
      if (name === "Torso") return mat4RotateX(0.12);
    } else if (this.animMode === "hurt") {
      const recoil = Math.sin(Math.min(1, (t % 0.42) / 0.2) * Math.PI);
      if (name === "Torso") return mat4RotateX(-0.28 * recoil);
      if (name === "Head") return mat4RotateX(-0.2 * recoil);
    } else {
      if (name === "Root") return mat4Translate(0, Math.sin(t * 2.5) * 0.025, 0);
      if (name === "Head") return mat4RotateY(Math.sin(t * 1.4) * 0.08);
    }
    return null;
  }

  _render() {
    const gl = this.gl;
    this._resize();
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clearColor(0.16, 0.13, 0.10, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);

    const aspect = this.canvas.width / Math.max(1, this.canvas.height);
    const proj = mat4Perspective(0.75, aspect, 0.05, 50.0);
    const { yaw, pitch, dist, targetY } = this.camera;
    const eye = [
      Math.sin(yaw) * Math.cos(pitch) * dist,
      targetY + Math.sin(pitch) * dist,
      Math.cos(yaw) * Math.cos(pitch) * dist,
    ];
    const view = mat4LookAt(eye, [0, targetY, 0], [0, 1, 0]);

    // 1. Ground grid
    gl.useProgram(this.lineProg);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.lineProg, "uProj"), false, proj);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.lineProg, "uView"), false, view);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.lineProg, "uModel"), false, mat4Identity());
    gl.uniform4f(gl.getUniformLocation(this.lineProg, "uLineColor"), 0.45, 0.39, 0.33, 0.55);
    gl.bindVertexArray(this.gridVao);
    gl.drawArrays(gl.LINES, 0, this.gridCount);

    // 2. Collision box wireframe
    if (this.showCollision) {
      const { width, height } = this.collisionSize;
      const boxModel = new Float32Array([width, 0, 0, 0, 0, height, 0, 0, 0, 0, width, 0, 0, 0, 0, 1]);
      gl.uniformMatrix4fv(gl.getUniformLocation(this.lineProg, "uModel"), false, boxModel);
      gl.uniform4f(gl.getUniformLocation(this.lineProg, "uLineColor"), 0.83, 0.61, 0.22, 0.75);
      gl.bindVertexArray(this.boxVao);
      gl.drawArrays(gl.LINES, 0, this.boxCount);
    }

    // 3. Model nodes
    if (!this.modelData) return;
    const nowMs = performance.now();
    if (!this.lastFrameMs) this.lastFrameMs = nowMs;
    const dt = Math.min(0.1, Math.max(0, (nowMs - this.lastFrameMs) / 1000.0));
    this.lastFrameMs = nowMs;
    if (!this.paused) {
      this.animTime += dt * this.playbackSpeed;
    }
    const t = this.animTime;
    const activeClip = this.clipsById.get(this.animMode);
    const hurt = (activeClip?.fx?.hurt_flash || this.animMode === "hurt") ? 1.0 : 0.0;

    gl.useProgram(this.meshProg);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.meshProg, "uProj"), false, proj);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.meshProg, "uView"), false, view);
    gl.uniform1f(gl.getUniformLocation(this.meshProg, "uHurt"), hurt);

    const drawNode = (idx, parentWorld) => {
      const node = this.modelData.nodes[idx];
      if (!node) return;
      let local = node.localMat;
      const anim = this._nodeAnimTransform(node.name, t);
      if (anim) local = mat4Mul(local, anim);
      const world = mat4Mul(parentWorld, local);

      if (node.mesh != null) {
        const mesh = this.modelData.meshes[node.mesh];
        gl.uniformMatrix4fv(gl.getUniformLocation(this.meshProg, "uModel"), false, world);
        for (const prim of mesh.primitives) {
          const mat = prim.material;
          gl.uniform4fv(gl.getUniformLocation(this.meshProg, "uBaseColor"), mat.baseColor);
          gl.uniform3fv(gl.getUniformLocation(this.meshProg, "uEmissive"), mat.emissive);
          if (mat.tex) {
            gl.activeTexture(gl.TEXTURE0);
            gl.bindTexture(gl.TEXTURE_2D, mat.tex);
            gl.uniform1i(gl.getUniformLocation(this.meshProg, "uHasTex"), 1);
            gl.uniform1i(gl.getUniformLocation(this.meshProg, "uTex"), 0);
          } else {
            gl.uniform1i(gl.getUniformLocation(this.meshProg, "uHasTex"), 0);
          }
          gl.bindVertexArray(prim.vao);
          const mode = this.wireframe ? gl.LINES : gl.TRIANGLES;
          if (prim.ebo) gl.drawElements(mode, prim.count, prim.idxType, 0);
          else gl.drawArrays(mode, 0, prim.count);
        }
      }
      for (const ch of node.children) drawNode(ch, world);
    };

    for (const rootIdx of this.modelData.rootNodes) drawNode(rootIdx, mat4Identity());
    gl.bindVertexArray(null);
  }
}
