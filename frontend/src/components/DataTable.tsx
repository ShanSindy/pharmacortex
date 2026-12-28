import { useMemo, useState, type ReactNode } from "react";

export interface Column<T> {
  key: string;
  header: string;
  numeric?: boolean;
  render?: (row: T) => ReactNode;
  sortValue?: (row: T) => number | string | null;
}

interface Props<T> {
  caption: string;
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  empty?: string;
  captionHidden?: boolean;
}

export function DataTable<T>({ caption, rows, columns, rowKey, empty = "No rows.", captionHidden }: Props<T>) {
  const [sort, setSort] = useState<{ key: string; dir: "ascending" | "descending" } | null>(null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    const val = (r: T) => (col?.sortValue ? col.sortValue(r) : ((r as Record<string, unknown>)[sort.key] as number | string));
    const out = [...rows].sort((a, b) => {
      const x = val(a), y = val(b);
      if (x === y) return 0;
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x < y ? -1 : 1) * (sort.dir === "ascending" ? 1 : -1);
    });
    return out;
  }, [rows, sort, columns]);

  const toggle = (key: string) => setSort((s) => (s?.key === key ? { key, dir: s.dir === "ascending" ? "descending" : "ascending" } : { key, dir: "ascending" }));

  return (
    <div className={rows.length > 20 ? "table-wrap table-long" : "table-wrap"} tabIndex={0} role="group" aria-label={caption}>
      <table className={`table table-stack${columns.length >= 10 ? " cols-wide" : columns.length >= 7 ? " cols-mid" : columns.length <= 5 ? " cols-few" : " cols-six"}`} role="table">
        <caption className={captionHidden ? "visually-hidden" : undefined}>{caption}</caption>
        <thead role="rowgroup">
          <tr role="row">
            {columns.map((c) => (
              <th key={c.key} scope="col" role="columnheader" className={c.numeric ? "num" : undefined} aria-sort={sort?.key === c.key ? sort.dir : undefined}>
                <button type="button" className="th-sort" onClick={() => toggle(c.key)}>
                  {c.header}
                  <span aria-hidden="true" className="sort-mark">{sort?.key === c.key ? (sort.dir === "ascending" ? "▲" : "▼") : "↕"}</span>
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup">
          {sorted.length === 0 ? (
            <tr role="row"><td role="cell" colSpan={columns.length} className="empty-cell"><span className="empty-text">{empty}</span></td></tr>
          ) : (
            sorted.map((r) => (
              <tr key={rowKey(r)} role="row">
                {columns.map((c) => (
                  <td key={c.key} role="cell" data-label={c.header} className={c.numeric ? "num" : undefined}><div className="cell">{c.render ? c.render(r) : String((r as Record<string, unknown>)[c.key] ?? "—")}</div></td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
