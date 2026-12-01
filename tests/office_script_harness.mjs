// Runs the agent's Office Script (agent_kit/RepBriefAnswer.ts) in Node against the workbook's tables, for
// tests/test_agent_kit.py. Types are stripped with Node's own stripTypeScriptTypes; the ExcelScript workbook is a mock
// that serves the tables the test read from Rep_Brief_Agent_Data.xlsx.
//
//   node tests/office_script_harness.mjs <script.ts> <tables.json> <cases.json>
//
// tables.json: {"TableName": {"headers": [...], "rows": [[...], ...]}}; cases.json: [{text, login, lastStore, today,
// lastCandidates, lastSection, viewAs}] (viewAs left out = not passed, as a flow saved before it existed runs it).
// Prints a JSON array of the script's answers, each with the characters of workbook data it read ("bytes").
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import vm from "node:vm";

const [scriptPath, tablesPath, casesPath] = process.argv.slice(2);
const source = stripTypeScriptTypes(readFileSync(scriptPath, "utf8"));
const tables = JSON.parse(readFileSync(tablesPath, "utf8"));
const cases = JSON.parse(readFileSync(casesPath, "utf8"));

let bytes = 0;
const range = (values) => {
  const size = JSON.stringify(values).length;
  return {
    getValues: () => { bytes += size; return values; },
    getCell: (row, col) => ({ getValue: () => { bytes += String(values[row][col]).length; return values[row][col]; } }),
  };
};
const cache = {};
const workbook = {
  getTable(name) {
    const table = tables[name];
    if (!table) return undefined;
    if (!cache[name]) {
      const columns = {};
      cache[name] = {
        getName: () => name,
        getHeaderRowRange: (() => { const r = range([table.headers]); return () => r; })(),
        getRangeBetweenHeaderAndTotal: (() => { const r = range(table.rows); return () => r; })(),
        getColumnByName(header) {
          const index = table.headers.indexOf(header);
          if (index < 0) return undefined;
          if (!columns[header]) {
            const r = range(table.rows.map((row) => [row[index]]));
            columns[header] = { getRangeBetweenHeaderAndTotal: () => r };
          }
          return columns[header];
        },
      };
    }
    return cache[name];
  },
};

const context = vm.createContext({});
vm.runInContext(source, context, { filename: scriptPath });
const results = cases.map((item) => {
  bytes = 0;
  const answer = context.main(workbook, item.text, item.login, item.lastStore, item.today, item.lastCandidates,
    item.lastSection, ...("viewAs" in item ? [item.viewAs] : []));
  return { ...answer, bytes };
});
process.stdout.write(JSON.stringify(results));
