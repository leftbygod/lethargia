import * as THREE from './three.webgpu.min.js';
import { OrbitControls } from './OrbitControls.js';

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x151618);
const camera = new THREE.PerspectiveCamera(36, 1, 0.01, 2000);
const textures = new Map(), materials = new Map(), parts = [];
const bounds = new THREE.Box3();
let renderer, controls, device, gl, frame = 0, closed = false, ready = false, radius = 1;
const report = message => console.info('viewer:' + message);

function hardware(context) {
    const ext = context?.getExtension('WEBGL_debug_renderer_info');
    const name = ext && context.getParameter(ext.UNMASKED_RENDERER_WEBGL);
    if (!name || /swiftshader|llvmpipe|software|basic render|warp|microsoft basic|lavapipe|softpipe/i.test(name)) {
        return null;
    }
    return name;
}

async function startRenderer() {
    const options = { antialias: true, alpha: false };
    try {
        const adapter = await navigator.gpu?.requestAdapter({ powerPreference: 'high-performance' });
        if (adapter && adapter.info && !adapter.info.isFallbackAdapter &&
            !/swiftshader|software|llvmpipe|warp/i.test(adapter.info.architecture)) {
            device = await adapter.requestDevice();
            if (closed) return device.destroy();
            renderer = new THREE.WebGPURenderer({ ...options, device });
            await renderer.init();
            if (renderer.backend.isWebGPUBackend) return 'WebGPU ' + adapter.info.vendor;
        }
    } catch (error) {
        console.warn(error.message);
    }
    if (closed) return;
    renderer?.dispose();
    device?.destroy();
    device = null;
    const canvas = document.createElement('canvas');
    gl = canvas.getContext('webgl2', { ...options, failIfMajorPerformanceCaveat: true });
    const name = hardware(gl);
    if (!name) throw new Error('gpu');
    renderer = new THREE.WebGPURenderer({ ...options, canvas, context: gl, forceWebGL: true });
    await renderer.init();
    if (!renderer.backend.isWebGLBackend) throw new Error('gpu');
    return 'WebGL 2 ' + name;
}

let pulse = null, geometryKey = null, paused = false;
let settle = false;

function clearHighlight() {
    if (!pulse) return;
    cancelAnimationFrame(pulse.frame);
    for (const mesh of pulse.meshes) {
        scene.remove(mesh);
        mesh.material.dispose();
        if (mesh.userData.release) mesh.geometry.dispose();
    }
    for (const texture of pulse.retired) texture.dispose();
    pulse = null;
}
window.clearHighlight = () => {
    if (pulse) {
        clearHighlight();
        draw();
    }
};

function rangeKey(part) {
    return part.component + ':' + part.start + ':' + part.count;
}

function signature(mesh) {
    const material = mesh.material;
    return [material.map?.userData.source, material.opacity, material.alphaTest].join(':');
}

function highlightChanges(removed, added, previous, release = false) {
    if (!removed.size && !added.length) return;
    const meshes = [];
    const retired = new Set();
    function overlay(source, gone) {
        const material = new THREE.MeshBasicMaterial({
            color: gone ? 0xffae80 : 0x86dfff,
            transparent: true, opacity: 0.6, side: THREE.DoubleSide,
            depthWrite: false, polygonOffset: true, polygonOffsetFactor: -1,
            polygonOffsetUnits: -1, toneMapped: false
        });
        if (source.material.alphaTest) {
            material.map = source.material.map;
            material.alphaTest = source.material.alphaTest * material.opacity;
            if (gone && previous?.delete(material.map.userData.key)) retired.add(material.map);
        }
        const mesh = new THREE.Mesh(source.geometry, material);
        mesh.userData.removed = gone;
        mesh.userData.release = gone && release;
        mesh.renderOrder = 10;
        mesh.frustumCulled = false;
        scene.add(mesh);
        meshes.push(mesh);
    }
    for (const mesh of removed.values()) overlay(mesh, true);
    for (const mesh of added) overlay(mesh, false);
    const start = performance.now();
    pulse = { meshes, retired, frame: 0 };
    function fade(time) {
        if (!pulse || closed) return;
        const remaining = Math.min(1, 1 - (time - start) / 650);
        if (remaining <= 0) {
            clearHighlight();
        } else {
            for (const mesh of meshes) {
                mesh.material.opacity = 0.6 * remaining;
                if (mesh.material.map) mesh.material.alphaTest = 0.5 * mesh.material.opacity;
            }
            pulse.frame = requestAnimationFrame(fade);
        }
        draw();
    }
    pulse.frame = requestAnimationFrame(fade);
}

function clearParts(keep = false) {
    for (const part of parts) {
        scene.remove(part);
        if (!keep || !part.visible) part.geometry.dispose();
    }
    for (const material of materials.values()) material.dispose();
    materials.clear();
    parts.length = 0;
}

function readModel(buffer, highlight) {
    const length = new DataView(buffer).getUint32(0, true);
    const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, length)));
    let offset = 4 + Math.ceil(length / 4) * 4;
    function take(Type, count) {
        const data = new Type(buffer, offset, count);
        offset += data.byteLength;
        return data;
    }
    let geometry;
    if (meta.delta) {
        if (geometryKey !== meta.geometry) throw new Error('mesh');
    } else {
        const position = take(Float32Array, meta.vertices * 3).slice();
        const uv = meta.uv ? take(Float32Array, meta.vertices * 2).slice() : null;
        const indices = take(Uint32Array, meta.indices).slice();
        // WWMI uses Z up. Match the front view of the static preview.
        for (let i = 0; i < position.length; i += 3) {
            const y = position[i + 1];
            position[i] = -position[i];
            position[i + 1] = position[i + 2];
            position[i + 2] = y;
        }
        const point = new THREE.Vector3();
        bounds.makeEmpty();
        for (const index of indices) {
            point.fromArray(position, index * 3);
            if (!Number.isFinite(point.lengthSq()) || point.lengthSq() > 750000) throw new Error('mesh');
            bounds.expandByPoint(point);
        }
        radius = bounds.getBoundingSphere(new THREE.Sphere()).radius;
        if (!(radius > 0)) throw new Error('mesh');
        geometry = new THREE.BufferGeometry();
        geometry.setAttribute('position', new THREE.BufferAttribute(position, 3));
        if (uv) geometry.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
        geometry.setIndex(new THREE.BufferAttribute(indices, 1));
        geometry.computeVertexNormals();
    }
    const limit = gl ? gl.getParameter(gl.MAX_TEXTURE_SIZE) : device.limits.maxTextureDimension2D;
    if (meta.textures.some(t => Math.max(t.width, t.height) > limit)) {
        throw new Error('limit');
    }
    const anisotropy = Math.min(8, renderer.getMaxAnisotropy() || 1);
    const blended = new Set(meta.parts.filter(p => p.opacity < 1).map(p => p.material));
    const previous = availableTextures();
    const next = new Map();
    for (const { id, width, height, clip, key, reuse, source } of meta.textures) {
        if (reuse) {
            if (!previous.has(key)) throw new Error('mesh');
            next.set(id, previous.get(key));
            continue;
        }
        const data = take(Uint8Array, width * height * 4);
        const normalize = clip === 1 || clip === 2 || (!clip && blended.has(id));
        for (let i = 0; normalize && i < data.length; i += 4) {
            if (!clip) {
                // A WWMI diffuse alpha is often a shader parameter, not coverage.
                data[i + 3] = 255;
                continue;
            }
            const a = data[i + 3];
            const dark = data[i] < 14 && data[i + 1] < 14 && data[i + 2] < 14;
            const cut = clip && a === 0 && dark ||
                clip === 2 && a > 30 && a < 190 && !(data[i] | data[i + 1] | data[i + 2]);
            data[i + 3] = cut ? 0 : 255;
        }
        const texture = new THREE.DataTexture(data, width, height);
        texture.anisotropy = anisotropy;
        texture.userData.key = key;
        texture.userData.source = source;
        texture.userData.cutout = clip === 1 || clip === 2;
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
        texture.magFilter = THREE.LinearFilter;
        texture.minFilter = THREE.LinearMipmapLinearFilter;
        texture.generateMipmaps = true;
        texture.needsUpdate = true;
        next.set(id, texture);
    }
    if (offset !== buffer.byteLength) throw new Error('mesh');
    bindParts(meta, next, previous, geometry, highlight);
}

const spare = new Map();
function availableTextures() {
    return new Map([...textures.values()].map(t => [t.userData.key, t]).concat([...spare]));
}

window.restoreVariant = (generation, meta, highlight) => {
    if (closed) return;
    const previous = availableTextures();
    if (meta.geometry !== geometryKey || meta.textures.some(t => !previous.has(t.key))) {
        report('miss ' + generation);
        return;
    }
    const next = new Map();
    for (const texture of meta.textures) {
        next.set(texture.id, previous.get(texture.key));
    }
    bindParts(meta, next, previous, null, highlight);
    draw();
    report('updated ' + generation);
};

function bindParts(meta, next, previous, geometry, highlight) {
    for (const texture of next.values()) previous.delete(texture.userData.key);
    spare.clear();
    clearHighlight();
    const old = highlight ? new Map(parts.filter(mesh => mesh.visible).map(mesh =>
        [rangeKey(mesh.userData), { mesh, signature: signature(mesh), material: mesh.material }])) : null;
    const added = highlight ? [] : null;
    if (geometry) {
        clearParts(!!old);
        geometryKey = meta.geometry;
    } else {
        for (const material of materials.values()) material.dispose();
        materials.clear();
    }
    textures.clear();
    for (const [id, texture] of next) textures.set(id, texture);
    for (const [index, part] of meta.parts.entries()) {
        const key = part.material + ':' + part.opacity + ':' + part.masked;
        if (!materials.has(key)) {
            materials.set(key, new THREE.MeshStandardMaterial({
                color: part.material ? 0xffffff : 0xb5b7bc, side: THREE.DoubleSide,
                map: textures.get(part.material) ?? null,
                alphaTest: part.masked || textures.get(part.material)?.userData.cutout ? 0.5 : 0,
                roughness: 1, transparent: part.opacity < 1, opacity: part.opacity,
                depthWrite: part.opacity === 1
            }));
        }
        let mesh = parts[index];
        if (geometry) {
            const section = new THREE.BufferGeometry();
            section.setIndex(geometry.index);
            for (const [key, attr] of Object.entries(geometry.attributes)) section.setAttribute(key, attr);
            section.setDrawRange(part.first, part.count);
            mesh = new THREE.Mesh(section, materials.get(key));
            mesh.frustumCulled = false;
            scene.add(mesh);
            parts.push(mesh);
        } else {
            if (rangeKey(mesh.userData) !== rangeKey(part)) throw new Error('mesh');
            mesh.material = materials.get(key);
        }
        mesh.userData = part;
        mesh.visible = part.visible;
        if (old && mesh.visible) {
            const id = rangeKey(part);
            const prior = old.get(id);
            if (!prior || prior.signature !== signature(mesh)) added.push(mesh);
            if (prior && geometry) prior.mesh.geometry.dispose();
            old.delete(id);
        }
    }
    if (old) {
        const removed = new Map([...old].map(([id, value]) => [id, {
            geometry: value.mesh.geometry, material: value.material
        }]));
        if (paused || document.hidden) {
            if (geometry) for (const mesh of removed.values()) mesh.geometry.dispose();
        } else {
            highlightChanges(removed, added, previous, !!geometry);
        }
    }
    // Keep a small number of unused maps for switching back. Budget is
    // shared by active and idle textures; larger outfits evict old maps.
    let bytes = 0;
    for (const t of next.values()) bytes += t.image.width * t.image.height * 4;
    for (const [key, texture] of previous) {
        const size = texture.image.width * texture.image.height * 4;
        if (bytes + size <= 160 * 1024**2 && spare.size < 12) {
            spare.set(key, texture);
            bytes += size;
        } else {
            texture.dispose();
        }
    }
}

function lightScene() {
    const light = new THREE.DirectionalLight(0xffffff, 1.65);
    light.position.set(1, 3, 4);
    scene.add(new THREE.HemisphereLight(0xffffff, 0xe9e9ef, 2.45), light);
}

window.applyVisibility = (generation, active, highlight) => {
    if (closed) return;
    clearHighlight();
    const visible = new Set(active);
    const added = highlight ? [] : null;
    const removed = highlight ? new Map() : null;
    for (const part of parts) {
        const show = visible.has(part.userData.start);
        if (part.visible === show) continue;
        part.visible = show;
        if (highlight) {
            if (show) added.push(part);
            else removed.set(rangeKey(part.userData), part);
        }
    }
    if (highlight && !paused && !document.hidden) highlightChanges(removed, added);
    draw();
    report('updated ' + generation);
};

function draw() {
    if (closed || !ready || frame || paused || document.hidden) return;
    frame = requestAnimationFrame(() => {
        frame = 0;
        if (closed || paused || document.hidden) return;
        renderer.render(scene, camera);
        // The first visible submission can attach a new compositor surface.
        // Submit once more on the next animation frame, then return to idle.
        if (settle) {
            settle = false;
            draw();
        }
    });
}

function resize() {
    const width = Math.max(1, innerWidth), height = Math.max(1, innerHeight);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    // Cap the multisampled target on large/high-DPI windows. The texture
    // budget and the user-selected DDS quality remain independent.
    const scale = Math.min(devicePixelRatio, 1.5, Math.sqrt(1650000 / (width * height)));
    if (renderer.getPixelRatio() !== scale) renderer.setPixelRatio(scale);
    if (renderer.domElement.width !== Math.floor(width * scale) ||
        renderer.domElement.height !== Math.floor(height * scale)) {
        renderer.setSize(width, height);
    }
    draw();
}

// A Qt overlay can have occluded the first compositor submission. Refresh
// dimensions and request one frame after the host has revealed the view.
window.presentFrame = () => {
    if (closed || !ready || paused || document.hidden) return;
    settle = true;
    resize();
};

window.resetView = () => {
    if (!controls) return;
    bounds.getCenter(controls.target);
    const distance = radius * 1.1 / Math.sin(Math.atan(Math.tan(Math.PI / 10) * Math.min(1, camera.aspect)));
    camera.position.copy(controls.target).add(new THREE.Vector3(0, 0, distance));
    camera.near = radius / 500;
    camera.far = radius * 100;
    camera.updateProjectionMatrix();
    controls.update();
    draw();
};

window.disposeViewer = () => {
    if (closed) return;
    closed = true;
    cancelAnimationFrame(frame);
    window.removeEventListener('resize', resize);
    document.removeEventListener('visibilitychange', visibility);
    controls?.dispose();
    clearHighlight();
    clearParts();
    for (const texture of textures.values()) texture.dispose();
    scene.clear();
    textures.clear();
    for (const texture of spare.values()) texture.dispose();
    spare.clear();
    renderer?.dispose();
    device?.destroy();
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
    renderer?.domElement.remove();
    renderer = device = gl = controls = null;
    report('disposed');
};
window.addEventListener('pagehide', window.disposeViewer);

window.pauseViewer = value => {
    paused = value;
    visibility();
};

function visibility() {
    if (paused || document.hidden) {
        cancelAnimationFrame(frame);
        frame = 0;
        clearHighlight();
    } else {
        window.presentFrame();
    }
}

async function loadModel(path, highlight = false) {
    const response = await fetch(path);
    if (!response.ok) throw new Error('mesh');
    const buffer = await response.arrayBuffer();
    if (closed) return;
    readModel(buffer, highlight);
}

window.updateModel = async (generation, highlight) => {
    try {
        await loadModel('./model-' + generation + '.bin', highlight);
        if (closed) return;
        await renderer.renderAsync(scene, camera);
        if (!closed) report('updated ' + generation);
    } catch (error) {
        console.error(error.stack);
        if (!closed) report('mesh');
    }
};

async function start() {
    let backend;
    try {
        backend = await startRenderer();
        if (closed) return;
        renderer.onDeviceLost = () => { if (!closed) report('gpu'); };

        document.body.append(renderer.domElement);
    } catch (error) {
        console.error(error.message);
        return report('gpu');
    }
    try {
        await loadModel('./model.bin');
        if (closed) return;
        lightScene();
        controls = new OrbitControls(camera, renderer.domElement);
        controls.minDistance = radius * 0.04;
        controls.maxDistance = radius * 20;
        controls.addEventListener('change', draw);
        window.addEventListener('resize', resize);
        document.addEventListener('visibilitychange', visibility);
        resize();
        window.resetView();
        await renderer.renderAsync(scene, camera);
        if (closed) return;
        ready = true;
        report('ready ' + backend);
    } catch (error) {
        console.error(error.stack);
        if (!closed) report(error.message === 'limit' ? 'limit' : 'mesh');
    }
}
start();
