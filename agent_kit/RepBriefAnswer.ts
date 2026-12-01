/**
 * Rep Brief agent: answer one message with the same fixed lookup as the Rep Brief app. No AI, no guessing.
 *
 * Power Automate runs this with "Run script" against Rep_Brief_Agent_Data.xlsx, which tools/build_agent_kit.py
 * rebuilds each week (replace the file; this script doesn't change). Every word of every reply comes from the
 * workbook's Replies, Routes and Stores tables. tests/test_agent_kit.py runs this exact file against the golden phrase
 * set and checks each answer against the Python reference (tools/store_lookup.py and tools/agent_replies.py).
 *
 * Steps (as in tools/store_lookup.py): normalise; word map (pairs first); an LR code picks its store; otherwise the
 * best alias match (Kind, then most words, then longest); several stores means a list to pick from (own route first,
 * then next visit, then name), never a guess; the question is the intent phrase with the most words (then characters,
 * then table order); a follow-up question about the open store only if every word is a question or follow-up word.
 * Route-level questions (my calls [day], my scorecard, next store, stores with gaps) need no store; a store question
 * with no store named and none open falls back to the route-level answer under the same every-word rule.
 *
 * A chain named with a place where that chain has no store (the best match is the place word alone) keeps only the
 * place's stores of that chain (Stores.Chains); if none, "otherchain" lists the asker's own stores there to pick from
 * (their route's; every pilot store for a login outside the SM directory) and "nochain" says they have none there.
 * "2" or "the second one" right after a list (lastCandidates, lastSection) opens that store; a number in the matched
 * question ("tier 1", "top 3", "next one") isn't a pick.
 *
 * "view as <SM>" from an owner (Settings: Owners) makes route questions answer as that SM, with their stores first in
 * lists; the topic sends the SM back as viewAs with every message, and "view as me" ends it. The answer's sm stays the
 * asker's own SM, for the question log.
 */

interface Answer {
  status: string;      // store | candidates | route | help | none | scorecard | next | gaps | otherchain | nochain | viewas
  store: string;       // the LR code, when status is "store" (or "next" with a call found)
  section: string;     // the tile asked about (Brief = all tiles)
  candidates: string;  // LR codes separated by "|", when status is "candidates" or "otherchain"
  reply: string;       // the message to send, exactly as it is
  sm: string;          // the SM the login belongs to ("" if not in the SM directory)
  build: string;       // when the data was built
  viewas: string;      // the SM an owner is viewing as from now on ("" for their own view)
}

interface Rows {
  headers: string[];
  values: (string | number | boolean)[][];
}

interface StoreInfo {
  sm: string;
  routeSort: number;
  name: string;
  option: string;
  gaps: number;
  gapNote: string;
  chains: string;      // its chains, " bannerm bannero " (every chain word in its full name)
}

interface Call {
  key: string;
  date: string;
  order: number;
}

interface SectionMatch {
  section: string;
  matched: string;
  rank: (string | number)[];
}

const DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function isoDate(iso: string): Date {
  const parts = String(iso).slice(0, 10).split("-").map((part) => Number(part));
  return new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
}

function dayLabel(iso: string): string {
  const day = isoDate(iso);
  return `${DAY_NAMES[day.getUTCDay()]} ${day.getUTCDate()} ${MONTH_NAMES[day.getUTCMonth()]}`;
}

function addDays(iso: string, days: number): string {
  return new Date(isoDate(iso).getTime() + days * 86400000).toISOString().slice(0, 10);
}

function pairs(text: string): Map<string, string> {
  const out = new Map<string, string>();
  String(text || "").split("|").filter((item) => item.length > 0).forEach((item) => {
    const at = item.indexOf("=");
    out.set(item.slice(0, at), item.slice(at + 1));
  });
  return out;
}

function withNote(reply: string, note: string): string {
  if (!note) return reply;
  const at = reply.indexOf("\n\n");
  const head = at < 0 ? reply : reply.slice(0, at);
  const rest = at < 0 ? "" : reply.slice(at + 2);
  return [head, note, rest].filter((part) => part.length > 0).join("\n\n");
}

function inCallOrder(calls: Call[]): Call[] {
  return calls.slice().sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : a.order - b.order));
}

function getTable(workbook: ExcelScript.Workbook, name: string): ExcelScript.Table {
  const table = workbook.getTable(name);
  if (!table) {
    throw new Error(`Rep_Brief_Agent_Data.xlsx has no ${name} table.`);
  }
  return table;
}

function columnRange(table: ExcelScript.Table, name: string): ExcelScript.Range {
  const found = table.getColumnByName(name);
  if (!found) {
    throw new Error(`The ${table.getName()} table has no ${name} column.`);
  }
  return found.getRangeBetweenHeaderAndTotal();
}

function readRows(workbook: ExcelScript.Workbook, name: string): Rows {
  const table = getTable(workbook, name);
  const headers = table.getHeaderRowRange().getValues()[0].map((header) => String(header));
  return { headers: headers, values: table.getRangeBetweenHeaderAndTotal().getValues() };
}

function column(rows: Rows, header: string): string[] {
  const index = rows.headers.indexOf(header);
  if (index < 0) {
    throw new Error(`Column ${header} is missing.`);
  }
  return rows.values.map((row) => String(row[index]));
}

function compare(a: (string | number)[], b: (string | number)[]): number {
  for (let i = 0; i < a.length; i++) {
    const x = a[i];
    const y = b[i];
    if (typeof x === "number" && typeof y === "number") {
      if (x !== y) return x < y ? -1 : 1;
    } else if (String(x) !== String(y)) {
      return String(x) < String(y) ? -1 : 1;
    }
  }
  return 0;
}

function main(workbook: ExcelScript.Workbook, text: string, login: string, lastStore: string, today: string,
  lastCandidates: string, lastSection: string, viewAs: string = ""): Answer {
  const settings = new Map<string, string>();
  const settingRows = readRows(workbook, "Settings");
  const settingValues = column(settingRows, "Value");
  column(settingRows, "Name").forEach((name, i) => settings.set(name, settingValues[i]));
  const defaultSection = settings.get("Default Section") || "Brief";
  const noStoreSections = (settings.get("No Store Sections") || "").split("|");
  const maxCandidates = Number(settings.get("Max Candidates") || "5");
  const noStoreStatus = pairs(settings.get("No Store Status") || "");
  const storeSectionFor = pairs(settings.get("Store Section For") || "");
  const routeFallback = pairs(settings.get("Route Fallback") || "");
  const replySections = (settings.get("Reply Sections") || "").split("|");
  const dayWords = (settings.get("Day Words") || "").split("|");
  const maxGapCalls = Number(settings.get("Max Gap Calls") || "10");
  const staleDays = Number(settings.get("Stale Days") || "8");
  const windowEnd = settings.get("Window End") || "";
  const builtAt = settings.get("Built At") || "";
  const chainNames = pairs(settings.get("Chains") || "");   // chain word -> how a reply names it, in naming order
  const pickWords = pairs(settings.get("Pick Words") || "");
  const pickFiller = (settings.get("Pick Filler") || "").split("|");
  const day0 = String(today || "") || settings.get("Window Start") || "";

  // Who is asking: the login's SM puts their own stores first and gives "my calls". An owner viewing as an SM asks as
  // that SM.
  const directory = readRows(workbook, "SMDirectory");
  const directorySms = column(directory, "SM");
  const who = String(login || "").trim().toLowerCase();
  let ownSm = "";
  column(directory, "Login").forEach((value, i) => {
    if (who && !ownSm && value.toLowerCase() === who) ownSm = directorySms[i];
  });
  const owners = settings.get("Owners") || "";
  const owner = who !== "" && owners.indexOf(`|${who}|`) >= 0;
  const incoming = String(viewAs || "");
  let viewing = owner && directorySms.indexOf(incoming) >= 0 ? incoming : "";

  // The replies: read only the cells needed.
  const replies = getTable(workbook, "Replies");
  const replyKeys = columnRange(replies, "Key").getValues();
  const replyFor = (key: string): string => {
    for (let i = 0; i < replyKeys.length; i++) {
      if (String(replyKeys[i][0]) === key) {
        return String(columnRange(replies, "Text").getCell(i, 0).getValue());
      }
    }
    throw new Error(`Rep_Brief_Agent_Data.xlsx has no reply for ${key}.`);
  };
  const replyOrBlank = (key: string): string => {
    for (let i = 0; i < replyKeys.length; i++) {
      if (String(replyKeys[i][0]) === key) {
        return String(columnRange(replies, "Text").getCell(i, 0).getValue());
      }
    }
    return "";
  };
  // A warning when the brief has run out or is old (second paragraph, so the first line stays the reply line).
  const staleWarning = (): string => {
    if (day0 > windowEnd) return replyFor("stale-ended").replace("{day}", dayLabel(windowEnd));
    const age = Math.round((isoDate(day0).getTime() - isoDate(builtAt).getTime()) / 86400000);
    return age > staleDays ? replyFor("stale-old").replace("{day}", dayLabel(builtAt)).replace("{days}", String(age)) : "";
  };

  // "view as <name>", "view as me": matched on the text before the word map, so a name isn't respelt as a place.
  const plain = (value: string): string => String(value || "").toLowerCase().replace(/[’'‘]/g, "")
    .replace(/[^a-z0-9]+/g, " ").trim();
  const command = plain(text).match(/^(?:view|act|answer) as(?: (.*))?$/);
  if (command) {
    const target = String(command[1] || "").trim();
    const names: string[] = [];
    directorySms.forEach((name) => {
      if (names.indexOf(name) < 0) names.push(name);
    });
    const me = ["me", "myself", "my own", "nobody", "no one", "none", "off", "stop"];
    let said = "";
    if (!owner) {
      said = replyFor("viewas-not-owner");
      viewing = "";
    } else if (me.indexOf(target) >= 0) {
      said = replyFor("viewas-off");
      viewing = "";
    } else {
      const found = names.filter((name) => target !== "" && ` ${plain(name)} `.indexOf(` ${target} `) >= 0);
      if (found.length === 1) {
        said = replyFor("viewas-on").split("{sm}").join(found[0]);
        viewing = found[0];
      } else {
        const listed = (found.length ? found : names).map((name) => `- ${name}`).join("\n");
        said = replyFor(found.length ? "viewas-many" : "viewas-who").split("{names}").join(listed);
      }
    }
    return {
      status: "viewas", store: "", section: "", candidates: "", reply: withNote(said, staleWarning()), sm: ownSm,
      build: builtAt, viewas: viewing,
    };
  }
  const sm = viewing || ownSm;

  const stores = new Map<string, StoreInfo>();
  const storeRows = readRows(workbook, "Stores");
  const storeSms = column(storeRows, "SM");
  const storeSorts = column(storeRows, "RouteSort");
  const storeNames = column(storeRows, "Name");
  const storeOptions = column(storeRows, "Option");
  const storeGaps = column(storeRows, "Tier1Gaps");
  const storeGapNotes = column(storeRows, "GapNote");
  const storeChains = column(storeRows, "Chains");
  column(storeRows, "Key").forEach((key, i) => {
    stores.set(key, {
      sm: storeSms[i], routeSort: Number(storeSorts[i]), name: storeNames[i], option: storeOptions[i],
      gaps: Number(storeGaps[i] || "0"), gapNote: storeGapNotes[i], chains: ` ${String(storeChains[i]).trim()} `,
    });
  });
  // The asker's own stores: their route's, or every pilot store for a login outside the SM directory.
  const isOwn = (key: string): boolean => !sm || (stores.get(key) as StoreInfo).sm === sm;

  const wordMap = new Map<string, string>();
  const wordRows = readRows(workbook, "WordMap");
  const meant = column(wordRows, "Meant");
  column(wordRows, "Heard").forEach((heard, i) => wordMap.set(heard, meant[i]));

  const intentRows = readRows(workbook, "Intents");
  const intentMatches = column(intentRows, "Match");
  const intentSections = column(intentRows, "Section");
  const intentOrders = column(intentRows, "Order");

  const followUpWords = new Set<string>(column(readRows(workbook, "FollowUpWords"), "Word"));
  intentMatches.forEach((match) => match.split(" ").forEach((word) => followUpWords.add(word)));

  const askRows = readRows(workbook, "AskPhrases");
  const askPhrases = new Map<string, string>();
  const askTexts = column(askRows, "Phrase");
  column(askRows, "Section").forEach((section, i) => askPhrases.set(section, askTexts[i]));

  // 1-2. Normalise and apply the word map.
  const normalised = String(text || "").toLowerCase().replace(/[’'‘]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
  const words = normalised ? normalised.split(" ") : [];
  const mapped: string[] = [];
  for (let i = 0; i < words.length; i++) {
    const word = words[i];
    const next = i + 1 < words.length ? words[i + 1] : "";
    const previous = i > 0 ? words[i - 1] : "";
    if (next && wordMap.has(`${word} ${next}`)) {
      mapped.push(wordMap.get(`${word} ${next}`) as string);
    } else if (previous && wordMap.has(`${previous} ${word}`)) {
      continue;
    } else {
      mapped.push(wordMap.has(word) ? (wordMap.get(word) as string) : word);
    }
  }
  const prepared = ` ${mapped.join(" ").split(" ").filter((word) => word.length > 0).join(" ")} `;

  // 5. The question.
  let best: SectionMatch = { section: defaultSection, matched: "", rank: [] };
  intentMatches.forEach((match, i) => {
    if (prepared.indexOf(` ${match} `) < 0) return;
    const rank: (string | number)[] = [-match.split(" ").length, -match.length, Number(intentOrders[i])];
    if (!best.matched || compare(rank, best.rank) < 0) best = { section: intentSections[i], matched: match, rank: rank };
  });
  const section = best.section;
  const storeSection = noStoreSections.indexOf(section) >= 0 ? (storeSectionFor.get(section) || defaultSection) : section;

  // 3-4. The store.
  let status = "none";
  let store = "";
  let answerSection = section;
  let candidates: string[] = [];
  let chainNamed = "";
  let placeNamed = "";
  const code = prepared.match(/ lr ?(\d{4}) /);
  // A pick from the list just shown: exactly one number ("one" only when no other), every other word allowed. A number
  // in the matched question phrase ("tier 1", "top 3", "next one") belongs to the question, so it isn't a pick.
  const listed = String(lastCandidates || "").split("|").filter((key) => key.length > 0);
  let pick = 0;
  if (listed.length && !code) {
    const words = prepared.split(" ").filter((word) => word.length > 0);
    const counted = (best.matched !== "" ? prepared.replace(` ${best.matched} `, " ") : prepared)
      .split(" ").filter((word) => word.length > 0);
    let numbers = counted.filter((word) => pickWords.has(word) && word !== "one").map((word) => Number(pickWords.get(word)));
    if (!numbers.length && counted.indexOf("one") >= 0) numbers = [1];
    const allowed = (word: string): boolean => followUpWords.has(word) || pickFiller.indexOf(word) >= 0 || pickWords.has(word);
    if (numbers.length === 1 && words.every(allowed)) pick = numbers[0];
  }
  if (code && stores.has(`LR${code[1]}`)) {
    status = "store";
    store = `LR${code[1]}`;
    answerSection = storeSection;
  } else if (pick > 0 && pick <= listed.length && stores.has(listed[pick - 1])) {
    status = "store";
    store = listed[pick - 1];
    answerSection = best.matched !== "" ? storeSection
      : (replySections.indexOf(String(lastSection || "")) >= 0 ? String(lastSection) : defaultSection);
  } else {
    const aliasRows = readRows(workbook, "Aliases");
    const aliasStores = column(aliasRows, "StoreKey");
    const aliasKinds = column(aliasRows, "Kind");
    let bestRank: (string | number)[] = [];
    let bestAlias = "";
    let keys: string[] = [];
    column(aliasRows, "Alias").forEach((alias, i) => {
      if (prepared.indexOf(` ${alias} `) < 0 || !stores.has(aliasStores[i])) return;
      const rank: (string | number)[] = [Number(aliasKinds[i]), -alias.split(" ").length, -alias.length];
      const order = bestRank.length ? compare(rank, bestRank) : -1;
      if (order < 0) {
        bestRank = rank;
        bestAlias = alias;
        keys = [aliasStores[i]];
      } else if (order === 0 && keys.indexOf(aliasStores[i]) < 0) {
        keys.push(aliasStores[i]);
      }
    });
    const lastKey = String(lastStore || "");
    const rankOf = (key: string): (string | number)[] => {
      const info = stores.get(key) as StoreInfo;
      return [sm && info.sm === sm ? 0 : 1, info.routeSort, info.name, key];
    };
    // A chain named with a place word alone: keep that chain's stores there; none means "otherchain" or "nochain".
    const named = Array.from(chainNames.keys()).filter((chain) => prepared.indexOf(` ${chain} `) >= 0);
    let otherChain = false;
    if (keys.length && named.length && Number(bestRank[0]) === 3) {
      const inChain = keys.filter((key) => named.some((chain) => (stores.get(key) as StoreInfo).chains.indexOf(` ${chain} `) >= 0));
      if (inChain.length) {
        keys = inChain;
      } else {
        otherChain = true;
      }
    }
    if (keys.length === 0) {
      const followUp = !code && best.matched !== "" && prepared.split(" ").filter((word) => word.length > 0)
        .every((word) => followUpWords.has(word));
      if (stores.has(lastKey) && followUp && noStoreSections.indexOf(section) < 0) {
        status = "store";
        store = lastKey;
      } else if (noStoreSections.indexOf(section) >= 0) {
        status = noStoreStatus.get(section) || "none";
      } else if (followUp && routeFallback.has(section)) {
        status = routeFallback.get(section) as string;
      } else {
        status = "none";
      }
    } else if (otherChain) {
      const mine = keys.sort((a, b) => compare(rankOf(a), rankOf(b))).filter((key) => isOwn(key));
      status = mine.length ? "otherchain" : "nochain";
      candidates = mine.slice(0, maxCandidates);
      answerSection = storeSection;
      chainNamed = named[0];
      placeNamed = bestAlias;
    } else if (keys.length === 1) {
      status = "store";
      store = keys[0];
      answerSection = storeSection;
    } else {
      candidates = keys.sort((a, b) => compare(rankOf(a), rankOf(b))).slice(0, maxCandidates);
      status = "candidates";
      answerSection = storeSection;
    }
  }
  // How a reply names the chain and the place ("bannern", "rush" -> "Bannern", "Rush"), wherever they appear.
  const namedChain = (template: string): string => template.split("{chain}").join(chainNames.get(chainNamed) || chainNamed)
    .split("{place}").join(placeNamed.charAt(0).toUpperCase() + placeNamed.slice(1).toLowerCase());

  // The SM's planned calls, for "next store" and "stores with gaps".
  const callsOf = (who: string): Call[] => {
    const callRows = readRows(workbook, "Calls");
    const callDates = column(callRows, "Date");
    const callOrders = column(callRows, "Order");
    const callKeys = column(callRows, "StoreKey");
    const out: Call[] = [];
    column(callRows, "SM").forEach((owner, i) => {
      if (owner === who) out.push({ key: callKeys[i], date: callDates[i], order: Number(callOrders[i]) });
    });
    return inCallOrder(out);
  };
  let reply = "";
  let note = "";
  if (status === "store") {
    reply = replyFor(`${store}|${answerSection}`);
  } else if (status === "candidates" || status === "otherchain") {
    const numbered = candidates.map((key, i) => `${i + 1}. ${(stores.get(key) as StoreInfo).option}`).join("\n");
    const example = `${candidates[0]} ${askPhrases.get(answerSection) || ""}`;
    const head = status === "candidates" ? replyFor("candidates-head") : namedChain(replyFor("otherchain-head"));
    reply = `${head}\n\n${numbered}\n\n${replyFor("candidates-tip").replace("{example}", example)}`;
  } else if (status === "nochain") {
    reply = namedChain(replyFor("nochain"));
  } else if (status === "route") {
    const dayWord = prepared.split(" ").filter((word) => dayWords.indexOf(word) >= 0)[0] || "";
    if (!sm) {
      reply = replyFor("route-not-sm");
    } else {
      const routes = getTable(workbook, "Routes");
      const routeSms = columnRange(routes, "SM").getValues();
      const routeDays = columnRange(routes, "Date").getValues();
      let found = -1;
      let wanted = "";
      if (dayWord !== "" && dayWord !== "today") {
        // tomorrow, or the next such weekday on or after today
        const weekday = (isoDate(day0).getUTCDay() + 6) % 7;
        wanted = dayWord === "tomorrow" ? addDays(day0, 1) : addDays(day0, ((dayWords.indexOf(dayWord) - 2 - weekday) % 7 + 7) % 7);
      }
      for (let i = 0; i < routeSms.length; i++) {
        const day = String(routeDays[i][0]);
        if (String(routeSms[i][0]) !== sm) continue;
        if (wanted ? day === wanted : day >= day0 && (found < 0 || day < String(routeDays[found][0]))) {
          found = i;
        }
      }
      if (found >= 0) {
        reply = String(columnRange(routes, "Text").getCell(found, 0).getValue());
      } else {
        reply = wanted ? replyFor("route-day-none").replace("{day}", dayLabel(wanted)) : replyFor("route-none");
      }
    }
  } else if (status === "scorecard") {
    reply = (sm ? replyOrBlank(`scorecard|${sm}`) : "") || replyFor("scorecard-not-sm");
  } else if (status === "next") {
    if (!sm) {
      reply = replyFor("next-not-sm");
    } else {
      // The call after the open store on today's route, else today's first call, else the next day's first call.
      const calls = callsOf(sm);
      const todays = calls.filter((call) => call.date === day0);
      const at = todays.map((call) => call.key).indexOf(String(lastStore || ""));
      const after = at >= 0 ? at + 1 : 0;
      let picked: Call | null = null;
      let number = 0;
      let count = 0;
      if (after < todays.length) {
        picked = todays[after];
        number = after + 1;
        count = todays.length;
      } else {
        const later = calls.filter((call) => call.date > day0);
        if (later.length) {
          const sameDay = later.filter((call) => call.date === later[0].date);
          picked = sameDay[0];
          number = 1;
          count = sameDay.length;
        }
      }
      if (!picked) {
        reply = replyFor("next-none");
      } else {
        store = picked.key;
        answerSection = defaultSection;
        reply = replyFor(`${store}|${defaultSection}`);
        note = replyFor("next-note").replace("{day}", dayLabel(picked.date)).replace("{number}", String(number))
          .replace("{count}", String(count));
      }
    }
  } else if (status === "gaps") {
    if (!sm) {
      reply = replyFor("gaps-not-sm");
    } else {
      const seen = new Set<string>();
      const rows: Call[] = [];
      callsOf(sm).forEach((call) => {
        const info = stores.get(call.key);
        if (call.date >= day0 && info && info.gaps > 0 && !seen.has(call.key)) {
          seen.add(call.key);
          rows.push(call);
        }
      });
      if (!rows.length) {
        reply = replyFor("gaps-none").replace("{day}", dayLabel(day0));
      } else {
        const shown = rows.slice(0, maxGapCalls);
        const lines = shown.map((call, i) => {
          const info = stores.get(call.key) as StoreInfo;
          return `${i + 1}. **${info.name} (${call.key})** · ${dayLabel(call.date)} · ${info.gapNote}`;
        });
        if (rows.length > shown.length) lines.push(replyFor("gaps-more").replace("{count}", String(rows.length - shown.length)));
        const head = replyFor("gaps-head").replace("{count}", `${rows.length} store${rows.length === 1 ? "" : "s"}`)
          .replace("{day}", dayLabel(day0));
        reply = `${head}\n\n${lines.join("\n")}\n\n${replyFor("route-tip")}`;
      }
    }
  } else {
    reply = replyFor(status);
  }
  // An owner who isn't an SM and isn't viewing as one is told how to (the example is the directory's first SM).
  if (owner && !sm && ["route", "scorecard", "next", "gaps"].indexOf(status) >= 0) {
    reply += "\n\n" + replyFor("viewas-tip").replace("{example}", String(directorySms[0] || "").split(" ")[0]);
  }
  reply = withNote(withNote(reply, note), staleWarning());
  return {
    status: status, store: store, section: answerSection, candidates: candidates.join("|"), reply: reply, sm: ownSm,
    build: builtAt, viewas: viewing,
  };
}
