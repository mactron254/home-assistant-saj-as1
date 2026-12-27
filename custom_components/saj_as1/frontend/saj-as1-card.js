/**
 * Dashboard card of the SAJ AS1 integration: the mode of the battery and its slots.
 *
 * The integration serves it and loads it in every dashboard. It is plain JavaScript,
 * with nothing to build and nothing taken from the inside of the frontend, except the
 * `ha-card` element and the variables of the themes.
 *
 * It keeps three copies of the settings. `data` is what the battery said last, `base`
 * is the same as the user knows it, and `draft` is what the user sees and edits.
 */

const DOMAIN = "saj_as1";
const CARD = "saj-as1-card";

const KINDS = ["charge", "discharge"];
const MODES = ["self_use", "time_of_use", "backup"];
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const SLOT_COUNT = 7;
const RATED_POWER = 3000;
const POWER_STEP = 30;
const DAY = 24 * 60;

const RETRY_DELAY = 10_000;
const SAVED_NOTICE = 6_000;

const TEXTS = {
  en: {
    title: "Battery",
    mode: "Mode",
    self_use: "Self-use",
    time_of_use: "Time of use",
    backup: "Backup",
    about_self_use: "The sun feeds the house first, and what is left charges the battery.",
    about_time_of_use: "The battery charges and discharges in the slots below.",
    about_backup: "The battery keeps its charge for a power cut.",
    about_manual: "The battery is in manual maintenance. Choose a mode to take it out.",
    about_unknown: "The battery is in a mode that this card does not know.",
    charge: "Charge",
    discharge: "Discharge",
    slots_waiting: "The battery only follows its slots in the time of use mode.",
    slots_not_readable: "This battery does not let its slots be read. The mode can be changed.",
    week: "The week. Below is each slot, with its hours and its power.",
    none: "No slots",
    add: "Add",
    add_charge: "Add a charge slot",
    add_discharge: "Add a discharge slot",
    full: "All 7 are in use",
    charge_slot: "Charge slot {slot}",
    discharge_slot: "Discharge slot {slot}",
    remove: "Remove slot",
    start: "Start",
    end: "End",
    days: "Days",
    power: "Power, in steps of 30",
    no_time: "No times",
    no_days: "No days",
    every_day: "Every day",
    weekdays: "Monday to Friday",
    weekend: "Weekend",
    save: "Save",
    discard: "Discard",
    unsaved: "There are changes to save.",
    saving: "Saving to the battery. It can take from a few seconds to a couple of minutes.",
    saved: "Saved. The battery has confirmed it.",
    loading: "Loading…",
    not_allowed: "Changes are off. To save, turn on “Allow changes” on the page of the battery.",
    unavailable: "The battery is not answering right now. You can save when it is back.",
    changed: "The battery has changed while you were editing. Discard to see what it has now, or save to replace it with what you see here.",
    fix: "There is something to put right before saving.",
    lost: "The connection to Home Assistant was lost while saving. The change goes on, so check in a moment how it ended.",
    unauthorized: "Your user may not control this battery.",
    problem_start: "The start is missing.",
    problem_end: "The end is missing.",
    problem_order: "The end has to be later than the start, on the same day. For midnight, use 23:59.",
    problem_days: "Choose at least one day.",
    problem_power: "The power goes from 0 to 3000 W.",
    problem_charge_overlap: "It overlaps with charge slot {slot}.",
    problem_discharge_overlap: "It overlaps with discharge slot {slot}.",
    editor_device: "Battery",
    editor_device_help: "Only needed if you have more than one.",
    editor_title: "Title",
    editor_hide_title: "Hide the title",
    description: "Mode of the battery and its charge and discharge slots",
  },
  es: {
    title: "Batería",
    mode: "Modo",
    self_use: "Autoconsumo",
    time_of_use: "Por horario",
    backup: "Reserva",
    about_self_use: "El sol alimenta primero la casa y lo que sobra carga la batería.",
    about_time_of_use: "La batería carga y descarga en las franjas de abajo.",
    about_backup: "La batería guarda la carga por si se va la luz.",
    about_manual: "La batería está en mantenimiento manual. Elige un modo para sacarla de ahí.",
    about_unknown: "La batería está en un modo que esta tarjeta no conoce.",
    charge: "Carga",
    discharge: "Descarga",
    slots_waiting: "La batería solo sigue sus franjas en el modo Por horario.",
    slots_not_readable: "Esta batería no deja leer sus franjas. El modo sí se puede cambiar.",
    week: "La semana. Debajo está cada franja, con sus horas y su potencia.",
    none: "Ninguna franja",
    add: "Añadir",
    add_charge: "Añadir una franja de carga",
    add_discharge: "Añadir una franja de descarga",
    full: "Las 7 están en uso",
    charge_slot: "Franja de carga {slot}",
    discharge_slot: "Franja de descarga {slot}",
    remove: "Quitar franja",
    start: "Inicio",
    end: "Fin",
    days: "Días",
    power: "Potencia, de 30 en 30",
    no_time: "Sin horas",
    no_days: "Ningún día",
    every_day: "Todos los días",
    weekdays: "De lunes a viernes",
    weekend: "Fin de semana",
    save: "Guardar",
    discard: "Descartar",
    unsaved: "Hay cambios sin guardar.",
    saving: "Guardando en la batería. Puede tardar desde unos segundos hasta un par de minutos.",
    saved: "Guardado. La batería lo ha confirmado.",
    loading: "Cargando…",
    not_allowed: "Los cambios están desactivados. Para guardar, enciende «Permitir cambios» en la página de la batería.",
    unavailable: "La batería no responde ahora mismo. Podrás guardar cuando vuelva.",
    changed: "La batería ha cambiado mientras editabas. Pulsa Descartar para ver lo que tiene ahora, o Guardar para dejar lo que ves aquí.",
    fix: "Hay algo que corregir antes de guardar.",
    lost: "Se ha perdido la conexión con Home Assistant mientras se guardaba. El cambio sigue en marcha: comprueba en un momento cómo ha quedado.",
    unauthorized: "Tu usuario no puede controlar esta batería.",
    problem_start: "Falta la hora de inicio.",
    problem_end: "Falta la hora de fin.",
    problem_order: "El fin tiene que ser posterior al inicio, el mismo día. Para medianoche, pon 23:59.",
    problem_days: "Elige al menos un día.",
    problem_power: "La potencia va de 0 a 3000 W.",
    problem_charge_overlap: "Se pisa con la franja de carga {slot}.",
    problem_discharge_overlap: "Se pisa con la franja de descarga {slot}.",
    editor_device: "Batería",
    editor_device_help: "Solo hace falta si tienes más de una.",
    editor_title: "Título",
    editor_hide_title: "Ocultar el título",
    description: "Modo de la batería y sus franjas de carga y descarga",
  },
};

// Shapes from Material Design Icons (Apache 2.0), the ones of Home Assistant.
const EDITOR_LABELS = { device_id: "editor_device", title: "editor_title", hide_title: "editor_hide_title" };

const ICONS = {
  self_use:
    "M3.33 16H11V13H4L3.33 16M13 16H20.67L20 13H13V16M21.11 18H13V22H22L21.11 18M2 22H11V18H2.89L2 22M11 8H13V11H11V8M15.76 7.21L17.18 5.79L19.3 7.91L17.89 9.33L15.76 7.21M4.71 7.91L6.83 5.79L8.24 7.21L6.12 9.33L4.71 7.91M3 2H6V4H3V2M18 2H21V4H18V2M12 7C14.76 7 17 4.76 17 2H7C7 4.76 9.24 7 12 7Z",
  time_of_use:
    "M15,13H16.5V15.82L18.94,17.23L18.19,18.53L15,16.69V13M19,8H5V19H9.67C9.24,18.09 9,17.07 9,16A7,7 0 0,1 16,9C17.07,9 18.09,9.24 19,9.67V8M5,21C3.89,21 3,20.1 3,19V5C3,3.89 3.89,3 5,3H6V1H8V3H16V1H18V3H19A2,2 0 0,1 21,5V11.1C22.24,12.36 23,14.09 23,16A7,7 0 0,1 16,23C14.09,23 12.36,22.24 11.1,21H5M16,11.15A4.85,4.85 0 0,0 11.15,16C11.15,18.68 13.32,20.85 16,20.85A4.85,4.85 0 0,0 20.85,16C20.85,13.32 18.68,11.15 16,11.15Z",
  backup:
    "M19.8 16V14.5C19.8 13.1 18.4 12 17 12S14.2 13.1 14.2 14.5V16C13.6 16 13 16.6 13 17.2V20.7C13 21.4 13.6 22 14.2 22H19.7C20.4 22 21 21.4 21 20.8V17.3C21 16.6 20.4 16 19.8 16M18.5 16H15.5V14.5C15.5 13.7 16.2 13.2 17 13.2S18.5 13.7 18.5 14.5V16M11.27 22H5.33C4.6 22 4 21.4 4 20.67V5.33C4 4.6 4.6 4 5.33 4H7V2H13V4H14.67C15.4 4 16 4.6 16 5.33V10.11C13.86 10.55 12.2 12.38 12.2 14.5V14.74C11.5 15.34 11 16.24 11 17.2V20.7C11 21.16 11.1 21.6 11.27 22Z",
  charge:
    "M13.54 22H7.33C6.6 22 6 21.4 6 20.67V5.33C6 4.6 6.6 4 7.33 4H9V2H15V4H16.67C17.4 4 18 4.6 18 5.33V12C14.69 12 12 14.69 12 18C12 19.54 12.58 20.94 13.54 22M20.94 17.5L17.94 14.5L14.94 17.5H16.94V21.5H18.94V17.5H20.94",
  discharge:
    "M13.54 22H7.33C6.6 22 6 21.4 6 20.67V5.33C6 4.6 6.6 4 7.33 4H9V2H15V4H16.67C17.4 4 18 4.6 18 5.33V12C14.69 12 12 14.69 12 18C12 19.54 12.58 20.94 13.54 22M14.94 18.5L17.94 21.5L20.94 18.5H18.94V14.5H16.94V18.5H14.94",
  add: "M19,13H13V19H11V13H5V11H11V5H13V11H19V13Z",
  expand: "M7.41,8.58L12,13.17L16.59,8.58L18,10L12,16L6,10L7.41,8.58Z",
  remove:
    "M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19M8,9H16V19H8V9M15.5,4L14.5,3H9.5L8.5,4H5V6H19V4H15.5Z",
};

/**
 * The sizes, the corners and the colors are the ones that Home Assistant and its theme give
 * to their own cards, so that it looks like the ones around it. It only looks at its own
 * width, because the same phone or computer has wide and narrow places for a card.
 */
const STYLES = `
  :host {
    --soft: color-mix(in srgb, var(--primary-text-color) 7%, transparent);
    --faint: color-mix(in srgb, var(--primary-text-color) 16%, transparent);
    --line: color-mix(in srgb, var(--primary-text-color) 45%, transparent);
    --corner: min(var(--ha-card-border-radius, 12px), 14px);
    --tint: var(--primary-color);
    display: block;
    height: 100%;
  }
  ha-card {
    box-sizing: border-box;
    color: var(--primary-text-color);
    container-type: inline-size;
    display: block;
    font-size: var(--ha-font-size-m, 14px);
    height: 100%;
    line-height: 1.43;
  }
  .body { padding: 12px; }
  [hidden] { display: none !important; }
  h2, h3, p, ul, fieldset, legend, figure { border: 0; margin: 0; padding: 0; }
  h2, h3 { font-size: var(--ha-font-size-l, 16px); font-weight: 500; line-height: 1.5; }
  h2 { margin-bottom: 8px; }
  h3 { align-items: center; display: flex; flex: 1; gap: 8px; }
  ul { display: grid; gap: 8px; list-style: none; }
  fieldset { min-width: 0; }
  svg { fill: currentColor; flex: none; height: 24px; width: 24px; }
  button, input { color: inherit; font: inherit; }
  button {
    align-items: center;
    background: none;
    border: 0;
    border-radius: var(--corner);
    cursor: pointer;
    display: inline-flex;
    font-weight: 500;
    gap: 8px;
    justify-content: center;
    min-height: 44px;
    padding: 0 12px;
    touch-action: manipulation;
  }
  button[aria-disabled="true"] { cursor: default; opacity: 0.5; }
  :focus-visible, label:has(input:focus-visible) {
    outline: 2px solid var(--primary-text-color);
    outline-offset: 2px;
  }
  .hidden {
    clip-path: inset(50%);
    height: 1px;
    margin: 0;
    overflow: hidden;
    position: absolute;
    white-space: nowrap;
    width: 1px;
  }
  .note { color: var(--secondary-text-color); }

  .self_use, .charge { --tint: var(--green-color); }
  .time_of_use { --tint: var(--indigo-color); }
  .backup, .discharge { --tint: var(--orange-color); }

  /* Modes and days: native controls that fill a label made to look like a button. */
  .choice {
    align-items: center;
    background: color-mix(in srgb, var(--tint) 8%, transparent);
    border: 1px solid var(--faint);
    border-radius: var(--corner);
    box-sizing: border-box;
    cursor: pointer;
    display: flex;
    justify-content: center;
    min-height: 44px;
    position: relative;
    text-align: center;
    touch-action: manipulation;
  }
  .choice input {
    appearance: none;
    cursor: inherit;
    inset: 0;
    margin: 0;
    outline: none;
    position: absolute;
  }
  .choice:has(input:checked) {
    background: color-mix(in srgb, var(--tint) 45%, transparent);
    border-color: var(--primary-text-color);
  }
  .modes { display: grid; gap: 8px; grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .modes .choice {
    flex-direction: column;
    font-weight: 500;
    gap: 4px;
    line-height: 1.25;
    min-height: 64px;
    padding: 8px 2px;
  }
  .overview .note { margin-top: 8px; }

  /* The week. The two kinds differ in more than the color, for those who cannot tell it. */
  .drawing { margin-top: 12px; }
  .plan {
    align-items: center;
    column-gap: 8px;
    display: grid;
    font-size: var(--ha-font-size-s, 12px);
    grid-template-columns: auto minmax(0, 1fr);
    line-height: 16px;
  }
  .plan, .key { color: var(--secondary-text-color); }
  .track { background: var(--soft); border-radius: 4px; height: 12px; overflow: hidden; position: relative; }
  .quarter { background: var(--faint); inset-block: 0; position: absolute; width: 1px; }
  .bar {
    --edge: color-mix(in srgb, var(--tint) 60%, var(--primary-text-color));
    background: var(--tint);
    border: 1px solid var(--edge);
    border-radius: 4px;
    box-sizing: border-box;
    inset-block: 0;
    min-width: 3px;
    position: absolute;
  }
  .bar.discharge { background: repeating-linear-gradient(135deg, var(--edge) 0 2px, transparent 2px 5px); }
  .axis, .axis span { display: flex; font-variant-numeric: tabular-nums; justify-content: space-between; }
  /* Without a width, each hour is centered under its mark. The ends stay inside. */
  .axis span { justify-content: center; width: 0; }
  .axis span:first-child { justify-content: flex-start; }
  .axis span:last-child { justify-content: flex-end; }
  .key { display: flex; flex-wrap: wrap; font-size: var(--ha-font-size-s, 12px); gap: 4px 16px; justify-content: flex-end; margin-top: 4px; }
  .key span { align-items: center; display: flex; gap: 6px; }
  .key .bar { height: 12px; position: static; width: 20px; }

  .kind { margin-top: 8px; }
  .kind header { align-items: center; display: flex; gap: 8px; min-height: 44px; }
  .add { margin-inline-end: -4px; padding: 0 8px; }
  .add svg { height: 20px; width: 20px; }

  /* A slot looks like the tiles of Home Assistant. */
  .slot { border: 1px solid var(--faint); border-radius: var(--corner); }
  .slot.wrong { border-color: var(--error-color); }
  .summary {
    gap: 10px;
    justify-content: flex-start;
    min-height: 54px;
    padding: 8px 10px;
    text-align: start;
    width: 100%;
  }
  .number {
    align-items: center;
    background: color-mix(in srgb, var(--tint) 25%, transparent);
    border-radius: 50%;
    display: flex;
    flex: none;
    height: 36px;
    justify-content: center;
    width: 36px;
  }
  .what { display: grid; flex: 1; min-width: 0; }
  .what .note { font-size: var(--ha-font-size-s, 12px); font-weight: 400; line-height: 16px; }
  .hours { font-variant-numeric: tabular-nums; }
  .summary svg { transition: transform 150ms ease; }
  .summary[aria-expanded="true"] svg { transform: rotate(180deg); }

  .fields { display: grid; gap: 12px; padding: 4px 10px 10px; }
  .times { display: grid; gap: 8px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .field { display: grid; gap: 4px; }
  /* With less than 16 px, a phone zooms in when the user goes to write. */
  .box {
    align-items: center;
    background: var(--soft);
    border: 1px solid var(--line);
    border-radius: min(var(--corner), 10px);
    box-sizing: border-box;
    display: flex;
    font-size: max(16px, var(--ha-font-size-l, 16px));
    min-height: 44px;
    padding: 0 10px;
  }
  .field input {
    appearance: none;
    background: none;
    border: 0;
    flex: 1;
    font-variant-numeric: tabular-nums;
    min-height: 42px;
    min-width: 0;
    outline: none;
    padding: 0;
    width: 100%;
  }
  .field:has(input[aria-invalid="true"]) .box { border-color: var(--error-color); }
  .field:has(input:focus-visible) { outline: none; }
  .field:has(input:focus-visible) .box {
    outline: 2px solid var(--primary-text-color);
    outline-offset: 2px;
  }
  .days legend { margin-bottom: 4px; }
  .week { display: grid; gap: 4px; grid-template-columns: repeat(7, minmax(0, 1fr)); }
  .week .choice { border-radius: min(var(--corner), 10px); }
  .last { align-items: end; display: flex; flex-wrap: wrap; gap: 8px; justify-content: space-between; }
  .last .field { width: 10.5rem; }

  .problem, .alert { align-items: start; display: flex; gap: 8px; }
  .problem::before, .alert::before {
    background: var(--error-color);
    border-radius: 2px;
    content: "";
    flex: none;
    height: 1.2em;
    margin-top: 0.1em;
    width: 4px;
  }
  .problem { padding: 0 10px 10px; }

  footer { border-top: 1px solid var(--faint); display: grid; gap: 8px; margin-top: 12px; padding-top: 12px; }
  .messages { display: grid; gap: 8px; }
  .buttons { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }
  /* The color of the text is the one that every theme makes easy to read. */
  .save {
    background: color-mix(in srgb, var(--primary-color) 45%, transparent);
    border: 1px solid var(--primary-color);
    padding: 0 24px;
  }

  /* Only with a mouse: on a touch screen, it would stay after the finger has gone. */
  @media (hover: hover) {
    button:not([aria-disabled="true"]):hover, .choice:not(:has(input:checked)):hover { background: var(--soft); }
    .save:not([aria-disabled="true"]):hover { background: color-mix(in srgb, var(--primary-color) 60%, transparent); }
  }

  /* Half a section, or a very small phone. */
  @container (max-width: 289px) {
    .modes, .times { grid-template-columns: minmax(0, 1fr); }
    .modes .choice { flex-direction: row; gap: 10px; justify-content: flex-start; min-height: 44px; padding: 4px 10px; }
    .week { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .last .field { width: 100%; }
    .buttons button { flex: 1; }
  }
  @container (max-width: 219px) {
    .add span, .number { display: none; }
  }
  @container (min-width: 290px) and (max-width: 339px) {
    .modes .choice { font-size: var(--ha-font-size-s, 12px); }
  }
  @container (min-width: 400px) {
    .body { padding: 16px; }
  }
  /* A wide section, or the only card of a view. */
  @container (min-width: 600px) {
    .modes .choice { flex-direction: row; gap: 10px; min-height: 56px; }
    .kinds { display: grid; gap: 16px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @container (min-width: 1000px) {
    .settings { align-items: start; display: grid; gap: 32px; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); }
    .kind { margin-top: 0; }
  }
  @media (prefers-reduced-motion: reduce) { .summary svg { transition: none; } }
  @media (forced-colors: active) {
    .choice:has(input:checked) { background: Highlight; color: HighlightText; forced-color-adjust: none; }
    .bar { forced-color-adjust: none; }
  }
`;

const clone = (value) => JSON.parse(JSON.stringify(value));
const same = (one, other) => JSON.stringify(one) === JSON.stringify(other);
const minutes = (time) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5));

/** Return the nearest power that the battery can store, as the integration does. */
export const roundPower = (power) => Math.floor(power / POWER_STEP + 0.5) * POWER_STEP;

/** Return the first number without a slot, or null if there is none left. */
export const freeNumber = (slots) => {
  for (let number = 1; number <= SLOT_COUNT; number += 1) {
    if (!slots.some((slot) => slot.slot === number)) return number;
  }
  return null;
};

const hasTimes = (slot) => Boolean(slot.start && slot.end);

const overlap = (one, other) =>
  one.days.some((day) => other.days.includes(day)) &&
  minutes(one.start) < minutes(other.end) &&
  minutes(other.start) < minutes(one.end);

const problemOf = (slot, others) => {
  if (!slot.start) return { field: "start", key: "problem_start" };
  if (!slot.end) return { field: "end", key: "problem_end" };
  if (minutes(slot.end) <= minutes(slot.start)) return { field: "end", key: "problem_order" };
  if (!slot.days.length) return { field: "days", key: "problem_days" };
  if (slot.power === null || slot.power < 0 || slot.power > RATED_POWER) return { field: "power", key: "problem_power" };
  const other = others.find((it) => hasTimes(it.slot) && overlap(slot, it.slot));
  return other ? { field: "start", key: `problem_${other.kind}_overlap`, slot: other.slot.slot } : null;
};

/**
 * Return what is wrong with the draft, as a map from "charge-1" to
 * `{field, key, slot}`. The rules are the ones of the integration.
 *
 * Slots that the user has not touched are not judged. They come from SAJ's app, whose
 * rules are not known. The exception is one without times, which cannot be sent back
 * with the others of its kind.
 */
export const findProblems = (draft, base) => {
  const problems = new Map();
  const all = KINDS.flatMap((kind) => (draft[kind] ?? []).map((slot) => ({ kind, slot })));
  for (const one of all) {
    const { kind, slot } = one;
    const untouched = base[kind].some((old) => same(old, slot));
    if (untouched && (hasTimes(slot) || same(draft[kind], base[kind]))) continue;
    const problem = problemOf(
      slot,
      all.filter((it) => it !== one)
    );
    if (problem) problems.set(`${kind}-${slot.slot}`, problem);
  }
  return problems;
};

/**
 * Return what to draw for each day, from Monday: the slots that have their hours right,
 * with where they start and how long they are as a percentage of the day.
 */
export const weekBars = (draft) =>
  DAYS.map((day) =>
    KINDS.flatMap((kind) =>
      (draft[kind] ?? [])
        .filter((slot) => slot.days.includes(day) && hasTimes(slot) && minutes(slot.end) > minutes(slot.start))
        .map((slot) => ({
          kind,
          slot: slot.slot,
          start: (minutes(slot.start) / DAY) * 100,
          length: ((minutes(slot.end) - minutes(slot.start)) / DAY) * 100,
        }))
    )
  );

/** Create an element. Attributes that are functions are listeners. */
const element = (tag, attributes = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (typeof value === "function") node.addEventListener(name, value);
    else node.setAttribute(name, value);
  }
  node.append(...children);
  return node;
};

const icon = (name) => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
};

/** Change a text only if it is another one, so that screen readers do not repeat it. */
const setText = (node, text) => {
  if (node.textContent !== text) node.textContent = text;
  node.hidden = !text;
};

/** Return the function that gives the texts in a language, or in English. */
const textsIn = (language) => {
  const texts = TEXTS[(language || "en").split("-")[0]] ?? TEXTS.en;
  return (key, values = {}) => texts[key].replace(/{(\w+)}/g, (_, name) => values[name]);
};

/** The language of the page, for what is asked for before there is a card. */
const pageLanguage = () => document.documentElement.lang || navigator.language;

/** One slot on the screen. It is updated in place, so typing does not lose the focus. */
class SlotRow {
  constructor(card, kind, number) {
    const { t } = card;
    const id = `${kind}-${number}`;
    const name = t(`${kind}_slot`, { slot: number });
    this.id = id;
    this.card = card;
    this.kind = kind;
    this.number = number;

    this.hours = element("span", { class: "hours" });
    this.rest = element("span", { class: "note" });
    this.summary = element(
      "button",
      {
        type: "button",
        class: "summary",
        "aria-controls": `${id}-fields`,
        click: () => card.toggle(id),
      },
      element("span", { class: "number", "aria-hidden": "true" }, String(number)),
      element("span", { class: "hidden" }, name),
      element("span", { class: "what" }, this.hours, this.rest),
      icon("expand")
    );

    this.start = this._time("start");
    this.end = this._time("end");
    this.days = DAYS.map((_, index) =>
      element("input", {
        type: "checkbox",
        "aria-label": card.dayNames.long[index],
        change: () => card.edit(kind, number, { days: DAYS.filter((__, i) => this.days[i].checked) }),
      })
    );
    this.power = element("input", {
      type: "number",
      inputmode: "numeric",
      min: 0,
      max: RATED_POWER,
      step: POWER_STEP,
      "aria-describedby": `${id}-problem`,
      input: () => card.edit(kind, number, { power: this._typedPower() }),
      change: () => {
        const power = this._typedPower();
        if (power !== null && power >= 0 && power <= RATED_POWER) {
          card.edit(kind, number, { power: roundPower(power) });
        }
      },
    });
    this.fields = element(
      "div",
      { class: "fields", id: `${id}-fields`, role: "group", "aria-label": name },
      element("div", { class: "times" }, this._field("start"), this._field("end")),
      element(
        "fieldset",
        { class: "days", "aria-describedby": `${id}-problem` },
        element("legend", {}, t("days")),
        element(
          "div",
          { class: "week" },
          ...this.days.map((input, index) =>
            element("label", { class: "choice" }, input, element("span", { "aria-hidden": "true" }, card.dayNames.narrow[index]))
          )
        )
      ),
      element(
        "div",
        { class: "last" },
        this._field("power", "W"),
        element("button", { type: "button", click: () => card.remove(kind, number) }, icon("remove"), t("remove"))
      )
    );
    this.problem = element("p", { class: "problem", id: `${id}-problem` });
    this.node = element("li", { class: "slot" }, this.summary, this.fields, this.problem);
  }

  _time(name) {
    return element("input", {
      type: "time",
      "aria-describedby": `${this.id}-problem`,
      input: (event) => this.card.edit(this.kind, this.number, { [name]: event.target.value || null }),
    });
  }

  _field(name, unit) {
    const box = element("span", { class: "box" }, this[name]);
    if (unit) box.append(element("span", { class: "note" }, unit));
    return element("label", { class: "field" }, this.card.t(name), box);
  }

  _typedPower() {
    return this.power.value === "" ? null : Number(this.power.value);
  }

  update(slot, open, problem) {
    const { card } = this;
    const { t } = card;
    this.hours.textContent =
      slot.start || slot.end ? `${card.showTime(slot.start)} – ${card.showTime(slot.end)}` : t("no_time");
    this.rest.textContent = [card.showDays(slot.days), slot.power === null ? "" : `${slot.power} W`]
      .filter(Boolean)
      .join(" · ");
    this.summary.setAttribute("aria-expanded", String(open));
    this.fields.hidden = !open;

    for (const name of ["start", "end"]) {
      if (this[name].value !== (slot[name] ?? "")) this[name].value = slot[name] ?? "";
    }
    this.days.forEach((input, index) => {
      input.checked = slot.days.includes(DAYS[index]);
    });
    if (this._typedPower() !== slot.power) this.power.value = slot.power ?? "";

    for (const name of ["start", "end", "power"]) {
      this[name].setAttribute("aria-invalid", String(problem?.field === name));
    }
    this.node.classList.toggle("wrong", Boolean(problem));
    setText(this.problem, problem ? t(problem.key, { slot: problem.slot }) : "");
  }

  /** Move the focus to what has to be put right. */
  focus(field) {
    (field === "days" ? this.days[0] : this[field]).focus();
  }
}

class SajAs1Card extends (globalThis.HTMLElement ?? class {}) {
  static getConfigForm() {
    const t = textsIn(pageLanguage());
    return {
      schema: [
        { name: "device_id", selector: { device: { integration: DOMAIN } } },
        { name: "title", selector: { text: {} } },
        { name: "hide_title", selector: { boolean: {} } },
      ],
      computeLabel: (field) => t(EDITOR_LABELS[field.name]),
      computeHelper: (field) => (field.name === "device_id" ? t("editor_device_help") : undefined),
    };
  }

  static getStubConfig() {
    return {};
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._rows = new Map();
    this._reset();
  }

  /** Forget everything about the battery. */
  _reset() {
    clearTimeout(this._savedTimer);
    this._data = null;
    this._base = null;
    this._draft = null;
    this._available = true;
    // The user lets Home Assistant change the battery.
    this._allowed = true;
    this._saving = false;
    this._saved = false;
    // The battery has changed under what the user was editing.
    this._changed = false;
    // The user has tried to save something that is not right.
    this._fix = false;
    this._error = "";
    this._loadError = "";
    // Slots that are open, and slots whose problems are shown.
    this._open = new Set();
    this._judged = new Set();
  }

  setConfig(config) {
    for (const key of ["device_id", "title"]) {
      if (config[key] && typeof config[key] !== "string") throw new Error(`${key} has to be a text`);
    }
    const before = this._config;
    this._config = config;
    if ((before.device_id || "") !== (config.device_id || "")) {
      this._disconnect();
      this._reset();
      this._connect();
    }
    this._update();
  }

  /** Return the height in units of 50 px, which a masonry view uses to share out the cards. */
  getCardSize() {
    const slots = KINDS.reduce((count, kind) => count + (this._draft?.[kind]?.length ?? 0), 0);
    return Math.round(slots ? 8 + 1.2 * slots : 5);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  set hass(hass) {
    const before = this._hass;
    this._hass = hass;
    const { language, time_format: format } = hass.locale ?? {};
    const look = [language, format, hass.themes?.darkMode].join();
    if (look !== this._look) {
      this._look = look;
      this._build();
      this._update();
    }
    if (before?.connection !== hass.connection) {
      this._disconnect();
      this._connect();
    }
  }

  connectedCallback() {
    this._connect();
  }

  disconnectedCallback() {
    this._disconnect();
  }

  // The battery

  /** Follow the settings of the battery until the card goes away. */
  _connect() {
    if (this._stop || !this._hass || !this.isConnected) return;
    const { connection } = this._hass;
    let stopped = false;
    let unsubscribe = null;
    let timer = null;

    const subscribe = async () => {
      clearTimeout(timer);
      try {
        // The connection could do this again by itself after losing Home Assistant, but
        // it tries only once, and the integration may not have started yet.
        const stop = await connection.subscribeMessage(
          (data) => !stopped && this._receive(data),
          this._message("subscribe"),
          { resubscribe: false }
        );
        if (stopped) stop().catch(() => {});
        else unsubscribe = stop;
      } catch (error) {
        const text = error?.code === "unknown_command" ? "" : await this._explain(error);
        if (stopped) return;
        this._loadError = text;
        this._update();
        timer = setTimeout(subscribe, RETRY_DELAY);
      }
    };
    const lost = () => {
      unsubscribe = null;
      this._available = false;
      this._update();
    };

    connection.addEventListener("ready", subscribe);
    connection.addEventListener("disconnected", lost);
    this._stop = () => {
      stopped = true;
      clearTimeout(timer);
      connection.removeEventListener("ready", subscribe);
      connection.removeEventListener("disconnected", lost);
      unsubscribe?.().catch(() => {});
    };
    subscribe();
  }

  _disconnect() {
    this._stop?.();
    this._stop = null;
  }

  _message(command, contents = {}) {
    const message = { type: `${DOMAIN}/${command}`, ...contents };
    if (this._config.device_id) message.device_id = this._config.device_id;
    return message;
  }

  /** Take what the battery says, and keep on top of it what the user has edited. */
  _receive({ available, allowed, ...data }) {
    this._loadError = "";
    this._available = available;
    if (available) {
      this._allowed = allowed;
      const edited = this._draft ? this._editedParts() : [];
      if (!this._saving && edited.some((part) => !same(data[part], this._base[part]))) this._changed = true;
      const draft = clone(data);
      for (const part of edited) draft[part] = this._draft[part];
      this._data = data;
      this._base = clone(data);
      this._draft = draft;
      if (!this._editedParts().length) this._changed = false;
    }
    this._update();
  }

  _editedParts() {
    return ["mode", ...KINDS].filter((part) => !same(this._draft[part], this._base[part]));
  }

  async _save() {
    if (this._saving || !this._draft || !this._available || !this._allowed) return;
    const edited = this._editedParts();
    if (!edited.length) return;
    const problems = findProblems(this._draft, this._base);
    if (problems.size) {
      this._clearMessages();
      this._fix = true;
      for (const id of problems.keys()) this._judged.add(id);
      const [[id, problem]] = problems;
      this._open.add(id);
      this._update();
      this._rows.get(id).focus(problem.field);
      return;
    }

    this._clearMessages();
    this._saving = true;
    this._changed = false;
    this._update();
    const changes = Object.fromEntries(edited.map((part) => [part, this._draft[part]]));
    try {
      await this._hass.connection.sendMessagePromise(this._message("save", { base: this._base, ...changes }));
      // What the battery has now came just before this answer.
      this._draft = clone(this._data);
      this._base = clone(this._data);
      this._open.clear();
      this._judged.clear();
      this._saved = true;
      this._savedTimer = setTimeout(() => {
        this._saved = false;
        this._update();
      }, SAVED_NOTICE);
    } catch (error) {
      this._error = await this._explain(error);
    }
    this._saving = false;
    this._update();
  }

  /** Return the text of an error, in the language of the user if there is one. */
  async _explain(reason) {
    // An error of the connection itself comes as a number, or inside a message.
    const error = reason?.error ?? reason;
    if (typeof error === "number" || typeof error?.code === "number") return this.t("lost");
    if (error?.code === "unauthorized") return this.t("unauthorized");
    if (error?.translation_domain && error.translation_key) {
      const { translation_domain: domain, translation_key: key, translation_placeholders: values } = error;
      try {
        const localize = await this._hass.loadBackendTranslation("exceptions", domain);
        const text = localize(`component.${domain}.exceptions.${key}.message`, values ?? undefined);
        if (text) return text;
      } catch {
        // The error brings its own text, in English.
      }
    }
    return error?.message || String(error);
  }

  // What the user does

  _clearMessages() {
    clearTimeout(this._savedTimer);
    this._saved = false;
    this._error = "";
    this._fix = false;
  }

  _edited() {
    this._clearMessages();
    this._update();
  }

  edit(kind, number, changes) {
    this._draft[kind] = this._draft[kind].map((slot) => (slot.slot === number ? { ...slot, ...changes } : slot));
    // A new slot is not wrong until the user has had the chance to fill it in.
    const slot = this._draft[kind].find((it) => it.slot === number);
    if (hasTimes(slot) && slot.power !== null) this._judged.add(`${kind}-${number}`);
    this._edited();
  }

  toggle(id) {
    if (!this._open.delete(id)) this._open.add(id);
    this._update();
  }

  add(kind) {
    const number = freeNumber(this._draft[kind]);
    if (!number) return;
    const slot = { slot: number, start: null, end: null, days: [...DAYS], power: null };
    this._draft[kind] = [...this._draft[kind], slot].sort((one, other) => one.slot - other.slot);
    const id = `${kind}-${number}`;
    this._open.add(id);
    this._judged.delete(id);
    this._edited();
    this._rows.get(id).focus("start");
  }

  remove(kind, number) {
    this._draft[kind] = this._draft[kind].filter((slot) => slot.slot !== number);
    this._open.delete(`${kind}-${number}`);
    this._judged.delete(`${kind}-${number}`);
    this._edited();
    this._kinds[kind].add.focus();
  }

  _chooseMode(mode) {
    this._draft.mode = mode;
    this._edited();
  }

  _discard() {
    if (this._saving || !this._draft) return;
    this._draft = clone(this._base);
    this._changed = false;
    this._open.clear();
    this._judged.clear();
    this._edited();
  }

  // The screen

  showTime(time) {
    if (!time) return "--:--";
    return this._timeFormat.format(new Date(2000, 0, 1, Number(time.slice(0, 2)), Number(time.slice(3, 5))));
  }

  showDays(days) {
    if (!days.length) return this.t("no_days");
    if (days.length === DAYS.length) return this.t("every_day");
    if (same(days, DAYS.slice(0, 5))) return this.t("weekdays");
    if (same(days, DAYS.slice(5))) return this.t("weekend");
    return days.map((day) => this.dayNames.short[DAYS.indexOf(day)]).join(", ");
  }

  _prepareFormats() {
    const { language = "en", time_format: format } = this._hass.locale ?? {};
    const names = (weekday) => {
      const formatter = new Intl.DateTimeFormat(language, { weekday, timeZone: "UTC" });
      // The first of January of 2024 was a Monday.
      return DAYS.map((_, index) => formatter.format(Date.UTC(2024, 0, 1 + index)));
    };
    this.dayNames = { long: names("long"), short: names("short"), narrow: names("narrow") };
    this._timeFormat = new Intl.DateTimeFormat(format === "system" ? undefined : language, {
      hour: "2-digit",
      minute: "2-digit",
      hour12: { 12: true, 24: false }[format],
    });
    this.t = textsIn(language);
  }

  /** Create everything that does not depend on the battery. */
  _build() {
    this._prepareFormats();
    const { t } = this;
    this._rows.clear();
    this.style.colorScheme = this._hass.themes?.darkMode ? "dark" : "light";

    this._title = element("h2");
    this._loading = element("p", { class: "note", role: "status" });
    this._modes = MODES.map((mode) =>
      element("input", { type: "radio", name: "mode", value: mode, change: () => this._chooseMode(mode) })
    );
    this._modeNote = element("p", { class: "note", id: "mode-note" });
    this._slotsNote = element("p", { class: "note" });
    this._week = this._buildWeek();
    this._kinds = Object.fromEntries(KINDS.map((kind) => [kind, this._buildKind(kind)]));
    this._settings = element(
      "fieldset",
      { class: "settings" },
      element(
        "div",
        { class: "overview" },
        element(
          "div",
          { class: "modes", role: "radiogroup", "aria-label": t("mode"), "aria-describedby": "mode-note" },
          ...this._modes.map((input) =>
            element("label", { class: `choice ${input.value}` }, input, icon(input.value), element("span", {}, t(input.value)))
          )
        ),
        this._modeNote,
        this._slotsNote,
        this._week.node
      ),
      element("div", { class: "kinds" }, ...KINDS.map((kind) => this._kinds[kind].node))
    );

    this._status = element("p", { class: "note" });
    this._alert = element("p", { class: "alert" });
    this._discardButton = element("button", { type: "button", click: () => this._discard() }, t("discard"));
    this._saveButton = element("button", { type: "button", class: "save", click: () => this._save() }, t("save"));
    this._buttons = element("div", { class: "buttons" }, this._discardButton, this._saveButton);
    this._footer = element(
      "footer",
      {},
      element(
        "div",
        { class: "messages" },
        element("div", { role: "status" }, this._status),
        element("div", { role: "alert" }, this._alert)
      ),
      this._buttons
    );
    this.shadowRoot.replaceChildren(
      element("style", {}, STYLES),
      element(
        "ha-card",
        {},
        element("div", { class: "body" }, this._title, this._loading, this._settings, this._footer)
      )
    );
  }

  /** Create the drawing of the week. For a screen reader, the slots below say it all. */
  _buildWeek() {
    const { t } = this;
    const tracks = DAYS.map(() => element("div", { class: "track" }));
    const node = element(
      "figure",
      { class: "drawing", role: "img", "aria-label": t("week") },
      element(
        "div",
        { class: "plan" },
        ...tracks.flatMap((track, index) => [element("span", {}, this.dayNames.narrow[index]), track]),
        element("span"),
        element("div", { class: "axis" }, ...[0, 6, 12, 18, 24].map((hour) => element("span", {}, String(hour))))
      ),
      element(
        "div",
        { class: "key" },
        ...KINDS.map((kind) => element("span", {}, element("i", { class: `bar ${kind}` }), t(kind)))
      )
    );
    return { node, tracks, shown: null };
  }

  _updateWeek(draft) {
    const week = this._week;
    const bars = weekBars(draft);
    week.node.hidden = !bars.some((day) => day.length);
    if (same(bars, week.shown)) return;
    week.shown = bars;
    week.tracks.forEach((track, index) => {
      track.replaceChildren(
        ...[25, 50, 75].map((place) => element("i", { class: "quarter", style: `inset-inline-start: ${place}%` })),
        ...bars[index].map(({ kind, start, length }) =>
          // A little shorter, so that two in a row can be told apart.
          element("i", { class: `bar ${kind}`, style: `inset-inline-start: ${start}%; width: calc(${length}% - 1px)` })
        )
      );
    });
  }

  _buildKind(kind) {
    const { t } = this;
    const add = element(
      "button",
      { type: "button", class: "add", "aria-label": t(`add_${kind}`), click: () => this.add(kind) },
      icon("add"),
      element("span", {}, t("add"))
    );
    const empty = element("p", { class: "note" });
    const full = element("p", { class: "note" }, t("full"));
    const list = element("ul", { "aria-labelledby": `${kind}-title` });
    const node = element(
      "section",
      { class: `kind ${kind}`, "aria-labelledby": `${kind}-title` },
      element("header", {}, element("h3", { id: `${kind}-title` }, icon(kind), t(kind)), full, add),
      empty,
      list
    );
    return { node, add, empty, full, list };
  }

  /** Show the state of the card on what has been built. */
  _update() {
    if (!this._title) return;
    const { t } = this;
    const device = this._hass.devices?.[this._config.device_id];
    this._title.textContent = this._config.title || device?.name_by_user || device?.name || t("title");
    // A screen reader still says it.
    this._title.className = this._config.hide_title ? "hidden" : "";

    const draft = this._draft;
    this._settings.hidden = !draft;
    if (!draft) this._footer.hidden = true;
    setText(this._loading, draft ? "" : this._loadError || t(this._available ? "loading" : "unavailable"));
    if (!draft) return;

    this._settings.disabled = this._saving;
    for (const input of this._modes) input.checked = input.value === draft.mode;
    const known = MODES.includes(draft.mode) || draft.mode === "manual";
    this._modeNote.textContent = t(`about_${known ? draft.mode : "unknown"}`);

    const readable = KINDS.every((kind) => draft[kind]);
    const waiting = readable && draft.mode !== "time_of_use" && KINDS.some((kind) => draft[kind].length);
    setText(this._slotsNote, readable ? (waiting ? t("slots_waiting") : "") : t("slots_not_readable"));
    const problems = readable ? findProblems(draft, this._base) : new Map();
    this._updateWeek(draft);
    for (const kind of KINDS) this._updateKind(kind, draft[kind], problems);

    const edited = this._editedParts().length > 0;
    let status = "";
    if (this._saving) status = "saving";
    else if (!this._available) status = "unavailable";
    else if (!this._allowed && edited) status = "not_allowed";
    else if (this._changed) status = "changed";
    else if (this._saved) status = "saved";
    else if (edited && !this._error) status = "unsaved";
    setText(this._status, status && t(status));
    setText(this._alert, this._error || (this._fix && problems.size ? t("fix") : ""));
    this._showButtons(edited || this._saving);
    this._footer.hidden = this._buttons.hidden && this._status.hidden && this._alert.hidden;
    this._discardButton.setAttribute("aria-disabled", String(!edited || this._saving));
    this._saveButton.setAttribute("aria-disabled", String(!edited || this._saving || !this._available || !this._allowed));
  }

  /** Show the buttons only when there is something to save, so that the card is shorter. */
  _showButtons(shown) {
    // Someone with a keyboard goes on from the mode, and not from the start of the page.
    if (!shown && this._buttons.contains(this.shadowRoot.activeElement)) {
      (this._modes.find((input) => input.checked) ?? this._modes[0]).focus({ preventScroll: true });
    }
    this._buttons.hidden = !shown;
  }

  _updateKind(kind, slots, problems) {
    const { node, add, empty, full, list } = this._kinds[kind];
    node.hidden = !slots;
    if (!slots) return;
    setText(empty, slots.length ? "" : this.t("none"));
    full.hidden = slots.length < SLOT_COUNT;
    add.hidden = !full.hidden;

    for (const [id, row] of this._rows) {
      if (row.kind === kind && !slots.some((slot) => slot.slot === row.number)) {
        row.node.remove();
        this._rows.delete(id);
      }
    }
    slots.forEach((slot, index) => {
      const id = `${kind}-${slot.slot}`;
      if (!this._rows.has(id)) this._rows.set(id, new SlotRow(this, kind, slot.slot));
      const row = this._rows.get(id);
      if (list.children[index] !== row.node) list.insertBefore(row.node, list.children[index] ?? null);
      row.update(slot, this._open.has(id), this._judged.has(id) ? problems.get(id) : null);
    });
  }
}

if (globalThis.customElements && !customElements.get(CARD)) {
  customElements.define(CARD, SajAs1Card);
  window.customCards = window.customCards ?? [];
  window.customCards.push({
    type: CARD,
    name: "SAJ AS1",
    description: textsIn(pageLanguage())("description"),
    preview: true,
    documentationURL: "https://github.com/mactron254/home-assistant-saj-as1",
  });
}
