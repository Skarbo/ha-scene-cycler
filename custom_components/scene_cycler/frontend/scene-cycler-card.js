/*
 * Scene Cycler dashboard card and the scene-cycler-controls card feature. Served and registered
 * by the scene_cycler integration; plain JavaScript with no build step. Both read one cycle from
 * that cycle's scene select and drive it with the integration's next_scene, previous_scene and
 * go_to_scene actions. Administrators can edit the card's cycle with add_scene, remove_scene and
 * move_scene.
 */
const DOMAIN = "scene_cycler";
const CARD = "scene-cycler-card";
const EDITOR = "scene-cycler-card-editor";
const LAYOUTS = ["list", "grid", "button"];
// Content options; all default to shown, and the editor stores only the ones turned off.
const TOGGLES = ["show_name", "show_icon", "show_index", "show_edit", "show_previous", "show_next"];
const HOLD_MS = 500;
// The integration loads this file as /scene_cycler/scene-cycler-card.js?v=<content hash>.
const VERSION = new URL(import.meta.url).searchParams.get("v") || "dev";

const escapeHtml = (text) =>
  String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/** Device IDs of every Scene Cycler cycle, in registry order. */
function cycleDevices(hass) {
  const ids = new Set();
  for (const entity of Object.values(hass.entities || {})) {
    if (entity.platform === DOMAIN && entity.device_id) ids.add(entity.device_id);
  }
  return [...ids];
}

/** The cycle device's scene select entity ID. */
function cycleSelect(hass, deviceId) {
  return Object.values(hass.entities || {}).find(
    (entity) => entity.platform === DOMAIN && entity.device_id === deviceId && entity.entity_id.startsWith("select."),
  )?.entity_id;
}

const usable = (state) => state && state.state !== "unavailable";

const fire = (node, type, detail) => node.dispatchEvent(new CustomEvent(type, { detail, bubbles: true, composed: true }));

/** Navigate inside the Home Assistant frontend. */
function navigate(path) {
  history.pushState(null, "", path);
  window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
}

class SceneCyclerCard extends HTMLElement {
  static version = VERSION;

  static async getConfigElement() {
    await loadHaForm();
    return document.createElement(EDITOR);
  }

  static getStubConfig(hass) {
    const [device] = cycleDevices(hass);
    return device ? { device, layout: "list" } : { layout: "list" };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._pending = undefined;
    this._editing = false;
  }

  setConfig(config) {
    if (config.layout === "compact") {
      throw new Error(
        "layout: compact was removed. Use a tile card with the Scene Cycler: Previous and Next feature, or layout list, grid or button.",
      );
    }
    if (config.layout && !LAYOUTS.includes(config.layout)) {
      throw new Error(`layout must be one of: ${LAYOUTS.join(", ")}`);
    }
    if (this._config?.device !== config.device) {
      this._ruleDraft = undefined;
      this._ruleError = undefined;
      this._rulesOpen = false;
      this._editing = false;
    }
    this._config = { layout: "list", ...config };
    this._entitiesRef = undefined;
    this._signature = undefined;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    const layout = this._config?.layout;
    if (layout === "button") return 2;
    const scenes = this._hass?.states[this._select]?.attributes.scene_entity_ids || [];
    return 2 + (layout === "grid" ? Math.ceil(scenes.length / 3) * 2 : Math.ceil(scenes.length / 2));
  }

  getGridOptions() {
    if (this._config?.layout === "button") return { columns: 3, rows: 2, min_columns: 2, min_rows: 2 };
    return { columns: 12, rows: "auto", min_columns: 4 };
  }

  /** The cycle's select, looked up again only when the entity registry or the device changes. */
  _lookup(hass, deviceId) {
    if (hass.entities !== this._entitiesRef || deviceId !== this._lookupDevice) {
      this._entitiesRef = hass.entities;
      this._lookupDevice = deviceId;
      this._select = deviceId ? cycleSelect(hass, deviceId) : undefined;
    }
    return this._select;
  }

  _render() {
    const hass = this._hass;
    const config = this._config;
    if (!hass || !config) return;
    const device = config.device ? hass.devices?.[config.device] : undefined;
    const select = this._lookup(hass, config.device);
    const state = select ? hass.states[select] : undefined;
    // Only rebuild when something the card shows has changed.
    const sceneStates = (state?.attributes.scene_entity_ids || []).map((id) => {
      const scene = hass.states[id];
      return [scene?.attributes.friendly_name, scene?.attributes.icon];
    });
    const signature = JSON.stringify([
      config, device?.name, device?.name_by_user, select, state, sceneStates, hass.user?.is_admin, this._pending, this._editing,
      Boolean(this._ruleDraft), this._ruleDraft?.start_mode, this._ruleDraft?.time_rules.length,
      this._ruleDraft?.illuminance_rules.length, this._ruleDraft?.sun_rules.length, this._ruleError,
    ]);
    if (signature === this._signature) return;
    this._signature = signature;

    const focused = this.shadowRoot.activeElement?.dataset.key;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>${this._body(config, device, state)}`;
    for (const element of this.shadowRoot.querySelectorAll("[data-key]")) {
      if (element.dataset.action) this._bindAction(element);
      else element.addEventListener("click", () => this._press(element));
    }
    this._placePicker(select, state);
    this._bindRules();
    if (focused) this.shadowRoot.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus();
  }

  /**
   * The scene picker of the edit mode, an ha-form with one entity field. One element is kept and moved
   * into each new render, so an open picker survives state updates.
   */
  _placePicker(select, state) {
    const slot = this.shadowRoot.querySelector(".add-slot");
    if (!slot || !customElements.get("ha-form")) return;
    if (!this._picker) {
      this._picker = document.createElement("ha-form");
      this._picker.computeLabel = () => "Add scene";
      this._picker.data = {};
      this._picker.addEventListener("value-changed", (ev) => {
        ev.stopPropagation();
        const scene = ev.detail.value?.scene;
        this._picker.data = {};
        if (scene) this._call("add", "add_scene", { entity_id: this._select, scene });
      });
    }
    const ids = state?.attributes.scene_entity_ids || [];
    this._picker.hass = this._hass;
    this._picker.schema = [{ name: "scene", selector: { entity: { filter: { domain: "scene" }, exclude_entities: ids } } }];
    this._picker.disabled = !usable(state) || Boolean(this._pending);
    slot.appendChild(this._picker);
  }

  _body(config, device, select) {
    if (!config.device) return this._message("Choose a Scene Cycler cycle in the card editor.");
    if (!device || !this._select) return this._message("This Scene Cycler cycle was not found.");
    const show = (option) => config[option] !== false;
    const name = config.name || device.name_by_user || device.name || "Scene cycle";
    const icon = config.icon || select?.attributes.icon || "mdi:palette-swatch";
    const available = usable(select);
    const ids = select?.attributes.scene_entity_ids || [];
    const options = select?.attributes.options || [];
    const label = (i) => options[i] ?? this._hass.states[ids[i]]?.attributes.friendly_name ?? ids[i];
    const current = ids.indexOf(select?.attributes.scene_entity_id);
    const sceneText = !available ? "Unavailable" : current >= 0 ? label(current) : select?.attributes.off_step_active ? "Off" : "No scene yet";
    const locked = !available;
    // Scene controls stay disabled while one of the card's own actions runs.
    const off = locked || this._pending ? "disabled" : "";
    const admin = Boolean(this._hass.user?.is_admin) && show("show_edit");
    const titles = `
      <div class="titles">
        ${show("show_name") ? `<div class="name">${escapeHtml(name)}</div>` : ""}
        <div class="scene"><span class="current">${escapeHtml(sceneText)}</span></div>
      </div>`;
    const iconHtml = show("show_icon") ? `<ha-icon class="cycle-icon" icon="${escapeHtml(icon)}"></ha-icon>` : "";

    if (config.layout === "button") {
      return `
        <ha-card class="button ${locked ? "locked" : ""} ${this._pending ? "pending" : ""}" data-key="button" data-action="button"
          role="button" tabindex="0" aria-label="${escapeHtml(name)}: ${escapeHtml(sceneText)}" ${this._pending ? 'aria-busy="true"' : ""}>
          ${iconHtml}${titles}
        </ha-card>`;
    }

    // Only administrators can open the scene editor and the device page, and edit the scene list.
    const editing = admin && this._editing;
    const editButton = (i) =>
      admin && !editing && ids[i]
        ? `<button class="icon edit" data-key="edit-${i}" data-scene="${escapeHtml(ids[i])}" aria-label="Edit ${escapeHtml(label(i))}" title="Edit scene"><ha-icon icon="mdi:pencil"></ha-icon></button>`
        : "";
    const header = `
      <div class="header">
        <div class="main" data-key="header" data-action="header" role="button" tabindex="0" aria-label="${escapeHtml(name)}">
          ${iconHtml}${titles}
        </div>
        ${
          admin
            ? `<button class="icon manage ${editing ? "on" : ""}" data-key="manage" aria-pressed="${editing}"
                aria-label="${editing ? "Done editing scenes" : "Edit scenes"}" title="${editing ? "Done" : "Edit scenes"}">
                <ha-icon icon="${editing ? "mdi:check" : "mdi:playlist-edit"}"></ha-icon></button>
              <button class="icon device" data-key="device" aria-label="Device settings" title="Device settings"><ha-icon icon="mdi:cog"></ha-icon></button>`
            : ""
        }
      </div>`;
    let scenes;
    if (editing) {
      // Edit mode: move and remove buttons per scene, and a picker to add one; the cycle keeps one scene.
      const button = (key, i, buttonIcon, text, disabled) =>
        `<button class="icon" data-key="${key}-${i}" data-scene="${escapeHtml(ids[i])}" ${off || disabled ? "disabled" : ""}
          aria-label="${text} ${escapeHtml(label(i))}" title="${text}"><ha-icon icon="${buttonIcon}"></ha-icon></button>`;
      const rows = ids
        .map(
          (id, i) => `
          <li class="edit-row">
            <span class="index">${i + 1}</span><span class="label" title="${escapeHtml(id)}">${escapeHtml(label(i))}</span>
            ${button("up", i, "mdi:arrow-up", "Move up", i === 0)}
            ${button("down", i, "mdi:arrow-down", "Move down", i === ids.length - 1)}
            ${button("remove", i, "mdi:delete-outline", "Remove", ids.length < 2)}
          </li>`,
        )
        .join("");
      return `
      <ha-card class="${config.layout} editing ${locked ? "locked" : ""}">
        ${header}
        <div class="body">${this._rules(select, admin)}<ol class="scenes edit">${rows}</ol><div class="add-slot"></div></div>
      </ha-card>`;
    }
    if (config.layout === "grid") {
      const cells = ids
        .map(
          (id, i) => `
          <li><button class="tile ${i === current ? "active" : ""}" data-key="scene-${i}" data-scene="${escapeHtml(id)}" ${off}
              ${i === current ? 'aria-current="true"' : ""} title="${escapeHtml(label(i))}">
            ${show("show_index") ? `<span class="index">${i + 1}</span>` : ""}
            <ha-icon icon="${escapeHtml(this._hass.states[id]?.attributes.icon || "mdi:palette")}"></ha-icon>
            <span class="label">${escapeHtml(label(i))}</span>
          </button>${editButton(i)}</li>`,
        )
        .join("");
      scenes = `<ol class="tiles">${cells}</ol>`;
    } else {
      const rows = ids
        .map(
          (id, i) => `
          <li><button class="row ${i === current ? "active" : ""}" data-key="scene-${i}" data-scene="${escapeHtml(id)}" ${off} ${i === current ? 'aria-current="true"' : ""}>
            ${show("show_index") ? `<span class="index">${i + 1}</span>` : ""}<span class="label">${escapeHtml(label(i))}</span>
            ${i === current ? '<ha-icon icon="mdi:check"></ha-icon>' : ""}
          </button>${editButton(i)}</li>`,
        )
        .join("");
      scenes = `<ol class="scenes">${rows}</ol>`;
    }
    const stepButton = (step, stepIcon, text) =>
      `<button class="step ${this._pending === step ? "pending" : ""}" data-key="${step}" ${off} aria-label="${text}" title="${text}"><ha-icon icon="${stepIcon}"></ha-icon><span>${text}</span></button>`;
    const steps =
      show("show_previous") || show("show_next")
        ? `<div class="steps">
            ${show("show_previous") ? stepButton("previous", "mdi:skip-previous", "Previous") : ""}
            ${show("show_next") ? stepButton("next", "mdi:skip-next", "Next") : ""}
          </div>`
        : "";
    return `
      <ha-card class="${config.layout} ${locked ? "locked" : ""}">
        ${header}
        <div class="body">${this._rules(select, admin)}${scenes}</div>
        ${steps}
      </ha-card>`;
  }

  /** Rules are a single draft: edits never activate scenes and Save applies them together. */
  _rules(state, admin) {
    const stored = state?.attributes.starting_scene;
    if (!stored) return "";
    const draft = admin ? this._ruleDraft : undefined;
    const values = draft || stored;
    const names = { default: "Scene cycle", time: "Time-based", illuminance: "Illuminance-based", sun: "Sun elevation-based" };
    const mode = values.start_mode;
    const rules = values[`${mode}_rules`] || [];
    const ids = state.attributes.scene_entity_ids || [];
    const label = (id) => state.attributes.options?.[ids.indexOf(id)] || this._hass.states[id]?.attributes.friendly_name || id;
    const options = (items, selected) => items.map(([value, name]) =>
      `<option value="${escapeHtml(value)}" ${value === selected ? "selected" : ""}>${escapeHtml(name)}</option>`).join("");
    const disabled = this._pending ? "disabled" : "";
    const rows = rules.map((rule, i) => {
      const key = mode === "time" ? "time" : "minimum";
      if (draft) return `<div class="rule-row">
        <label>${mode === "time" ? "From" : mode === "sun" ? "Minimum elevation" : "Minimum lux"}<input data-rule="${i}" data-field="${key}" type="${mode === "time" ? "time" : "number"}"
          ${mode === "time" ? 'step="1"' : mode === "sun" ? 'min="-90" max="90" step="any"' : 'min="0" step="any"'} value="${escapeHtml(rule[key])}" required ${disabled}></label>
        <label>Scene<select data-rule="${i}" data-field="scene" ${disabled}>${options(ids.map(id => [id, label(id)]), rule.scene)}</select></label>
        <button class="icon" data-rule-remove="${i}" aria-label="Remove rule ${i + 1}" ${disabled}><ha-icon icon="mdi:delete-outline"></ha-icon></button>
      </div>`;
      const next = rules[(i + 1) % rules.length];
      const range = mode === "time" ? `${rule.time.slice(0, 5)}<small>Until ${next.time.slice(0, 5)}</small>`
        : `${rule.minimum} ${mode === "sun" ? "°" : "lx"}<small>${i + 1 < rules.length ? `Below ${next.minimum} ${mode === "sun" ? "°" : "lx"}` : "And above"}</small>`;
      return `<div class="rule-row"><span>${range}</span><span class="rule-scene">${escapeHtml(label(rule.scene))}</span></div>`;
    }).join("");
    const sensor = values.illuminance_sensor;
    const sensors = Object.entries(this._hass.states).filter(([id, state]) => id.startsWith("sensor.") && state.attributes.unit_of_measurement === "lx")
      .map(([id, state]) => [id, state.attributes.friendly_name || id]);
    if (sensor && !sensors.some(([id]) => id === sensor)) sensors.push([sensor, sensor]);
    return `<details class="rules" ${draft || this._rulesOpen ? "open" : ""}>
      <summary>${escapeHtml(names[mode] || "Scene cycle")}</summary>
      <div class="rule-content">
        <p class="hint">Used when position is unknown or controlled lights are off.</p>
        ${draft ? `<label>Mode<select data-setting="start_mode" ${disabled}>${options(Object.entries(names), mode)}</select></label>` : ""}
        ${mode === "illuminance" ? draft
          ? `<label>Illuminance sensor<select data-setting="illuminance_sensor" required ${disabled}>${options([["", "Choose a sensor"], ...sensors], sensor)}</select></label>`
          : `<p class="hint">${escapeHtml(this._hass.states[sensor]?.attributes.friendly_name || sensor || "No sensor")}</p>` : ""}
        ${rows}
        ${mode !== "default" ? `<p class="hint">${mode === "sun" ? "Minimum sun elevation in degrees. Below the first minimum or when the sun is unavailable, use the first scene." : mode === "illuminance" ? "Minimum lux: 0 Night, 50 Relax, 300 Energize. Below the first minimum or when the sensor is unavailable, use the first scene." : "Each time slot lasts until the next, including overnight. Without rules, use the first scene."}</p>` : '<p class="hint">Start with the first scene, then cycle in order.</p>'}
        ${this._ruleError ? `<p class="rule-error" role="alert">${escapeHtml(this._ruleError)}</p>` : ""}
        ${admin ? `<div class="rule-actions">${draft
          ? `${mode !== "default" ? `<button data-rule-action="add" ${disabled}>Add rule</button>` : ""}<button data-rule-action="cancel" ${disabled}>Cancel</button><button data-rule-action="save" ${disabled}>Save</button>`
          : `<button data-rule-action="edit" ${disabled}>Edit mode and rules</button>`}</div>` : ""}
      </div></details>`;
  }

  _bindRules() {
    const root = this.shadowRoot;
    root.querySelector("details.rules")?.addEventListener("toggle", (ev) => { this._rulesOpen = ev.target.open; });
    root.querySelectorAll("[data-setting], [data-field]").forEach(input => input.addEventListener("change", () => {
      if (input.dataset.setting) {
        this._ruleDraft[input.dataset.setting] = input.value;
        if (input.dataset.setting === "start_mode") this._render();
      } else {
        const mode = this._ruleDraft.start_mode;
        this._ruleDraft[`${mode}_rules`][Number(input.dataset.rule)][input.dataset.field] =
          input.dataset.field === "minimum" && input.value !== "" ? Number(input.value) : input.value;
      }
    }));
    root.querySelectorAll("[data-rule-remove]").forEach(button => button.addEventListener("click", () => {
      this._ruleDraft[`${this._ruleDraft.start_mode}_rules`].splice(Number(button.dataset.ruleRemove), 1);
      this._render();
    }));
    root.querySelectorAll("[data-rule-action]").forEach(button => button.addEventListener("click", async () => {
      const action = button.dataset.ruleAction;
      this._ruleError = undefined;
      if (action === "edit") {
        this._ruleDraft = JSON.parse(JSON.stringify(this._hass.states[this._select].attributes.starting_scene));
      } else if (action === "cancel") this._ruleDraft = undefined;
      else if (action === "add") {
        const mode = this._ruleDraft.start_mode;
        this._ruleDraft[`${mode}_rules`].push({ [mode === "time" ? "time" : "minimum"]: mode === "time" ? "" : "", scene: this._hass.states[this._select].attributes.scene_entity_ids[0] });
      } else if (action === "save") {
        if ([...root.querySelectorAll(".rules input, .rules select")].some(input => !input.reportValidity())) return;
        await this._call("rules", "set_starting_scene", { entity_id: this._select, ...this._ruleDraft });
        return;
      }
      this._render();
    }));
  }

  _message(text) {
    return `<ha-card><div class="message">${escapeHtml(text)}</div></ha-card>`;
  }

  /** Tap and hold on the header or the button layout, like Home Assistant's own cards. */
  _bindAction(element) {
    let timer;
    let held = false;
    let start;
    const cancel = () => {
      clearTimeout(timer);
      timer = undefined;
    };
    element.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      held = false;
      start = [ev.clientX, ev.clientY];
      cancel();
      timer = setTimeout(() => {
        timer = undefined;
        held = true;
        this._action(element.dataset.action, "hold");
      }, HOLD_MS);
    });
    element.addEventListener("pointermove", (ev) => {
      if (timer && Math.hypot(ev.clientX - start[0], ev.clientY - start[1]) > 10) cancel();
    });
    element.addEventListener("pointercancel", cancel);
    element.addEventListener("pointerleave", cancel);
    element.addEventListener("contextmenu", (ev) => ev.preventDefault());
    element.addEventListener("click", () => {
      cancel();
      if (held) {
        held = false;
        return;
      }
      this._action(element.dataset.action, "tap");
    });
    element.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      ev.preventDefault();
      this._action(element.dataset.action, "tap");
    });
  }

  /**
   * Header: tap opens the select's more-info, hold does nothing. Button layout: tap runs Next,
   * hold opens more-info. A configured tap_action or hold_action replaces the default.
   */
  _action(target, action) {
    const config = this._config;
    const button = target === "button";
    if (action === "tap" && button && !config.tap_action) {
      if (!this._pending && usable(this._hass.states[this._select])) this._call("next", "next_scene", { entity_id: this._select });
      return;
    }
    const actionConfig = {
      entity: this._select,
      tap_action: config.tap_action || { action: "more-info" },
      hold_action: config.hold_action || { action: button ? "more-info" : "none" },
    };
    if (actionConfig[`${action}_action`].action === "none") return;
    fire(this, "hass-action", { config: actionConfig, action });
  }

  _press(button) {
    const key = button.dataset.key;
    const [step, index] = key.split("-");
    if (key === "next" || key === "previous") {
      this._call(key, `${key}_scene`, { entity_id: this._select });
    } else if (key === "manage") {
      this._toggleEditing();
    } else if (step === "up" || step === "down") {
      // Positions count from 1; index is the scene's current 0-based place.
      const position = Number(index) + (step === "up" ? 0 : 2);
      this._call(key, "move_scene", { entity_id: this._select, scene: button.dataset.scene, position });
    } else if (step === "remove") {
      this._call(key, "remove_scene", { entity_id: this._select, scene: button.dataset.scene });
    } else if (key === "device") {
      navigate(`/config/devices/device/${encodeURIComponent(this._config.device)}`);
    } else if (key.startsWith("edit-")) {
      this._edit(button.dataset.scene);
    } else {
      this._call(key, "go_to_scene", { entity_id: this._select, scene: button.dataset.scene });
    }
  }

  /** Switch the scene list's edit mode; the scene picker needs Home Assistant's form elements. */
  async _toggleEditing() {
    if (!this._editing) await loadHaForm();
    this._editing = !this._editing;
    this._render();
  }

  /**
   * Open a scene for editing. Scenes made in the UI (scenes.yaml) carry an `id` attribute and open
   * in the scene editor; others open their more-info dialog, whose settings show why they can't be edited.
   */
  _edit(entityId) {
    const sceneId = this._hass.states[entityId]?.attributes.id;
    if (sceneId === undefined || sceneId === null) {
      fire(this, "hass-more-info", { entityId });
      return;
    }
    navigate(`/config/scene/edit/${encodeURIComponent(sceneId)}`);
  }

  /** Run one of the integration's actions; the card's scene controls stay disabled until it returns. */
  async _call(key, service, data) {
    if (this._pending) return;
    this._pending = key;
    this._render();
    try {
      await this._hass.callService(DOMAIN, service, data);
      if (key === "rules") this._ruleDraft = undefined;
    } catch (err) {
      if (key === "rules") this._ruleError = err?.message || String(err);
      fire(this, "hass-notification", { message: err?.message || String(err) });
    } finally {
      this._pending = undefined;
      this._render();
    }
  }
}

const LAYOUT_OPTIONS = [
  { value: "list", label: "List: every scene in order; tap one to go to it" },
  { value: "grid", label: "Grid: a button with its icon for each scene" },
  { value: "button", label: "Button: tap for Next, hold for details" },
];
const cardSchema = (layout) => [
  { name: "device", required: true, selector: { device: { filter: { integration: DOMAIN } } } },
  { name: "layout", selector: { select: { mode: "dropdown", options: LAYOUT_OPTIONS } } },
  {
    name: "",
    type: "grid",
    schema: [
      { name: "name", selector: { text: {} } },
      { name: "icon", selector: { icon: { placeholder: "mdi:palette" } } },
    ],
  },
  {
    name: "content",
    type: "expandable",
    flatten: true,
    iconPath: "M3,3H21V5H3V3M3,7H15V9H3V7M3,11H21V13H3V11M3,15H15V17H3V15M3,19H21V21H3V19Z",
    schema: [
      {
        name: "",
        type: "grid",
        schema: (layout === "button" ? ["show_name", "show_icon"] : TOGGLES).map((name) => ({ name, selector: { boolean: {} } })),
      },
    ],
  },
  {
    name: "interactions",
    type: "expandable",
    flatten: true,
    iconPath: "M10,9A1,1 0 0,1 11,8A1,1 0 0,1 12,9V13.47L13.21,13.6L18.15,15.79C18.68,16.03 19,16.56 19,17.14V21.5C18.97,22.32 18.32,22.97 17.5,23H11C10.62,23 10.26,22.85 10,22.57L5.1,18.37L5.84,17.6C6.03,17.39 6.3,17.28 6.58,17.28H6.8L10,19V9M11,5A4,4 0 0,1 15,9C15,10.5 14.2,11.77 13,12.46V11.24C13.61,10.69 14,9.89 14,9A3,3 0 0,0 11,6A3,3 0 0,0 8,9C8,9.89 8.39,10.69 9,11.24V12.46C7.8,11.77 7,10.5 7,9A4,4 0 0,1 11,5Z",
    schema: [
      // The button layout's default tap runs Next, which is not one of the selector's actions.
      { name: "tap_action", selector: { ui_action: layout === "button" ? {} : { default_action: "more-info" } } },
      { name: "hold_action", selector: { ui_action: { default_action: layout === "button" ? "more-info" : "none" } } },
    ],
  },
];
const LABELS = {
  device: "Cycle",
  layout: "Layout",
  name: "Name",
  icon: "Icon",
  content: "Content",
  interactions: "Interactions",
  show_name: "Show name",
  show_icon: "Show icon",
  show_index: "Show scene numbers",
  show_edit: "Show edit buttons (administrators)",
  show_previous: "Show Previous",
  show_next: "Show Next",
  tap_action: "Tap action",
  hold_action: "Hold action",
};
const HELPERS = {
  tap_action: (layout) => (layout === "button" ? "Default: Next scene" : "On the card's name and icon"),
  show_edit: () => "Pencil per scene, scene list editing and a link to the cycle's device page",
};

class SceneCyclerCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.computeLabel = (schema) => LABELS[schema.name];
      this._form.computeHelper = (schema) => HELPERS[schema.name]?.(this._config.layout || "list");
      this._form.addEventListener("value-changed", (ev) => {
        ev.stopPropagation();
        const config = { ...this._config, ...ev.detail.value };
        if (!config.device) delete config.device;
        // Store only what differs from the defaults: toggles turned off and non-empty texts and actions.
        for (const name of TOGGLES) if (config[name] !== false) delete config[name];
        for (const name of ["name", "icon", "tap_action", "hold_action"]) if (!config[name]) delete config[name];
        this._config = config;
        fire(this, "config-changed", { config });
      });
      this.appendChild(this._form);
    }
    const layout = this._config.layout || "list";
    this._form.hass = this._hass;
    this._form.schema = cardSchema(layout);
    const defaults = Object.fromEntries(TOGGLES.map((name) => [name, true]));
    this._form.data = { layout: "list", ...defaults, ...this._config };
  }
}

/** ha-form is loaded lazily by Home Assistant; a built-in card's editor pulls it in. */
async function loadHaForm() {
  if (customElements.get("ha-form")) return;
  try {
    const helpers = await window.loadCardHelpers?.();
    const card = await helpers?.createCardElement({ type: "entities", entities: [] });
    await card?.constructor.getConfigElement?.();
  } catch (err) {
    console.warn("Scene Cycler card: could not preload ha-form", err);
  }
}

const STYLE = `
  :host { display: block; height: 100%; }
  ha-card { height: 100%; box-sizing: border-box; display: flex; flex-direction: column; container: card / inline-size; }
  .header { display: flex; align-items: center; gap: 4px; padding: 4px 8px; min-height: 56px; box-sizing: border-box; flex: none; }
  .main { display: flex; align-items: center; gap: 12px; flex: 1; min-width: 0; padding: 8px; border-radius: 12px; cursor: pointer;
    -webkit-tap-highlight-color: transparent; user-select: none; -webkit-user-select: none; }
  .main:hover { background: rgba(var(--rgb-primary-text-color, 0, 0, 0), 0.04); }
  .main:focus-visible, ha-card.button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .cycle-icon { color: var(--state-icon-color, var(--paper-item-icon-color, #44739e)); flex: none; }
  .locked .cycle-icon { color: var(--disabled-text-color, #bdbdbd); }
  .titles { flex: 1; min-width: 0; }
  .name { font-weight: 500; color: var(--primary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .scene { display: flex; align-items: center; gap: 6px; color: var(--secondary-text-color); font-size: 14px; min-width: 0; }
  .current { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .locked .current { color: var(--disabled-text-color, #9e9e9e); }
  button { font: inherit; color: inherit; background: none; border: none; cursor: pointer; }
  button:disabled { cursor: default; color: var(--disabled-text-color, #9e9e9e); }
  button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  button.icon { flex: none; display: inline-flex; align-items: center; justify-content: center; width: 40px; height: 40px;
    border-radius: 50%; color: var(--primary-color); }
  button.icon:not(:disabled):hover, .row:not(:disabled):hover, .step:not(:disabled):hover, .tile:not(:disabled):hover {
    background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.12); }
  button.edit, button.device { color: var(--secondary-text-color); }
  .body { flex: 1 1 auto; min-height: 0; overflow-y: auto; border-top: 1px solid var(--divider-color, rgba(0,0,0,.12)); }
  .scenes, .tiles { list-style: none; margin: 0; padding: 4px 8px; }
  .scenes li { display: flex; align-items: center; gap: 4px; min-width: 0; }
  .row { display: flex; flex: 1; min-width: 0; align-items: center; gap: 12px; min-height: 44px; padding: 0 8px; margin: 2px 0;
    border-radius: 8px; text-align: start; color: var(--primary-text-color); }
  .index { flex: none; width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center;
    font-size: 12px; color: var(--secondary-text-color); border: 1px solid var(--divider-color, rgba(0,0,0,.12)); box-sizing: border-box; }
  .label { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .active { font-weight: 500; color: var(--primary-color); background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.12); }
  .active .index { border-color: var(--primary-color); color: var(--primary-color); }
  button:disabled .index { color: var(--disabled-text-color, #9e9e9e); }
  .active:disabled .index { border-color: var(--disabled-text-color, #9e9e9e); }
  .active:disabled { background: rgba(127, 127, 127, 0.12); }
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 8px; padding: 8px; }
  .tiles li { position: relative; min-width: 0; }
  .tile { width: 100%; min-height: 80px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px;
    padding: 8px 6px; border-radius: 12px; box-sizing: border-box; color: var(--primary-text-color);
    border: 1px solid var(--divider-color, rgba(0,0,0,.12)); }
  .tile ha-icon { color: var(--state-icon-color, var(--paper-item-icon-color, #44739e)); }
  .tile.active { border-color: var(--primary-color); }
  .tile.active ha-icon { color: var(--primary-color); }
  .tile:disabled ha-icon { color: var(--disabled-text-color, #9e9e9e); }
  .tile .label { flex: none; max-width: 100%; text-align: center; font-size: 13px; }
  .tile .index { position: absolute; top: 6px; left: 6px; width: 20px; height: 20px; font-size: 11px; }
  .tiles button.edit { position: absolute; top: 2px; right: 2px; width: 32px; height: 32px; --mdc-icon-size: 18px; }
  .steps { display: flex; justify-content: flex-end; gap: 8px; padding: 8px 16px 12px; flex: none;
    border-top: 1px solid var(--divider-color, rgba(0,0,0,.12)); }
  .step { display: inline-flex; align-items: center; gap: 4px; min-height: 40px; padding: 0 12px; border-radius: 20px; color: var(--primary-color); font-weight: 500; }
  .step.pending { opacity: 0.6; }
  ha-card.button { align-items: center; justify-content: center; gap: 4px; padding: 8px 12px; text-align: center; cursor: pointer;
    -webkit-tap-highlight-color: transparent; user-select: none; -webkit-user-select: none; }
  ha-card.button .cycle-icon { --mdc-icon-size: 36px; }
  ha-card.button .titles { flex: none; max-width: 100%; }
  ha-card.button .scene { justify-content: center; }
  ha-card.button.pending { opacity: 0.6; cursor: progress; }
  ha-card.button.locked { cursor: default; }
  .message { padding: 16px; color: var(--secondary-text-color); }
  button.manage.on { color: var(--primary-color); background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.12); }
  .scenes.edit { display: block; }
  .edit-row { gap: 4px; min-height: 44px; padding-inline-start: 8px; color: var(--primary-text-color); }
  .edit-row .label { margin-inline-start: 8px; }
  .edit-row button.icon { width: 36px; height: 36px; --mdc-icon-size: 20px; color: var(--secondary-text-color); }
  .edit-row button.icon:disabled { color: var(--disabled-text-color, #bdbdbd); }
  .rules { border-bottom: 1px solid var(--divider-color); padding: 12px 16px; }
  .rules summary { cursor: pointer; font-weight: 500; min-height: 24px; }
  .rule-content { padding-top: 8px; }
  .hint, .rule-row small { color: var(--secondary-text-color); font-size: 12px; line-height: 1.5; }
  .rule-row { display: flex; align-items: center; gap: 8px; padding: 8px 0; border-bottom: 1px solid var(--divider-color); }
  .rule-row small { display: block; }
  .rule-scene { margin-inline-start: auto; text-align: end; overflow-wrap: anywhere; }
  .rules label { display: block; flex: 1; min-width: 0; margin: 8px 0; font-size: 12px; }
  .rules input, .rules select { display: block; width: 100%; min-height: 40px; box-sizing: border-box; margin-top: 4px;
    border: 1px solid var(--divider-color); border-radius: 6px; padding: 6px; font: inherit; font-size: 14px;
    background: var(--card-background-color); color: var(--primary-text-color); }
  .rule-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
  .rule-actions button { padding: 8px; min-height: 40px; color: var(--primary-color); }
  .rule-error { color: var(--error-color); }
  .add-slot { padding: 4px 16px 12px; }
  @container card (max-width: 260px) {
    .header { padding: 4px; }
    .main { gap: 8px; }
    .step span { display: none; }
    .steps { justify-content: space-between; padding: 8px; }
    .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .row { gap: 8px; padding: 0 4px; }
    .row .index { display: none; }
    .scenes button.edit { width: 32px; }
  }
  @container card (min-width: 560px) {
    .scenes { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 8px; }
  }
`;


/*
 * Card feature "custom:scene-cycler-controls": Previous and Next buttons for a tile card (or any
 * card with features) on a cycle's scene select. Home Assistant sets setConfig first, then hass,
 * context ({ entity_id }) and stateObj. It calls the integration's actions, not select.select_next,
 * because only the integration's actions check the cycle's start-over lights.
 */
const FEATURE = "scene-cycler-controls";
const FEATURE_EDITOR = "scene-cycler-controls-editor";
const FEATURE_BUTTONS = [
  { key: "previous", option: "show_previous", icon: "mdi:skip-previous", label: "Previous scene" },
  { key: "next", option: "show_next", icon: "mdi:skip-next", label: "Next scene" },
];

/** True when the entity is a Scene Cycler select. */
function isCycleSelect(hass, entityId) {
  return Boolean(entityId?.startsWith("select.") && hass?.entities?.[entityId]?.platform === DOMAIN);
}

class SceneCyclerControls extends HTMLElement {
  static getStubConfig() {
    return { type: `custom:${FEATURE}` };
  }

  static async getConfigElement() {
    await loadHaForm();
    return document.createElement(FEATURE_EDITOR);
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._pending = undefined;
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  set context(context) {
    this._context = context;
    this._render();
  }

  set stateObj(stateObj) {
    this._stateObj = stateObj;
    this._render();
  }

  _render() {
    const hass = this._hass;
    const entityId = this._context?.entity_id;
    if (!hass || !this._config || !isCycleSelect(hass, entityId)) {
      if (this._signature !== null) this.shadowRoot.innerHTML = "";
      this._signature = null;
      return;
    }
    const state = this._stateObj || hass.states[entityId];
    this._select = entityId;
    const buttons = FEATURE_BUTTONS.filter((button) => this._config[button.option] !== false);
    const disabled = !usable(state);
    const signature = JSON.stringify([buttons.map((b) => b.key), disabled, this._pending]);
    if (signature === this._signature) return;
    this._signature = signature;
    if (!buttons.length) {
      this.shadowRoot.innerHTML = "";
      return;
    }
    const focused = this.shadowRoot.activeElement?.dataset.key;
    this.shadowRoot.innerHTML = `<style>${FEATURE_STYLE}</style>
      <ha-control-button-group>
        ${buttons
          .map(
            (b) => `<ha-control-button data-key="${b.key}" label="${b.label}" title="${b.label}"
              ${disabled || this._pending ? "disabled" : ""} class="${this._pending === b.key ? "pending" : ""}">
              <ha-icon icon="${b.icon}"></ha-icon></ha-control-button>`,
          )
          .join("")}
      </ha-control-button-group>`;
    for (const button of this.shadowRoot.querySelectorAll("ha-control-button")) {
      button.addEventListener("click", (ev) => {
        ev.stopPropagation();
        this._step(button.dataset.key);
      });
    }
    if (focused) this.shadowRoot.querySelector(`[data-key="${focused}"]`)?.focus();
  }

  /** Run next_scene or previous_scene; buttons stay disabled until the call returns. */
  async _step(key) {
    if (this._pending || !this._select) return;
    this._pending = key;
    this._render();
    try {
      await this._hass.callService(DOMAIN, `${key}_scene`, { entity_id: this._select });
    } catch (err) {
      this.dispatchEvent(
        new CustomEvent("hass-notification", { detail: { message: err?.message || String(err) }, bubbles: true, composed: true }),
      );
    } finally {
      this._pending = undefined;
      this._render();
    }
  }
}

const FEATURE_SCHEMA = [
  { name: "show_previous", selector: { boolean: {} } },
  { name: "show_next", selector: { boolean: {} } },
];
const FEATURE_LABELS = { show_previous: "Show Previous", show_next: "Show Next" };

class SceneCyclerControlsEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.computeLabel = (schema) => FEATURE_LABELS[schema.name];
      this._form.addEventListener("value-changed", (ev) => {
        ev.stopPropagation();
        // Store only the options that differ from the default (shown).
        const config = { ...this._config, ...ev.detail.value };
        for (const { name } of FEATURE_SCHEMA) if (config[name] !== false) delete config[name];
        this._config = config;
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
      });
      this.appendChild(this._form);
    }
    this._form.hass = this._hass;
    this._form.schema = FEATURE_SCHEMA;
    this._form.data = { show_previous: true, show_next: true, ...this._config };
  }
}

const FEATURE_STYLE = `
  :host { display: flex; flex-direction: row; justify-content: flex-end; }
  ha-control-button-group { width: 100%; }
  ha-control-button { --control-button-focus-color: var(--tile-color, var(--state-active-color)); }
  ha-control-button.pending { opacity: 0.6; }
`;

// An open page keeps the version it first loaded; a reload picks up a new one.
if (!customElements.get(CARD)) customElements.define(CARD, SceneCyclerCard);
if (!customElements.get(EDITOR)) customElements.define(EDITOR, SceneCyclerCardEditor);
if (!customElements.get(FEATURE)) customElements.define(FEATURE, SceneCyclerControls);
if (!customElements.get(FEATURE_EDITOR)) customElements.define(FEATURE_EDITOR, SceneCyclerControlsEditor);
window.customCardFeatures = window.customCardFeatures || [];
if (!window.customCardFeatures.some((feature) => feature.type === FEATURE)) {
  window.customCardFeatures.push({
    type: FEATURE,
    name: "Scene Cycler: Previous and Next",
    configurable: true,
    // isSupported wins in the editor; supported is the fallback with only the state object.
    isSupported: (hass, context) => isCycleSelect(hass, context?.entity_id),
    supported: (stateObj) => stateObj.entity_id.startsWith("select.") && Array.isArray(stateObj.attributes.scene_entity_ids),
  });
}
window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === CARD)) {
  window.customCards.push({
    type: CARD,
    name: "Scene Cycler",
    description: "Shows a scene cycle as a list, a grid of scene buttons, or one button for Next.",
    preview: true,
  });
}
