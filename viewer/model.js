const views = new WeakMap();
const numbers = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const colors = { IfcWall: 0xd3d5d8, IfcWindow: 0x8db8dc, IfcDoor: 0xa8784c };
const orange = 0xe87319;

function append(parent, tag, value = "") {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
}

function quantity(part) {
    if (part.group === "IfcDoor") return "1 Stück";
    if (part.group === null) return "–";
    return part.area === null ? "Offen" : numbers.format(part.area) + " m²";
}

function checkboxes(container, items, update) {
    container.replaceChildren();
    for (const { id, name } of items) {
        const label = append(container, "label");
        const input = append(label, "input");
        input.type = "checkbox";
        input.addEventListener("change", () => update(id, input.checked));
        label.append(document.createTextNode(name));
    }
}

function passesFilters(state, part) {
    return (!state.storeys.size || state.storeys.has(part.storey)) &&
           (!state.types.size || state.types.has(part.type));
}

function isTarget(state, part) {
    return state.selected === null ? part.positions.includes(state.data.position) : state.selected === part.id;
}

function updateDetails(state) {
    const { root, data } = state;
    const details = root.querySelector(".model-details");
    details.hidden = !state.details;
    if (details.hidden) return;
    const list = root.querySelector(".parts-list");
    const scroll = list.scrollTop;
    list.replaceChildren();
    const table = append(list, "table");
    const header = table.createTHead().insertRow();
    for (const label of ["IFC-Typ", "Geschoss", "Menge", "Wandzuordnung"]) append(header, "th", label).scope = "col";
    const body = table.createTBody();
    const storeys = new Map(data.storeys.map(storey => [storey.id, storey.name]));
    for (const part of data.elements.filter(part => passesFilters(state, part))) {
        const row = body.insertRow();
        const button = append(row.insertCell(), "button", part.type);
        button.title = part.guid || `#${part.id}`;
        button.setAttribute("aria-pressed", String(part.id === state.selected));
        button.addEventListener("click", () => select(state, part.id));
        if (part.id === state.selected) row.dataset.selected = "";
        row.insertCell().textContent = storeys.get(part.storey) || "Ohne Geschoss";
        row.insertCell().textContent = quantity(part);
        row.insertCell().textContent = part.group === "IfcWall"
            ? (part.external === null ? "Offen" : part.external ? "Aussenwand" : "Innenwand") : "–";
    }
    list.scrollTop = scroll;
    const info = root.querySelector(".part-details");
    info.replaceChildren();
    const selected = data.elements.find(part => part.id === state.selected);
    if (!selected) return;
    append(info, "strong", selected.type + " · " + (storeys.get(selected.storey) || "Ohne Geschoss"));
    append(info, "p", "GUID " + (selected.guid || "fehlt"));
    append(info, "p", "Menge " + quantity(selected));
    const source = selected.source || selected.issue || (selected.group === "IfcDoor" ? "IFC-Bauteilzählung" : "");
    if (source) append(info, "p", source);
    if (selected.positions.length) append(info, "p", selected.positions.join(", "));
    if (!selected.mesh) append(info, "p", "Dieses Bauteil hat keine darstellbare 3D-Geometrie.");
}

function refresh(state) {
    let visible = 0;
    let uncertain = 0;
    let differentArea = 0;
    let noSurface = 0;
    const selecting = state.selected !== null || Boolean(state.data.position);
    for (const part of state.data.elements) {
        const inFilter = passesFilters(state, part);
        const target = inFilter && isTarget(state, part);
        const node = state.nodes.get(part.id);
        const side = state.selected === null ? state.data.side : "both";
        const isWall = part.group === "IfcWall";
        if (target) {
            visible++;
            if (isWall && part.wallFaces && part.external && part.inside === null && side !== "both") uncertain++;
            if (part.surfaceDeviation) differentArea++;
            if ((isWall && !part.wallFaces) || (part.group === "IfcWindow" && !part.windowSurface)) noSurface++;
        }
        if (!node) continue;
        const hasSurface = Boolean(part.wallFaces || part.windowSurface);
        node.pickable = inFilter && (state.mode !== "selection" || target);
        node.mesh.visible = node.pickable && !(state.mode === "selection" && hasSurface);
        node.mesh.material.opacity = selecting ? (target && !hasSurface ? .25 : .12) : 1;
        node.mesh.material.depthWrite = !selecting;
        node.mesh.material.transparent = selecting;
        node.mesh.material.needsUpdate = true;
        if (target && side !== node.side) {
            if (node.overlay) {
                state.scene.remove(node.overlay);
                node.overlay.geometry.dispose();
                node.overlay.material.dispose();
            }
            node.overlay = state.createOverlay(node, part, side);
            node.side = side;
            state.scene.add(node.overlay);
        }
        if (node.overlay) node.overlay.visible = target;
    }
    const label = state.root.querySelector(".position-highlight");
    const selected = state.data.elements.find(part => part.id === state.selected);
    const parts = [];
    if (selecting) {
        const count = visible === 1 ? "1 Bauteil" : visible + " Bauteile";
        parts.push((selected ? selected.type : state.data.position) + " · " + count + " im Filter");
    }
    if (state.mode === "selection" && !selecting) parts.push("Wählt eine Kostenposition oder ein Bauteil aus.");
    if (uncertain) parts.push(`${uncertain} Wände: Beide möglichen Flächen angezeigt, IFC-Seite offen.`);
    if (differentArea) parts.push(`${differentArea} Bauteile: Angezeigte Fläche und kalkulierte IFC-Menge können abweichen.`);
    if (noSurface) parts.push(`${noSurface} Bauteile: Flächengeometrie offen, Umriss wo verfügbar.`);
    label.textContent = parts.join(" ");
    state.root.querySelector(".reset-selection").hidden = state.selected === null;
    updateDetails(state);
    state.render();
}

function select(state, id) {
    state.selected = state.selected === id ? null : id;
    refresh(state);
    if (state.details) state.root.querySelector("tr[data-selected]")?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

async function scriptText(encoded) {
    const bytes = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
    return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).text();
}

let threePromise;
function loadThree(sources) {
    if (!threePromise) threePromise = (async () => {
        const core = await scriptText(sources["three.core.js"]);
        const text = await scriptText(sources["three.module.js"]);
        const coreUrl = URL.createObjectURL(new Blob([core], { type: "text/javascript" }));
        const url = URL.createObjectURL(new Blob([text.replaceAll("./three.core.js", coreUrl)], { type: "text/javascript" }));
        try {
            return await import(url);
        } finally {
            URL.revokeObjectURL(coreUrl);
            URL.revokeObjectURL(url);
        }
    })();
    return threePromise;
}

function setModel(state, THREE) {
    if (!state.root.isConnected) return;
    const viewport = state.root.querySelector(".viewport");
    const message = state.root.querySelector(".viewer-status");
    const meshes = state.data.elements.filter(part => part.mesh);
    if (!meshes.length) {
        message.textContent = "In dieser IFC-Datei ist keine darstellbare Geometrie vorhanden.";
        return;
    }
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    const canvas = renderer.domElement;
    canvas.setAttribute("aria-label", "3D-Modell");
    viewport.replaceChildren(canvas);
    const scene = state.scene = new THREE.Scene();
    scene.background = new THREE.Color(0xffffff);
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8c8c8c, 2));
    const light = new THREE.DirectionalLight(0xffffff, 2);
    light.position.set(20, 40, 30);
    scene.add(light);
    const model = new THREE.Group();
    const anchor = meshes[0].mesh.vertices[0];
    const coordinates = vertices => vertices.flatMap(([x, y, z]) => [x - anchor[0], z - anchor[2], anchor[1] - y]);
    const geometryFor = (data, index = data.faces.flat()) => {
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.Float32BufferAttribute(coordinates(data.vertices), 3));
        geometry.setIndex(index);
        geometry.computeVertexNormals();
        return geometry;
    };
    for (const part of meshes) {
        const geometry = geometryFor(part.mesh);
        const color = colors[part.group] ?? 0xb8babc;
        const material = new THREE.MeshStandardMaterial({ color, flatShading: true, side: THREE.DoubleSide });
        const mesh = new THREE.Mesh(geometry, material);
        mesh.userData.id = part.id;
        model.add(mesh);
        state.nodes.set(part.id, { mesh, side: null, overlay: null });
    }
    state.createOverlay = (node, part, side) => {
        let surface;
        const uncertain = part.wallFaces && part.external && part.inside === null && side !== "both";
        if (part.wallFaces) {
            const faceIndex = part.inside !== null && side !== "both"
                ? part.wallFaces[side === "inside" ? part.inside : 1 - part.inside] : part.wallFaces.flat();
            surface = geometryFor(part.mesh, faceIndex);
        } else if (part.windowSurface) {
            surface = geometryFor(part.windowSurface);
        }
        const overlay = surface
            ? new THREE.Mesh(surface, new THREE.MeshBasicMaterial({
                color: orange, side: THREE.DoubleSide, opacity: uncertain ? .52 : .85, transparent: true,
                polygonOffset: true, polygonOffsetFactor: -1, depthWrite: true,
            }))
            : new THREE.LineSegments(new THREE.EdgesGeometry(node.mesh.geometry),
                new THREE.LineBasicMaterial({ color: orange }));
        overlay.renderOrder = 2;
        return overlay;
    };
    scene.add(model);
    const bounds = new THREE.Box3().setFromObject(model).getBoundingSphere(new THREE.Sphere());
    const radius = Math.max(bounds.radius, .05);
    const camera = new THREE.PerspectiveCamera(45, 1, radius / 500, radius * 100);
    const orbit = new THREE.Spherical(radius * 3, 1.04, .7);
    state.render = () => {
        camera.position.setFromSpherical(orbit).add(bounds.center);
        camera.lookAt(bounds.center);
        renderer.render(scene, camera);
    };
    const resize = () => {
        const { clientWidth, clientHeight } = viewport;
        if (!clientWidth || !clientHeight) return;
        camera.aspect = clientWidth / clientHeight;
        camera.updateProjectionMatrix();
        renderer.setSize(clientWidth, clientHeight, false);
        state.render();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(viewport);
    state.dispose = () => {
        observer.disconnect();
        for (const { mesh, overlay } of state.nodes.values()) {
            mesh.geometry.dispose();
            mesh.material.dispose();
            overlay?.geometry.dispose();
            overlay?.material.dispose();
        }
        renderer.dispose();
        canvas.remove();
    };
    resize();
    refresh(state);

    let pointer;
    const ray = new THREE.Raycaster();
    canvas.addEventListener("pointerdown", event => {
        if (event.button !== 0) return;
        pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false };
        canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", event => {
        if (pointer?.id !== event.pointerId) return;
        const dx = event.clientX - pointer.x;
        const dy = event.clientY - pointer.y;
        if (!pointer.moved && Math.hypot(dx, dy) < 4) return;
        Object.assign(pointer, { x: event.clientX, y: event.clientY, moved: true });
        orbit.theta -= dx * .008;
        orbit.phi = THREE.MathUtils.clamp(orbit.phi - dy * .008, .1, Math.PI - .1);
        state.render();
    });
    canvas.addEventListener("pointerup", event => {
        if (pointer?.id !== event.pointerId) return;
        const moved = pointer.moved;
        pointer = undefined;
        if (moved) return;
        const rect = canvas.getBoundingClientRect();
        const position = new THREE.Vector2(2 * (event.clientX - rect.left) / rect.width - 1, 1 - 2 * (event.clientY - rect.top) / rect.height);
        ray.setFromCamera(position, camera);
        const visible = [...state.nodes.values()].filter(node => node.pickable).map(node => node.mesh);
        const matching = new Set(state.data.elements.filter(part => isTarget(state, part)).map(part => part.id));
        const hits = ray.intersectObjects(visible, false);
        const hit = hits.find(candidate => matching.has(candidate.object.userData.id)) ?? hits[0];
        select(state, hit?.object.userData.id ?? null);
    });
    canvas.addEventListener("pointercancel", () => { pointer = undefined; });
    canvas.addEventListener("wheel", event => {
        if (!event.ctrlKey) return;
        event.preventDefault();
        orbit.radius = THREE.MathUtils.clamp(orbit.radius * Math.exp(event.deltaY * .001), radius * .45, radius * 10);
        state.render();
    }, { passive: false });
    message.textContent = "Klick zum Auswählen · Ziehen zum Drehen · Strg + Mausrad zum Zoomen";
}

function bindControls(state) {
    const { root, data } = state;
    const storeys = [...data.storeys];
    if (data.elements.some(part => part.storey === null)) storeys.push({ id: null, name: "Ohne Geschoss" });
    const filter = (items, source, selector) => checkboxes(root.querySelector(selector), source, (id, enabled) => {
        if (enabled) items.add(id);
        else items.delete(id);
        refresh(state);
    });
    filter(state.storeys, storeys, ".storeys");
    const types = [...new Set(data.elements.map(part => part.type))].sort();
    filter(state.types, types.map(type => ({ id: type, name: type })), ".types");
    root.querySelector(".storey-menu").hidden = !storeys.length;
    root.querySelector(".type-menu").hidden = !types.length;
    root.querySelector(".mode").value = "all";
    root.querySelector(".mode").onchange = event => {
        state.mode = event.target.value;
        refresh(state);
    };
    root.querySelector(".reset-selection").onclick = () => select(state, null);
    const details = root.querySelector(".toggle-details");
    details.setAttribute("aria-expanded", "false");
    details.textContent = "Modelldetails anzeigen";
    details.onclick = () => {
        state.details = !state.details;
        details.setAttribute("aria-expanded", String(state.details));
        details.textContent = state.details ? "Modelldetails schliessen" : "Modelldetails anzeigen";
        updateDetails(state);
    };
}

export default function ({ parentElement, data }) {
    const root = parentElement.querySelector(".viewer");
    let state = views.get(root);
    if (!state || state.model !== data.model) {
        state?.dispose?.();
        state = {
            root, model: data.model, data, nodes: new Map(), selected: null, mode: "all", details: false,
            storeys: new Set(), types: new Set(), render: () => {},
        };
        views.set(root, state);
        bindControls(state);
        const newState = state;
        const message = root.querySelector(".viewer-status");
        if (data.sources) {
            loadThree(data.sources).then(THREE => {
                if (views.get(root) === newState) setModel(newState, THREE);
            }).catch(error => {
                console.error(error);
                message.textContent = "3D-Darstellung konnte nicht geladen werden. Die Modelldetails sind verfügbar.";
            });
        } else {
            message.textContent = "Die lokale Three.js-Datei fehlt. Die Modelldetails sind verfügbar.";
        }
    }
    if (state.data.position !== data.position) state.selected = null;
    state.data = data;
    refresh(state);
    return () => requestAnimationFrame(() => {
        if (!root.isConnected) {
            state.dispose?.();
            views.delete(root);
        }
    });
}
