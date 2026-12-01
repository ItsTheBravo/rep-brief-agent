// Generates the Client Rep Brief PBIR report (v2, pilot group).
//   Page 1 "Store brief": one store at a time as tiles, with a phone layout. A signed-in SM's dropdown lists their own
//     stores (Scope = My stores) or every pilot store; anyone else sees every pilot store. Tile heights come from the
//     extract's lines (Segoe UI widths), so tiles fit the stores in this week's data.
//   Page 2 "Pilot tracking": the baseline per SM and the pilot measures.
//   Page 3 "KPI dictionary": the master KPI set.
// Every figure comes from the extract; visuals only show it. Deterministic: IDs come from placement keys; the theme
// file name carries a content hash for cache-busting.
//   node tools/build_report.js
"use strict";
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const ROOT = path.resolve(__dirname, "..");
const REPORT = path.join(ROOT, "Client_Rep_Brief.Report");
const DEF = path.join(REPORT, "definition");
const SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/";
const VISUAL_SCHEMA = SCHEMA + "visualContainer/2.9.0/schema.json";
const MOBILE_SCHEMA = SCHEMA + "visualContainerMobileState/2.6.0/schema.json";
const PAGE_SCHEMA = SCHEMA + "page/2.1.0/schema.json";
const PAGES_SCHEMA = SCHEMA + "pagesMetadata/1.1.0/schema.json";
const PHONE_WIDTH = 324;

// Colours from scorecard_theme.DEFAULT_THEME (Streamlit scorecard) so the prototype matches the weekly deck.
const C = {
  canvas: "#0B0F14", surface: "#121821", text: "#FFFFFF", muted: "#A9B4C2", grid: "#253142",
  accent: "#52C4DA", accentAlt: "#8DE3F0", positive: "#00C864", negative: "#DC3232",
  series: ["#52C4DA", "#8DE3F0", "#60A5FA", "#F97316", "#A78BFA", "#F43F5E"],
};

// Type sizes (pt) per layout. Tile headline is the big figure; lines are the detail list under it.
const TYPE = {
  desktop: { title: 20, subtitle: 11, label: 11, headline: 24, store: 20, caption: 11, line: 11, footer: 10, header: 7 },
  phone: { title: 14, subtitle: 9, label: 8, headline: 16, store: 14, caption: 9, line: 9, footer: 8, header: 6 },
};
const CARD_HEIGHT = { desktop: 128, phone: 100 };
const MARKER_WIDTH = { desktop: 32, phone: 28 };
const LINK_WIDTH = { desktop: 48, phone: 36 };
const PAD = { desktop: 12, phone: 8 };

// Line rows measured in Desktop: phone 9pt = 23 px with a red dot, 20 px without, +16 px per wrapped line; desktop
// 11pt = 28 / 24 / +19. The table's invisible header band and bottom padding take the rest of a tile.
const METRIC = { phone: { font: "12", dot: 23, row: 20, wrap: 16 }, desktop: { font: "15", dot: 28, row: 24, wrap: 19 } };
const BAND = 14;
const BOTTOM = 6;
const HEADROOM = { phone: 8, desktop: 12 };
// Tiles fit every store in the data, except Missing, sized for 95% of stores: the few longest lists scroll inside
// the tile rather than stretching it for everyone (it is the last tile on the phone).
const COVER = { Missing: 0.95 };
const WIDTHS = JSON.parse(fs.readFileSync(path.join(__dirname, "segoe_ui_widths.json"), "utf8"));

// Desktop page 1: header, store card, a full-width "Before you go in" band, then four columns of tiles.
const DESKTOP = {
  title: { x: 48, y: 12, width: 980, height: 36 },
  subtitle: { x: 32, y: 48, width: 1000, height: 36 },
  scope: { x: 1052, y: 12, width: 300, height: 80 },
  slicer: { x: 1368, y: 12, width: 520, height: 80 },
  header: { x: 32, y: 100, width: 1856, height: 136 },
  before: { x: 32, y: 252, width: 1856 },
  columns: { x: 32, width: 446, gap: 24 },
  grid: [["Priorities", "LastVisit"], ["KPIs", "Talk"], ["Distribution", "Activations", "Offers"], ["Missing"]],
  gap: 16,
};
const PHONE = { title: 0, subtitle: 32, subtitleHeight: 56, scope: 92, scopeHeight: 72, slicer: 168, header: 252, headerHeight: 176, gap: 8 };
const PAGE_IDS = { brief: "043529c5919247249bd4" };

const lit = (v) => ({ expr: { Literal: { Value: v } } });
const str = (s) => lit(`'${String(s).replace(/'/g, "''")}'`);
const num = (n) => lit(`${n}D`);
const int = (n) => lit(`${n}L`);
const bool = (b) => lit(b ? "true" : "false");
const color = (hex) => ({ solid: { color: str(hex) } });
const measure = (entity, prop) => ({ Measure: { Expression: { SourceRef: { Entity: entity } }, Property: prop } });
const column = (entity, prop) => ({ Column: { Expression: { SourceRef: { Entity: entity } }, Property: prop } });
const proj = (field, entity, prop, displayName) => ({
  field, queryRef: `${entity}.${prop}`, nativeQueryRef: prop, ...(displayName ? { displayName } : {}),
});
const sha = (key) => crypto.createHash("sha1").update(`rep-brief:${key}`).digest("hex");
const id = (key) => sha(key).slice(0, 20);
const guid = (key) => { const h = sha(key); return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20, 32)}`; };
const up = (value, step) => Math.ceil(value / step) * step;
const writeJson = (file, obj) => {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(obj, null, 2) + "\n", "utf8");
};
PAGE_IDS.tracking = id("page:tracking");
PAGE_IDS.kpis = id("page:kpi-dictionary");

function readCsv(name) {
  const split = (line) => line.match(/("([^"]|"")*"|[^,]*)(,|$)/g).slice(0, -1)
    .map((c) => c.replace(/,$/, "").replace(/^"|"$/g, "").replace(/""/g, '"'));
  const [header, ...rows] = fs.readFileSync(path.join(ROOT, "data", name), "utf8").replace(/^\uFEFF/, "").trim().split(/\r?\n/);
  const keys = split(header);
  return rows.map((row) => { const vals = split(row); return Object.fromEntries(keys.map((k, i) => [k, vals[i]])); });
}

// ---- tile sizing from the extract's lines -------------------------------------------------------------------------
const textPx = (text, font) => [...text].reduce((w, ch) => w + (WIDTHS[font][ch] ?? WIDTHS[font].fallback), 0);
function wrapCount(text, font, width) {
  let count = 1;
  let current = "";
  for (const word of text.split(" ")) {
    const trial = `${current} ${word}`.trim();
    if (textPx(trial, font) <= width) current = trial;
    else { count += 1; current = word; }
  }
  return count;
}
const lineTextWidth = (layout, tableWidth, section) =>
  tableWidth - 2 * PAD[layout] - MARKER_WIDTH[layout] - 16 - (section === "LastVisit" ? LINK_WIDTH[layout] : 0) - 12;
function lineNeeds(lines, layout, widthOf) {
  const m = METRIC[layout];
  const out = {};
  for (const l of lines) {
    const px = (Number(l.Severity) === 2 ? m.dot : m.row) + (wrapCount(l.Text, m.font, lineTextWidth(layout, widthOf(l.Section), l.Section)) - 1) * m.wrap;
    out[l.Section] ??= {};
    out[l.Section][l.StoreKey] = (out[l.Section][l.StoreKey] ?? 0) + px;
  }
  return out;
}
function coverNeed(perStore, share) {
  const values = Object.values(perStore ?? {}).sort((a, b) => a - b);
  if (!values.length) return 0;
  return values[Math.max(0, Math.ceil(share * values.length) - 1)];
}
const tileHeight = (layout, section, perStore) =>
  up(CARD_HEIGHT[layout] + BAND + coverNeed(perStore, COVER[section] ?? 1) + BOTTOM + HEADROOM[layout], 4);

// ---- visual building blocks ------------------------------------------------------------------------------------
function vco({ background = true, border = true, padding = 8, header = false } = {}) {
  const pad = typeof padding === "number" ? { top: padding, bottom: padding, left: padding, right: padding } : padding;
  return {
    background: [{ properties: { show: bool(background), ...(background ? { color: color(C.surface), transparency: num(0) } : {}) } }],
    border: [{ properties: { show: bool(border), ...(border ? { color: color(C.grid), radius: num(8) } : {}) } }],
    padding: [{ properties: { top: num(pad.top), bottom: num(pad.bottom), left: num(pad.left), right: num(pad.right) } }],
    title: [{ properties: { show: bool(false) } }],
    visualHeader: [{ properties: { show: bool(header) } }],
  };
}
const altText = (text) => ({ general: [{ properties: { altText: str(text) } }] });

function sectionFilter(key, section) {
  return { filters: [{
    name: `Filter${id(`${key}:section`)}`,
    field: column("Section", "Section"),
    type: "Categorical",
    filter: {
      Version: 2,
      From: [{ Name: "s", Entity: "Section", Type: 0 }],
      Where: [{ Condition: { In: {
        Expressions: [{ Column: { Expression: { SourceRef: { Source: "s" } }, Property: "Section" } }],
        Values: [[{ Literal: { Value: `'${section}'` } }]],
      } } }],
    },
    howCreated: "User",
    isHiddenInViewMode: true,
    isLockedInViewMode: true,
  }] };
}

// A hidden visual filter "measure > 0" (Store Picked on line tables, Store In Scope on the store dropdown).
function measureFilter(key, entity, prop) {
  return {
    name: `Filter${id(`${key}:${prop}`)}`,
    field: measure(entity, prop),
    type: "Advanced",
    filter: {
      Version: 2,
      From: [{ Name: "m", Entity: entity, Type: 0 }],
      Where: [{ Condition: { Comparison: {
        ComparisonKind: 1,
        Left: { Measure: { Expression: { SourceRef: { Source: "m" } }, Property: prop } },
        Right: { Literal: { Value: "0D" } },
      } } }],
    },
    howCreated: "User",
    isHiddenInViewMode: true,
    isLockedInViewMode: true,
  };
}

function textbox(key, pos, mobile, paragraphsText, sizes, altTextValue, { colour = C.text, font = "Segoe UI Semibold" } = {}) {
  const lines = Array.isArray(paragraphsText) ? paragraphsText : [paragraphsText];
  const paragraphs = (size) => lines.map((text) => ({
    textRuns: [{ value: text, textStyle: { fontFamily: font, fontSize: `${size}pt`, color: colour } }],
    horizontalTextAlignment: "left",
  }));
  return {
    key, pos, mobile,
    visual: {
      visualType: "textbox",
      objects: { general: [{ properties: { paragraphs: paragraphs(sizes.desktop) } }] },
      visualContainerObjects: { ...vco({ background: false, border: false, padding: 0 }), ...altText(altTextValue) },
    },
    mobileObjects: mobile ? { general: [{ properties: { paragraphs: paragraphs(sizes.phone) } }] } : {},
  };
}

// A new card visual. value = the headline measure; label = a fixed title above it; refs = caption measures below it;
// accent = a severity measure that turns a left bar red when it is 2 (something to fix).
function cardObjects(layout, { label, value, refs = [], accent = null, valueSize, valueColour = C.text, labelHeading = false,
                               fill = C.surface, inset = null }) {
  const t = TYPE[layout];
  const side = inset ?? PAD[layout];
  const dataRef = `${value[0]}.${value[1]}`;
  const objects = {
    value: [{ properties: {
      fontSize: num(valueSize ?? t.headline), fontFamily: str("Segoe UI Semibold"), bold: bool(false),
      fontColor: color(valueColour), horizontalAlignment: str("left"), textWrap: bool(true),
    }, selector: { id: "default" } }],
    label: [{ properties: {
      show: bool(Boolean(label)), ...(label ? { text: str(label) } : {}), fontSize: num(t.label),
      fontFamily: str("Segoe UI Semibold"), fontColor: color(C.muted), position: str("aboveValue"),
      horizontalAlignment: str("left"), ...(labelHeading ? { heading: str("Heading3") } : {}),
    }, selector: { id: "default" } }],
    outline: [{ properties: { show: bool(false) }, selector: { id: "default" } }],
    divider: [{ properties: { show: bool(false) }, selector: { id: "default" } }],
    fillCustom: [{ properties: { show: bool(true), fillColor: color(fill), transparency: num(0) }, selector: { id: "default" } }],
    padding: [{ properties: { paddingUniform: int(0) }, selector: { id: "default" } }],
    layout: [{ properties: {
      paddingIndividual: bool(true), leftOuterMargin: int(side), rightOuterMargin: int(side),
      topOuterMargin: int(layout === "desktop" ? 8 : 6), bottomOuterMargin: int(4), backgroundShow: bool(false),
    }, selector: { id: "default" } }],
  };
  if (refs.length) {
    const refId = (ref) => `field-${guid(`${dataRef}:${ref[1]}`)}`;
    objects.referenceLabel = [
      { properties: { backgroundShow: bool(false), paddingUniform: int(0) }, selector: { id: "default" } },
      ...refs.map((ref, order) => ({
        properties: { value: { expr: measure(ref[0], ref[1]) }, backgroundShow: bool(false), paddingUniform: int(0) },
        selector: { data: [{ dataViewWildcard: { matchingOption: 0 } }], metadata: dataRef, id: refId(ref), order },
      })),
    ];
    objects.referenceLabelLayout = [{ properties: {
      position: str("below"), arrangement: str("rows"), style: str("sentence"),
      customizePadding: bool(true), paddingBeforeDivider: num(2), paddingAfterDivider: num(0),
    } }];
    objects.referenceLabelTitle = refs.map((ref) => ({ properties: { show: bool(false) }, selector: { metadata: dataRef, id: refId(ref) } }));
    objects.referenceLabelValue = refs.map((ref) => ({ properties: {
      valueFontSize: num(t.caption), valueFontFamily: str("Segoe UI"), valueBold: bool(false),
      valueFontColor: color(C.muted), textWrap: bool(true),
    }, selector: { metadata: dataRef, id: refId(ref) } }));
    objects.referenceLabelDetail = refs.map((ref) => ({ properties: { show: bool(false) }, selector: { metadata: dataRef, id: refId(ref) } }));
  }
  if (accent) {
    objects.accentBar = [{ properties: {
      show: bool(true), position: str("Left"), width: num(4), transparency: num(0),
      color: { solid: { color: { expr: { Conditional: {
        Cases: [{
          Condition: { Comparison: { ComparisonKind: 2, Left: measure(accent[0], accent[1]), Right: { Literal: { Value: "2D" } } } },
          Value: { Literal: { Value: `'${C.negative}'` } },
        }],
        DefaultValue: { Literal: { Value: `'${C.surface}'` } },
      } } } } },
    }, selector: { id: "default" } }];
  }
  return objects;
}

function card(key, pos, mobile, spec, { framed, alt, filterSection, phoneSpec }) {
  return {
    key, pos, mobile, interactive: true,
    visual: {
      visualType: "cardVisual",
      query: { queryState: { Data: { projections: [proj(measure(spec.value[0], spec.value[1]), spec.value[0], spec.value[1])] } } },
      objects: cardObjects("desktop", spec),
      visualContainerObjects: { ...vco({ background: framed, border: framed, padding: 0 }), ...altText(alt) },
    },
    mobileObjects: mobile ? cardObjects("phone", phoneSpec ?? spec) : {},
    mobileVco: mobile ? { padding: vco({ padding: 0 }).padding } : null,
    ...(filterSection ? { filterConfig: sectionFilter(key, filterSection) } : {}),
  };
}

// The tile body: the store's lines for one section, in line order. Column 1 shows only a red dot on problem lines;
// the Last visit tile adds a photo link column. The header row is kept invisible (tables cannot hide it) and the top
// padding leaves room for the card on top.
function linesObjects(layout, tableWidth, section) {
  const t = TYPE[layout];
  const marker = MARKER_WIDTH[layout];
  const link = section === "LastVisit" ? LINK_WIDTH[layout] : 0;
  const textWidth = tableWidth - 2 * PAD[layout] - marker - 16 - link;
  return {
    columnHeaders: [{ properties: {
      fontSize: num(t.header), fontColor: color(C.surface), backColor: color(C.surface), outlineStyle: num(0),
      autoSizeColumnWidth: bool(false), wordWrap: bool(false),
    } }],
    values: [
      { properties: {
        fontSize: num(t.line), fontFamily: str("Segoe UI"), wordWrap: bool(true), outlineStyle: num(0),
        fontColorPrimary: color(C.text), fontColorSecondary: color(C.text),
        backColorPrimary: color(C.surface), backColorSecondary: color(C.surface), ...(link ? { urlIcon: bool(true) } : {}),
      } },
      { properties: { fontColor: { solid: { color: { expr: measure("Brief Line", "Line Colour") } } } },
        selector: { data: [{ dataViewWildcard: { matchingOption: 1 } }], metadata: "Brief Line.Line Text" } },
      { properties: { fontColor: color(C.surface), icon: {
        kind: "Icon", layout: str("IconOnly"), verticalAlignment: str("Top"),
        value: { expr: { Conditional: { Cases: [{
          Condition: { Comparison: { ComparisonKind: 2, Left: measure("Brief Line", "Line Severity"), Right: { Literal: { Value: "2D" } } } },
          Value: { Literal: { Value: "'CircleLow'" } },
        }] } } },
      } }, selector: { data: [{ dataViewWildcard: { matchingOption: 1 } }], metadata: "Brief Line.Line Order" } },
    ],
    columnWidth: [
      { properties: { value: num(marker) }, selector: { metadata: "Brief Line.Line Order" } },
      { properties: { value: num(textWidth) }, selector: { metadata: "Brief Line.Line Text" } },
      ...(link ? [{ properties: { value: num(link) }, selector: { metadata: "Brief Line.Link" } }] : []),
    ],
    columnFormatting: [
      { properties: { alignment: str("Center"), styleValues: bool(true), styleHeader: bool(false) }, selector: { metadata: "Brief Line.Line Order" } },
    ],
    grid: [{ properties: {
      gridHorizontal: bool(false), gridVertical: bool(false), rowPadding: num(2), outlineColor: color(C.surface),
    } }],
    total: [{ properties: { totals: bool(false) } }],
  };
}

function linesTable(key, pos, mobile, section, title, alt) {
  const padding = (layout) => ({ top: CARD_HEIGHT[layout], bottom: BOTTOM, left: PAD[layout], right: PAD[layout] });
  return {
    key, pos, mobile, interactive: true, readAfterNext: true,
    visual: {
      visualType: "tableEx",
      query: {
        queryState: { Values: { projections: [
          proj(column("Brief Line", "Line Order"), "Brief Line", "Line Order", "Flag"),
          proj(column("Brief Line", "Line Text"), "Brief Line", "Line Text", title),
          ...(section === "LastVisit" ? [proj(column("Brief Line", "Link"), "Brief Line", "Link", "Photo")] : []),
        ] } },
        sortDefinition: { sort: [{ field: column("Brief Line", "Line Order"), direction: "Ascending" }], isDefaultSort: false },
      },
      objects: linesObjects("desktop", pos.width, section),
      visualContainerObjects: { ...vco({ padding: padding("desktop") }), ...altText(alt) },
    },
    mobileObjects: linesObjects("phone", mobile.width, section),
    mobileVco: { padding: vco({ padding: padding("phone") }).padding },
    filterConfig: { filters: [...sectionFilter(key, section).filters, measureFilter(key, "Store", "Store Picked")] },
  };
}

function slicer(key, pos, mobile, field, { mode, header, alt, filters = null, pickFilter = {} }) {
  return {
    key, pos, mobile,
    visual: {
      visualType: "slicer",
      query: { queryState: { Values: { projections: [proj(column(field[0], field[1]), field[0], field[1], header)] } } },
      objects: {
        data: [{ properties: { mode: str(mode) } }],
        general: [{ properties: { selfFilterEnabled: bool(mode === "Dropdown"), ...pickFilter } }],
        // Single select: one store (or scope) at a time; with nothing saved the first item is picked.
        selection: [{ properties: { strictSingleSelect: bool(true), selectAllCheckboxEnabled: bool(false) } }],
        header: [{ properties: { show: bool(true), text: str(header), fontColor: color(C.muted), textSize: num(10) } }],
        items: [{ properties: { fontColor: color(C.text), background: color(C.surface), textSize: num(11) } }],
      },
      visualContainerObjects: { ...vco({ padding: 8 }), ...altText(alt) },
    },
    mobileObjects: {},
    ...(filters ? { filterConfig: { filters } } : {}),
  };
}

function tableVisual(key, pos, columns, { alt, sort = null, wrap = false, fontSize = 11, widths = null }) {
  return {
    key, pos, mobile: null,
    visual: {
      visualType: "tableEx",
      query: {
        queryState: { Values: { projections: columns.map(([kind, entity, prop, label]) =>
          proj(kind === "m" ? measure(entity, prop) : column(entity, prop), entity, prop, label)) } },
        ...(sort ? { sortDefinition: { sort: [{ field: column(sort[0], sort[1]), direction: sort[2] || "Ascending" }], isDefaultSort: false } } : {}),
      },
      objects: {
        columnHeaders: [{ properties: {
          fontSize: num(fontSize), fontFamily: str("Segoe UI Semibold"), fontColor: color(C.muted), backColor: color(C.surface),
          wordWrap: bool(true), columnAdjustment: str("growToFit"), autoSizeColumnWidth: bool(!widths), outlineStyle: num(0),
        } }],
        values: [{ properties: {
          fontSize: num(fontSize), fontFamily: str("Segoe UI"), wordWrap: bool(wrap),
          fontColorPrimary: color(C.text), fontColorSecondary: color(C.text),
          backColorPrimary: color(C.surface), backColorSecondary: color(C.canvas), outlineStyle: num(0),
        } }],
        grid: [{ properties: { gridHorizontal: bool(true), gridHorizontalColor: color(C.grid), gridVertical: bool(false), rowPadding: num(6) } }],
        total: [{ properties: { totals: bool(false) } }],
        ...(widths ? { columnWidth: columns.map(([, entity, prop], i) => ({
          properties: { value: num(widths[i]) }, selector: { metadata: `${entity}.${prop}` } })) } : {}),
      },
      visualContainerObjects: { ...vco({ padding: 12 }), stylePreset: [{ properties: { name: str("None") } }], ...altText(alt) },
    },
  };
}

// ---- page 1: store brief -------------------------------------------------------------------------------------------
function briefPage() {
  const sections = readCsv("Section.csv").sort((a, b) => Number(a["Section Order"]) - Number(b["Section Order"]));
  const titles = Object.fromEntries(sections.map((row) => [row.Section, row.Title]));
  const lines = readCsv("BriefLine.csv");
  const colX = (i) => DESKTOP.columns.x + i * (DESKTOP.columns.width + DESKTOP.columns.gap);
  const desktopWidth = (section) => (section === "Before" ? DESKTOP.before.width : DESKTOP.columns.width);
  const desktopNeeds = lineNeeds(lines, "desktop", desktopWidth);
  const phoneNeeds = lineNeeds(lines, "phone", () => PHONE_WIDTH);
  const visuals = [];

  // Verification only: `--select LR1233` saves that store as the dropdown pick. The shipped report saves no pick, so
  // the forced single select opens on the first store in visit order (the next visit).
  const pickIndex = process.argv.indexOf("--select");
  const pickCode = pickIndex > 0 ? process.argv[pickIndex + 1] : null;
  const pick = pickCode ? readCsv("Store.csv").find((row) => row.StoreKey === pickCode) : null;
  if (pickCode && !pick) throw new Error(`Unknown store ${pickCode}`);
  const pickFilter = pick ? { filter: { filter: {
    Version: 2,
    From: [{ Name: "s", Entity: "Store", Type: 0 }],
    Where: [{ Condition: { In: {
      Expressions: [{ Column: { Expression: { SourceRef: { Source: "s" } }, Property: "Route Label" } }],
      Values: [[{ Literal: { Value: `'${pick["Route Label"].replace(/'/g, "''")}'` } }]],
    } } }],
  } } } : {};

  visuals.push(textbox("page_title", DESKTOP.title, { x: 16, y: PHONE.title, width: PHONE_WIDTH - 16, height: 32 }, "Store brief",
    { desktop: TYPE.desktop.title, phone: TYPE.phone.title }, "Page title: store brief"));
  const subtitle = { label: null, value: ["Build Info", "Route Subtitle"], valueSize: TYPE.desktop.subtitle, valueColour: C.muted, fill: C.canvas, inset: 0 };
  visuals.push(card("route_subtitle", DESKTOP.subtitle, { x: 0, y: PHONE.subtitle, width: PHONE_WIDTH, height: PHONE.subtitleHeight }, subtitle,
    { framed: false, alt: "Whose stores these are, the two-week window and the stores and calls in it",
      phoneSpec: { ...subtitle, valueSize: TYPE.phone.subtitle } }));
  visuals.push(slicer("scope_slicer", DESKTOP.scope, { x: 0, y: PHONE.scope, width: PHONE_WIDTH, height: PHONE.scopeHeight }, ["Scope", "Scope"],
    { mode: "Dropdown", header: "Show",
      alt: "For a signed-in SM: My stores, or All pilot stores when covering another route. Everyone else sees every pilot store." }));
  visuals.push(slicer("store_slicer", DESKTOP.slicer, { x: 0, y: PHONE.slicer, width: PHONE_WIDTH, height: 76 }, ["Store", "Route Label"],
    { mode: "Dropdown", header: "Store (next visit order)", pickFilter,
      filters: [measureFilter("store_slicer", "Store", "Store In Scope")],
      alt: "Store dropdown in next-visit order. Pick a store, or type to search; it opens on your next visit." }));
  const header = { label: "STORE", value: ["Store", "Store Heading"], refs: [["Store", "Store Visit Note"], ["Store", "Store Range Note"]],
                   valueSize: TYPE.desktop.store, labelHeading: true };
  visuals.push(card("store_header", DESKTOP.header, { x: 0, y: PHONE.header, width: PHONE_WIDTH, height: PHONE.headerHeight }, header,
    { framed: true, alt: "Store header: name and LR code, the SM, next visit, call frequency, calls planned, tier, cooler and expected range",
      phoneSpec: { ...header, valueSize: TYPE.phone.store } }));

  // Desktop positions: the Before band across the page, then the grid columns stacked top to bottom.
  const desktopPos = {};
  const beforeHeight = tileHeight("desktop", "Before", desktopNeeds.Before);
  desktopPos.Before = { ...DESKTOP.before, height: beforeHeight };
  const gridTop = DESKTOP.before.y + beforeHeight + DESKTOP.gap;
  let bottom = gridTop;
  DESKTOP.grid.forEach((stack, i) => {
    let y = gridTop;
    for (const section of stack) {
      const height = section === "Offers" ? CARD_HEIGHT.desktop : tileHeight("desktop", section, desktopNeeds[section]);
      desktopPos[section] = { x: colX(i), y, width: DESKTOP.columns.width, height };
      y += height + DESKTOP.gap;
    }
    bottom = Math.max(bottom, y);
  });

  let phoneY = PHONE.header + PHONE.headerHeight + PHONE.gap;
  for (const { Section: section } of sections) {
    const title = titles[section];
    const height = section === "Offers" ? CARD_HEIGHT.phone : tileHeight("phone", section, phoneNeeds[section]);
    const pos = desktopPos[section];
    const mobile = { x: 0, y: phoneY, width: PHONE_WIDTH, height };
    phoneY += height + PHONE.gap;
    const spec = { label: title.toUpperCase(), value: ["Tile", "Tile Headline"], refs: [["Tile", "Tile Caption"]],
                   accent: ["Tile", "Tile Severity"], labelHeading: true };
    const key = `tile_${section.toLowerCase()}`;
    if (section === "Offers") {
      visuals.push(card(`${key}_card`, pos, mobile, spec,
        { framed: true, alt: `${title} tile: ${title.toLowerCase()} for the picked store`, filterSection: section }));
      continue;
    }
    visuals.push(linesTable(`${key}_lines`, pos, mobile, section, title,
      `${title}: the picked store's lines in order. A red dot marks something to fix.`));
    visuals.push(card(`${key}_card`, { ...pos, height: CARD_HEIGHT.desktop }, { ...mobile, height: CARD_HEIGHT.phone }, spec,
      { framed: false, alt: `${title} tile: headline figure and caption for the picked store. A red bar on the left means something to fix.`,
        filterSection: section }));
  }
  const footerY = bottom;
  const footer = { label: null, value: ["Build Info", "Footer Note"], valueSize: TYPE.desktop.footer, valueColour: C.muted, fill: C.canvas, inset: 0 };
  visuals.push(card("page_footer", { x: 32, y: footerY, width: 1856, height: 44 }, { x: 0, y: phoneY, width: PHONE_WIDTH, height: 56 }, footer,
    { framed: false, alt: "Data dates and sources behind every figure on the page", phoneSpec: { ...footer, valueSize: TYPE.phone.footer } }));
  // Verification only: `--fit-page` shows the whole page in one screenshot. Shipped: fit to width and scroll.
  return { visuals, height: Math.max(1080, up(footerY + 44 + 24, 8)),
           displayOption: process.argv.includes("--fit-page") ? "FitToPage" : "FitToWidth" };
}

// ---- page 2: pilot tracking ----------------------------------------------------------------------------------------
function trackingPage() {
  const visuals = [];
  visuals.push(textbox("tracking_title", { x: 48, y: 12, width: 1200, height: 36 }, null, "Pilot tracking",
    { desktop: TYPE.desktop.title }, "Page title: pilot tracking"));
  visuals.push(textbox("tracking_intro", { x: 48, y: 52, width: 1800, height: 32 }, null,
    "Top row: the baseline before the pilot (calls since 21 Sep 2026 and each store's latest audits). Second row: use of the app and the agent, which fills in once the pilot runs.",
    { desktop: 11 }, "What this page shows", { colour: C.muted, font: "Segoe UI" }));
  const cardRow = (key, y, measures, alt) => ({
    key, pos: { x: 32, y, width: 1856, height: 130 }, mobile: null,
    visual: {
      visualType: "cardVisual",
      query: { queryState: { Data: { projections: measures.map(([e, p]) => proj(measure(e, p), e, p)) } } },
      objects: {
        value: [{ properties: { fontSize: num(22), fontFamily: str("Segoe UI Semibold"), fontColor: color(C.text) }, selector: { id: "default" } }],
        label: [{ properties: { show: bool(true), fontSize: num(10), fontColor: color(C.muted), position: str("aboveValue") }, selector: { id: "default" } }],
        fillCustom: [{ properties: { show: bool(true), fillColor: color(C.surface), transparency: num(0) }, selector: { id: "default" } }],
        outline: [{ properties: { show: bool(false) }, selector: { id: "default" } }],
      },
      visualContainerObjects: { ...vco({ padding: 8 }), ...altText(alt) },
    },
  });
  visuals.push(cardRow("tracking_kpis", 96, [["Tracking Baseline", "Pilot Stores"], ["Tracking Baseline", "Calls Planned In Window"],
    ["Tracking Baseline", "Call Completion"], ["Tracking Baseline", "Tier 1 Share"], ["Tracking Baseline", "Gap Closure Rate"],
    ["Route KPI", "Pilot Space Share"]], "Pilot baseline: stores, calls planned, call completion, Tier 1, gap closure and space"));
  visuals.push(cardRow("tracking_usage", 238, [["Tracking Baseline", "Questions Asked"], ["Tracking Baseline", "Answered Straight Away"],
    ["Tracking Baseline", "Not Understood"], ["Tracking Baseline", "Briefs Opened"], ["Tracking Baseline", "Outcomes Logged"],
    ["Tracking Baseline", "Looks Wrong Reports"]],
    "Pilot use: questions asked, answered straight away, not understood, briefs opened, outcomes logged and 'looks wrong' reports"));
  visuals.push(tableVisual("tracking_table", { x: 32, y: 384, width: 1856, height: 450 }, [
    ["c", "Tracking Baseline", "SM", "SM"], ["c", "Tracking Baseline", "Stores", "Stores"],
    ["c", "Tracking Baseline", "Calls Planned", "Calls planned"], ["c", "Tracking Baseline", "Completion", "Calls completed since 21 Sep"],
    ["c", "Tracking Baseline", "Tier 1", "Tier 1"], ["c", "Tracking Baseline", "Tier 1 To Fix", "Tier 1 to fix for 95%"],
    ["c", "Tracking Baseline", "Gap Closure", "Gaps closed between audits"], ["c", "Tracking Baseline", "Space", "Space share"],
    ["c", "Tracking Baseline", "Relays", "Relays this quarter"], ["c", "Tracking Baseline", "WHS Stores", "WHS stores"],
    ["c", "SM Directory", "Login Status", "Login"],
  ], { alt: "Baseline per pilot SM", sort: ["Tracking Baseline", "SM"] }));
  visuals.push(textbox("tracking_method", { x: 48, y: 850, width: 1800, height: 220 }, null, [
    "How the pilot is measured",
    "Use: briefs opened in the two hours before a call (the 'Rep Brief Asks' list from the app and the agent, joined to field system visits).",
    "Behaviour: outcomes logged against the priorities shown (Fixed, Agreed, Refused, Wholesaler out of stock, Not now).",
    "Result: gaps closed between audits, and Tier 1, space and relays against the bonus pass lines.",
    "Trust: questions answered straight away, questions not understood (words to add to the lookup), 'This looks wrong' reports, and weeks when the data was late.",
    "Design: the 10 pilot SMs against the rest of Impulse, four weeks before and four weeks after go-live.",
  ], { desktop: 11 }, "How the pilot is measured", { font: "Segoe UI" }));
  // Pilot against the comparison group, on the stores and SKUs of the frozen baseline (config/baseline).
  visuals.push(textbox("tracking_compare_title", { x: 48, y: 1090, width: 1200, height: 36 }, null,
    "Pilot against the rest of Impulse", { desktop: TYPE.desktop.title }, "Section title: pilot against the rest of Impulse"));
  visuals.push(textbox("tracking_compare_intro", { x: 48, y: 1130, width: 1800, height: 32 }, null,
    "Tier 1 on the same stores and SKUs as the baseline frozen before go-live (scorecard rules), for the pilot SMs and the other Impulse SMs. The pilot lead is how much more the pilot's Tier 1 has moved.",
    { desktop: 11 }, "What this section shows", { colour: C.muted, font: "Segoe UI" }));
  visuals.push(cardRow("tracking_compare", 1170, [["Tracking Weekly", "Pilot Tier 1 Change"],
    ["Tracking Weekly", "Comparison Tier 1 Change"], ["Tracking Weekly", "Pilot Lead"], ["Tracking Weekly", "Pilot Gaps Closed"],
    ["Tracking Weekly", "Comparison Gaps Closed"]],
    "Pilot against the comparison group: Tier 1 change for each, the pilot lead, and baseline gaps closed for each"));
  visuals.push(tableVisual("tracking_compare_table", { x: 32, y: 1316, width: 1856, height: 560 }, [
    ["c", "Tracking Weekly", "Group", "Group"], ["c", "Tracking Weekly", "SM", "SM"], ["c", "Tracking Weekly", "RSM", "RSM"],
    ["c", "Tracking Weekly", "Stores", "Stores"], ["c", "Tracking Weekly", "Baseline Tier 1", "Tier 1 at baseline"],
    ["c", "Tracking Weekly", "Tier 1", "Tier 1 now"], ["c", "Tracking Weekly", "Change", "Change"],
    ["c", "Tracking Weekly", "Baseline Gaps", "Baseline gaps"], ["c", "Tracking Weekly", "Gaps Rechecked", "Audited again"],
    ["c", "Tracking Weekly", "Gaps Closed", "Closed"], ["c", "Tracking Weekly", "Completion", "Calls completed since the baseline"],
  ], { alt: "Pilot and comparison SMs against the frozen baseline", sort: ["Tracking Weekly", "Group", "Descending"] }));
  return { visuals, height: 1900, displayOption: "FitToWidth" };
}

// ---- page 3: KPI dictionary ----------------------------------------------------------------------------------------
function kpiPage() {
  const visuals = [];
  visuals.push(textbox("kpi_title", { x: 48, y: 12, width: 1200, height: 36 }, null, "KPI dictionary",
    { desktop: TYPE.desktop.title }, "Page title: KPI dictionary"));
  visuals.push(textbox("kpi_intro", { x: 48, y: 52, width: 1800, height: 32 }, null,
    "The master KPI set: the quarterly bonus parts (pass lines from kpi_rules.csv) and the pilot's own measures. One definition everywhere: brief, scorecard and bonus.",
    { desktop: 11 }, "What this page shows", { colour: C.muted, font: "Segoe UI" }));
  visuals.push(tableVisual("kpi_table", { x: 32, y: 100, width: 1856, height: 950 }, [
    ["c", "KPI Dictionary", "KPI", "KPI"], ["c", "KPI Dictionary", "Bonus", "Bonus"],
    ["c", "KPI Dictionary", "Definition", "Definition"], ["c", "KPI Dictionary", "Pass Line", "Pass line"],
    ["c", "KPI Dictionary", "Source", "Source"], ["c", "KPI Dictionary", "Shown In", "Shown in"],
  ], { alt: "The master KPI set, bonus KPIs first", wrap: true, fontSize: 10, sort: ["KPI Dictionary", "KPI"],
       widths: [230, 120, 470, 300, 330, 340] }));
  return { visuals, height: 1080, displayOption: "FitToPage" };
}

function theme() {
  const body = {
    dataColors: C.series, background: C.canvas, foreground: C.text, firstLevelElements: C.text,
    secondLevelElements: C.muted, thirdLevelElements: C.grid, fourthLevelElements: C.muted,
    secondaryBackground: C.surface, tableAccent: C.accent,
    good: C.positive, neutral: C.muted, bad: C.negative, maximum: C.accent, center: C.accentAlt, minimum: C.surface, null: C.muted,
    textClasses: {
      callout: { fontSize: 20, fontFace: "Segoe UI Semibold", color: C.text },
      title: { fontSize: 14, fontFace: "Segoe UI Semibold", color: C.text },
      header: { fontSize: 12, fontFace: "Segoe UI Semibold", color: C.text },
      label: { fontSize: 11, fontFace: "Segoe UI", color: C.muted },
    },
    visualStyles: {
      "*": { "*": {
        background: [{ show: true, color: { solid: { color: C.surface } }, transparency: 0 }],
        border: [{ show: true, color: { solid: { color: C.grid } }, radius: 8 }],
        dropShadow: [{ show: false }],
        padding: [{ top: 8, bottom: 8, left: 8, right: 8 }],
        title: [{ fontColor: { solid: { color: C.text } } }],
      } },
      tableEx: { "*": {
        columnHeaders: [{ backColor: { solid: { color: C.surface } }, fontColor: { solid: { color: C.surface } } }],
        values: [{ backColorPrimary: { solid: { color: C.surface } }, backColorSecondary: { solid: { color: C.surface } }, fontColorPrimary: { solid: { color: C.text } }, fontColorSecondary: { solid: { color: C.text } } }],
      } },
      cardVisual: { "*": {
        value: [{ $id: "default", bold: false }],
        label: [{ $id: "default", show: true }],
        cardCalloutArea: [{ paddingUniform: 0 }],
        title: [{ show: false }],
        spacing: [{ verticalSpacing: 2 }],
      } },
      textbox: { "*": {
        padding: [{ top: 0, bottom: 0, left: 0, right: 0 }],
        background: [{ show: false }],
        border: [{ show: false }],
      } },
      slicer: { "*": {
        header: [{ fontFamily: "Segoe UI Semibold", textSize: 10, fontColor: { solid: { color: C.muted } }, outlineStyle: 0 }],
        items: [{ fontFamily: "Segoe UI", textSize: 11, fontColor: { solid: { color: C.text } }, background: { solid: { color: C.surface } } }],
      } },
    },
  };
  const hash = crypto.createHash("sha1").update(JSON.stringify(body)).digest("hex").slice(0, 8);
  const name = `ClientScorecardDark-${hash}.json`;
  return { name, json: { name, ...body } };
}

function pageObjects() {
  return {
    background: [{ properties: { color: color(C.canvas), transparency: num(0) } }],
    outspace: [{ properties: { color: color(C.canvas), transparency: num(0) } }],
    outspacePane: [{ properties: {
      backgroundColor: color(C.surface), foregroundColor: color(C.text), border: bool(true), borderColor: color(C.grid),
      checkboxAndApplyColor: color(C.accent), inputBoxColor: color(C.canvas),
    } }],
    filterCard: [
      { properties: { backgroundColor: color(C.surface), foregroundColor: color(C.text), border: bool(true), borderColor: color(C.grid), inputBoxColor: color(C.canvas) }, selector: { id: "Available" } },
      { properties: { backgroundColor: color(C.canvas), foregroundColor: color(C.text), border: bool(true), borderColor: color(C.accent), inputBoxColor: color(C.surface) }, selector: { id: "Applied" } },
    ],
  };
}

function writePage(pageId, displayName, { visuals, height, displayOption }, { phone }) {
  const pageDir = path.join(DEF, "pages", pageId);
  const names = visuals.map((v) => id(`${pageId}:${v.key}`));
  const existing = path.join(pageDir, "page.json");
  const page = fs.existsSync(existing) ? JSON.parse(fs.readFileSync(existing, "utf8")) : { $schema: PAGE_SCHEMA, name: pageId };
  Object.assign(page, { displayName, displayOption, height, width: 1920, objects: pageObjects() });
  // Only the slicers filter the page; tapping a tile, a line or a table row must not filter the rest.
  page.visualInteractions = visuals.flatMap((source, i) => !source.interactive ? [] : names
    .filter((_, j) => j !== i)
    .map((target) => ({ source: names[i], target, type: "NoFilter" })));
  if (!page.visualInteractions.length) delete page.visualInteractions;
  writeJson(existing, page);

  const visualsDir = path.join(pageDir, "visuals");
  fs.rmSync(visualsDir, { recursive: true, force: true });
  // Verification only: `--phone-from 600 [--phone-to 1200]` keeps phone visuals that start in that band and moves them
  // up under the pinned store dropdown, so a screenshot of Desktop's phone preview (about 550 px tall) can show any part
  // of the page. Never shipped.
  const fromIndex = process.argv.indexOf("--phone-from");
  const phoneFrom = fromIndex > 0 ? Number(process.argv[fromIndex + 1]) : 0;
  const toIndex = process.argv.indexOf("--phone-to");
  const phoneTo = toIndex > 0 ? Number(process.argv[toIndex + 1]) : Infinity;
  // z keeps each tile's card above its table; tab order reads the card (title, headline) before the lines.
  const reading = [];
  visuals.forEach((v, i) => {
    if (v.readAfterNext) return;
    reading.push(i);
    if (i > 0 && visuals[i - 1].readAfterNext) reading.push(i - 1);
  });
  const tabOrder = new Map(reading.map((index, n) => [index, (n + 1) * 1000]));
  const slicing = phone && (phoneFrom > 0 || phoneTo < Infinity);
  const pinnedKeys = new Set(["store_slicer"]);
  const sliceTop = slicing ? 84 : 0;
  visuals.forEach((v, i) => {
    const name = names[i];
    const z = (i + 1) * 1000;
    const tab = tabOrder.get(i);
    writeJson(path.join(visualsDir, name, "visual.json"), {
      $schema: VISUAL_SCHEMA, name, position: { ...v.pos, z, tabOrder: tab }, visual: v.visual,
      ...(v.filterConfig ? { filterConfig: v.filterConfig } : {}),
    });
    if (!phone || !v.mobile) return;
    const pinned = slicing && pinnedKeys.has(v.key);
    if (!pinned && (v.mobile.y < phoneFrom || v.mobile.y >= phoneTo)) return;
    const y = pinned ? 0 : v.mobile.y - phoneFrom + sliceTop;
    writeJson(path.join(visualsDir, name, "mobile.json"), {
      $schema: MOBILE_SCHEMA, position: { ...v.mobile, y, z, tabOrder: tab },
      ...(Object.keys(v.mobileObjects || {}).length ? { objects: v.mobileObjects } : {}),
      ...(v.mobileVco ? { visualContainerObjects: v.mobileVco } : {}),
    });
  });
  return { visuals: visuals.length, interactions: (page.visualInteractions || []).length, height };
}

function main() {
  const reportJsonPath = path.join(DEF, "report.json");
  const report = JSON.parse(fs.readFileSync(reportJsonPath, "utf8"));
  const t = theme();
  const rrDir = path.join(REPORT, "StaticResources", "RegisteredResources");
  fs.rmSync(rrDir, { recursive: true, force: true });
  writeJson(path.join(rrDir, t.name), t.json);
  report.themeCollection.customTheme = { name: t.name, reportVersionAtImport: report.themeCollection.baseTheme.reportVersionAtImport, type: "RegisteredResources" };
  report.resourcePackages = report.resourcePackages.filter((p) => p.type !== "RegisteredResources");
  report.resourcePackages.push({ name: "RegisteredResources", type: "RegisteredResources", items: [{ name: t.name, path: t.name, type: "CustomTheme" }] });
  // Don't remember each viewer's last store: the report opens on the next visit every time.
  report.settings = { ...report.settings, isPersistentUserStateDisabled: true };
  writeJson(reportJsonPath, report);

  const pagesDir = path.join(DEF, "pages");
  for (const folder of fs.readdirSync(pagesDir)) {
    const full = path.join(pagesDir, folder);
    if (fs.statSync(full).isDirectory() && !Object.values(PAGE_IDS).includes(folder)) fs.rmSync(full, { recursive: true, force: true });
  }
  const results = [
    writePage(PAGE_IDS.brief, "Store brief", briefPage(), { phone: true }),
    writePage(PAGE_IDS.tracking, "Pilot tracking", trackingPage(), { phone: false }),
    writePage(PAGE_IDS.kpis, "KPI dictionary", kpiPage(), { phone: false }),
  ];
  writeJson(path.join(pagesDir, "pages.json"), {
    $schema: PAGES_SCHEMA, pageOrder: [PAGE_IDS.brief, PAGE_IDS.tracking, PAGE_IDS.kpis], activePageName: PAGE_IDS.brief,
  });
  console.log(results.map((r, i) => `page ${i + 1}: ${r.visuals} visuals, ${r.interactions} interaction overrides, ${r.height}px`).join("; ") +
    `; theme ${t.name}` + (process.argv.includes("--select") ? ` (verification pick: ${process.argv[process.argv.indexOf("--select") + 1]})` : ""));
}

main();
