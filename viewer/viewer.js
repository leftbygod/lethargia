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

function clearParts() {
    for (const part of parts) {
        scene.remove(part);
        part.geometry.dispose();
    }
    for (const material of materials.values()) material.dispose();
    materials.clear();
    parts.length = 0;
}

function readModel(buffer) {
    const length = new DataView(buffer).getUint32(0, true);
    const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, length)));
    let offset = 4 + Math.ceil(length / 4) * 4;
    function take(Type, count) {
        const data = new Type(buffer, offset, count);
        offset += data.byteLength;
        return data;
    }
    const position = take(Float32Array, meta.vertices * 3);
    const uv = meta.uv ? take(Float32Array, meta.vertices * 2) : null;
    const indices = take(Uint32Array, meta.indices);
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
    const limit = gl ? gl.getParameter(gl.MAX_TEXTURE_SIZE) : device.limits.maxTextureDimension2D;
    if (meta.textures.some(t => Math.max(t.width, t.height) > limit)) {
        throw new Error('limit');
    }
    const anisotropy = Math.min(8, renderer.getMaxAnisotropy() || 1);
    const blended = new Set(meta.parts.filter(p => p.opacity < 1).map(p => p.material));
    const previous = new Map([...textures.values()].map(t => [t.userData.key, t]));
    const next = new Map();
    for (const { id, width, height, clip, key, reuse } of meta.textures) {
        if (reuse) {
            if (!previous.has(key)) throw new Error('mesh');
            next.set(id, previous.get(key));
            previous.delete(key);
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
        texture.userData.cutout = clip !== 0;
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
        texture.magFilter = THREE.LinearFilter;
        texture.minFilter = THREE.LinearMipmapLinearFilter;
        texture.generateMipmaps = true;
        texture.needsUpdate = true;
        next.set(id, texture);
    }
    if (offset !== buffer.byteLength) throw new Error('mesh');
    clearParts();
    for (const texture of previous.values()) texture.dispose();
    textures.clear();
    for (const [id, texture] of next) textures.set(id, texture);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(position, 3));
    if (uv) geometry.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    geometry.setIndex(new THREE.BufferAttribute(indices, 1));
    geometry.computeVertexNormals();
    for (const part of meta.parts) {
        const key = part.material + ':' + part.opacity;
        if (!materials.has(key)) {
            materials.set(key, new THREE.MeshStandardMaterial({
                color: part.material ? 0xffffff : 0xb5b7bc, side: THREE.DoubleSide,
                map: textures.get(part.material) ?? null,
                alphaTest: textures.get(part.material)?.userData.cutout ? 0.5 : 0,
                roughness: 1, transparent: part.opacity < 1, opacity: part.opacity,
                depthWrite: part.opacity === 1
            }));
        }
        const section = new THREE.BufferGeometry();
        section.setIndex(geometry.index);
        for (const [key, attr] of Object.entries(geometry.attributes)) section.setAttribute(key, attr);
        section.setDrawRange(part.first, part.count);
        const mesh = new THREE.Mesh(section, materials.get(key));
        mesh.frustumCulled = false;
        mesh.userData = part;
        scene.add(mesh);
        parts.push(mesh);
    }
}

function lightScene() {
    const light = new THREE.DirectionalLight(0xffffff, 1.65);
    light.position.set(1, 3, 4);
    scene.add(new THREE.HemisphereLight(0xffffff, 0xe9e9ef, 2.45), light);
}

function draw() {
    if (closed || !ready || frame) return;
    frame = requestAnimationFrame(() => {
        frame = 0;
        if (!closed) renderer.render(scene, camera);
    });
}

function resize() {
    const width = Math.max(1, innerWidth), height = Math.max(1, innerHeight);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
    draw();
}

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
    controls?.dispose();
    clearParts();
    for (const texture of textures.values()) texture.dispose();
    scene.clear();
    textures.clear();
    renderer?.dispose();
    device?.destroy();
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
    renderer?.domElement.remove();
    renderer = device = gl = controls = null;
    report('disposed');
};
window.addEventListener('pagehide', window.disposeViewer);

async function loadModel(path) {
    const response = await fetch(path);
    if (!response.ok) throw new Error('mesh');
    const buffer = await response.arrayBuffer();
    if (closed) return;
    readModel(buffer);
}

window.updateModel = async generation => {
    try {
        await loadModel('./model-' + generation + '.bin');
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
        renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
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
        resize();
        window.resetView();
        await renderer.renderAsync(scene, camera);
        // Give Chromium a paint and a compositor turn before revealing the canvas.
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        if (closed) return;
        ready = true;
        report('ready ' + backend);
    } catch (error) {
        console.error(error.stack);
        if (!closed) report(error.message === 'limit' ? 'limit' : 'mesh');
    }
}
start();
