"use client";

// Client-side column sorting for small, fully loaded tables. Do not use on server-paginated
// tables: sorting one page would misrepresent the order of the whole result.
import { useMemo, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

export type SortDirection = "asc" | "desc";
type Accessor<T> = (row: T) => string | number | null | undefined;

export function useSortable<T>(rows: T[], accessors: Record<string, Accessor<T>>, initial?: { key: string; direction: SortDirection }) {
  const [sort, setSort] = useState<{ key: string; direction: SortDirection } | null>(initial ?? null);
  const sorted = useMemo(() => {
    if (!sort || !accessors[sort.key]) return rows;
    const read = accessors[sort.key];
    const factor = sort.direction === "asc" ? 1 : -1;
    return [...rows].sort((left, right) => {
      const a = read(left), b = read(right);
      if (a == null && b == null) return 0;
      if (a == null) return 1;
      if (b == null) return -1;
      if (typeof a === "number" && typeof b === "number") return (a - b) * factor;
      return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" }) * factor;
    });
  }, [rows, sort, accessors]);
  const toggle = (key: string) => setSort((current) => current?.key === key ? { key, direction: current.direction === "asc" ? "desc" : "asc" } : { key, direction: "asc" });
  return { rows: sorted, sort, toggle };
}

export function SortHeader({ label, column, sort, onSort }: { label: ReactNode; column: string; sort: { key: string; direction: SortDirection } | null; onSort: (key: string) => void }) {
  const active = sort?.key === column;
  const Icon = !active ? ArrowUpDown : sort.direction === "asc" ? ArrowUp : ArrowDown;
  return (
    <th aria-sort={active ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" className={`sort-header${active ? " active" : ""}`} onClick={() => onSort(column)}>
        <span>{label}</span><Icon size={12} aria-hidden="true" />
      </button>
    </th>
  );
}
