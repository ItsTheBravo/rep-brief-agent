// The few ExcelScript API members agent_kit/RepBriefAnswer.ts uses, for a local type check only
// (tests/test_agent_kit.py runs tsc --strict with this file when tsc is installed). Excel supplies the real
// definitions: https://learn.microsoft.com/javascript/api/office-scripts/excelscript
// Lookups that can miss are typed "| undefined" so the script must check them, whichever way Excel types them.
declare namespace ExcelScript {
  interface Workbook {
    getTable(key: string): Table | undefined;
  }
  interface Table {
    getName(): string;
    getHeaderRowRange(): Range;
    getRangeBetweenHeaderAndTotal(): Range;
    getColumnByName(key: string): TableColumn | undefined;
  }
  interface TableColumn {
    getRangeBetweenHeaderAndTotal(): Range;
  }
  interface Range {
    getValues(): (string | number | boolean)[][];
    getCell(row: number, column: number): Range;
    getValue(): string | number | boolean;
  }
}
