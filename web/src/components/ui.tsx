import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { injuryShort, signed } from "../lib/format";
import { GLOSSARY, type TermKey } from "../lib/glossary";
import type { PickupMove } from "../lib/types";

const TIP_WIDTH = 280;

/** A label with a dotted underline that shows its plain-English definition (lib/glossary) on hover or focus.
 *  With onClick it is the button itself (a sortable column header). The tip is portalled so table scrollers can't clip it. */
export function Term({ t, children, onClick }: { t: TermKey; children?: ReactNode; onClick?: () => void }) {
  const entry = GLOSSARY[t];
  const id = useId();
  const ref = useRef<HTMLElement | null>(null);
  const [at, setAt] = useState<CSSProperties | null>(null);
  const show = () => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const left = Math.max(8, Math.min(r.left, window.innerWidth - TIP_WIDTH - 8));
    setAt(r.bottom + 130 > window.innerHeight ? { left, bottom: window.innerHeight - r.top + 6 } : { left, top: r.bottom + 6 });
  };
  const hide = () => setAt(null);
  useEffect(() => {
    if (!at) return;
    window.addEventListener("scroll", hide, true);
    return () => window.removeEventListener("scroll", hide, true);
  }, [at]);
  const props = {
    className: "term", onMouseEnter: show, onMouseLeave: hide, onFocus: show, onBlur: hide,
    onKeyDown: (e: { key: string }) => e.key === "Escape" && hide(), "aria-describedby": at ? id : undefined,
  };
  const label = children ?? entry.term;
  return (
    <>
      {onClick
        ? <button type="button" ref={(el) => { ref.current = el; }} onClick={onClick} {...props}>{label}</button>
        : <span ref={(el) => { ref.current = el; }} tabIndex={0} {...props}>{label}</span>}
      {at && createPortal(
        <span role="tooltip" id={id} className="term-tip" style={{ ...at, maxWidth: TIP_WIDTH }}><strong>{entry.term}{entry.term.endsWith(".") ? "" : "."}</strong> {entry.def}</span>,
        document.body,
      )}
    </>
  );
}

export type SortDir = "desc" | "asc";

/** Sorting a table that's already on the page: a column's first click puts the highest first, the second the
 *  lowest first, and the third goes back to the order it came in. Rows with no value stay at the bottom. */
export function useSort<K extends string>() {
  const [sort, setSort] = useState<{ key: K; dir: SortDir } | null>(null);
  const toggle = (key: K) => setSort((s) => (s?.key !== key ? { key, dir: "desc" } : s.dir === "desc" ? { key, dir: "asc" } : null));
  const apply = <T,>(rows: T[], value: (row: T, key: K) => number | null | undefined): T[] => {
    if (!sort) return rows;
    const sign = sort.dir === "desc" ? -1 : 1;
    return [...rows].sort((a, b) => {
      const x = value(a, sort.key), y = value(b, sort.key);
      if (x == null || y == null) return (x == null ? 1 : 0) - (y == null ? 1 : 0);
      return sign * (x - y);
    });
  };
  const dir = (key: K): SortDir | undefined => (sort?.key === key ? sort.dir : undefined);
  return { sort, toggle, apply, dir };
}

export const sortArrow = (dir?: SortDir) => (dir === "desc" ? " ▾" : dir === "asc" ? " ▴" : "");
export const ariaSort = (dir?: SortDir) => (dir === "desc" ? "descending" : dir === "asc" ? "ascending" : undefined);

/** A plain column header that sorts its table when clicked (headers with a glossary tip use Term's onClick). */
export function SortTh({ dir, onSort, children, className = "n" }: { dir?: SortDir; onSort: () => void; children: ReactNode; className?: string }) {
  return (
    <th className={className} aria-sort={ariaSort(dir)}>
      <button type="button" className="sort" title="Sort: highest first, then lowest first" onClick={onSort}>{children}{sortArrow(dir)}</button>
    </th>
  );
}

export function PageHead({ title, desc, actions }: { title: ReactNode; desc?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {desc && <p>{desc}</p>}
      </div>
      {actions && <div className="toolbar">{actions}</div>}
    </header>
  );
}

export function Panel({ title, note, actions, children, flush, foot, className = "" }: {
  title?: ReactNode;
  note?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  flush?: boolean;
  foot?: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${flush ? "flush" : ""} ${className}`}>
      {(title || actions) && (
        <div className="panel-head">
          {title ? <h2 className="section">{title}</h2> : <span />}
          {actions && <div className="row">{actions}</div>}
        </div>
      )}
      {note && <p className="panel-note">{note}</p>}
      {children}
      {foot && <p className="panel-foot">{foot}</p>}
    </section>
  );
}

export function Kpis({ children, label }: { children: ReactNode; label?: string }) {
  return (
    <section className="kpis" aria-label={label}>
      {children}
    </section>
  );
}

export function Kpi({ k, v, s, tone }: { k: ReactNode; v: ReactNode; s?: ReactNode; tone?: "up" | "down" | "warn" | "accent" }) {
  return (
    <div className="kpi">
      <span className="k">{k}</span>
      <span className={`v ${tone ?? ""}`}>{v}</span>
      {s != null && <span className="s">{s}</span>}
    </div>
  );
}

export function Notice({ children, level = "info" }: { children: ReactNode; level?: "info" | "warn" | "error" }) {
  return (
    <div className={`notice ${level === "info" ? "" : level}`} role={level === "error" ? "alert" : undefined}>
      {children}
    </div>
  );
}

export function Delta({ value, digits = 1, suffix = "" }: { value: number; digits?: number; suffix?: string }) {
  const cls = Math.abs(value) < 0.5 * 10 ** -digits ? "zero" : value > 0 ? "pos" : "neg";
  return (
    <span className={`delta ${cls}`}>
      {signed(value, digits)}
      {suffix}
    </span>
  );
}

export function Injury({ status }: { status: string }) {
  if (!status || status === "ACTIVE") return null;
  const short = injuryShort[status] ?? status.slice(0, 3);
  const mild = status === "DAY_TO_DAY" || status === "QUESTIONABLE";
  return (
    <abbr className={`inj ${mild ? "mild" : ""}`} title={status.replace(/_/g, " ").toLowerCase()}>
      {short}
    </abbr>
  );
}

/** Player name (clickable to open the inspector) with injury flag and an optional muted suffix. */
export function PlayerName({ name, injury, onOpen, sub }: { name: string; injury?: string; onOpen?: () => void; sub?: ReactNode }) {
  return (
    <span>
      {onOpen ? <button className="linkbtn" onClick={onOpen}>{name}</button> : name}
      {injury && <Injury status={injury} />}
      {sub && <span className="faint small"> {sub}</span>}
    </span>
  );
}

/** A short titled list of reasons for or against something; nothing when there are none. */
export function Points({ title, tone, lines }: { title: string; tone: "up" | "down" | "warn"; lines?: string[] }) {
  if (!lines?.length) return null;
  return (
    <div className="points">
      <h3 className={tone}>{title}</h3>
      <ul>{lines.map((l) => <li key={l}>{l}</li>)}</ul>
    </div>
  );
}

/** Who a pickup replaces: the player dropped, or nobody when there's an open spot (or one after a move to IR). Under
 * it, who else the move costs. */
export function DropName({ m, onOpen }: { m: Pick<PickupMove, "drop" | "drop_name" | "to_ir" | "to_ir_name" | "also">; onOpen?: (id: string) => void }) {
  const id = m.drop;
  const name = m.to_ir ? <span className="muted">Nobody: move {m.to_ir_name ?? "your injured player"} to IR first</span>
    : !id ? <span className="muted" style={{ whiteSpace: "nowrap" }}>Nobody<span className="hide-sm">: open spot</span></span>
      : <PlayerName name={m.drop_name ?? id} onOpen={onOpen && (() => onOpen(id))} />;
  return m.also ? <>{name}<div className="small muted">{m.also}</div></> : name;
}

export function LoadingBlock({ rows = 6 }: { rows?: number }) {
  return (
    <div className="panel" aria-busy="true" aria-label="Loading">
      <div className="stack" style={{ gap: 6 }}>
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="skeleton" style={{ height: 14, width: `${96 - ((i * 17) % 35)}%` }} />
        ))}
      </div>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <strong>{title}</strong>
      {children}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  const msg = error instanceof Error ? error.message : String(error);
  return <Notice level="error">{msg}</Notice>;
}

export function Segmented<T extends string>({ value, onChange, options, label }: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: ReactNode }[];
  label: string;
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} aria-pressed={value === o.value} onClick={() => onChange(o.value)} type="button">
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function SubTabs<T extends string>({ value, onChange, tabs, label }: {
  value: T;
  onChange: (v: T) => void;
  tabs: { value: T; label: ReactNode }[];
  label: string;
}) {
  return (
    <div className="subtabs" role="tablist" aria-label={label}>
      {tabs.map((t) => (
        <button key={t.value} role="tab" aria-selected={value === t.value} onClick={() => onChange(t.value)} type="button">
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Meter({ value, label }: { value: number; label?: string }) {
  const cls = value >= 0.7 ? "hi" : value < 0.55 ? "lo" : "";
  return (
    <span className={`meter ${cls}`} title={label}>
      <span className="track"><span style={{ width: `${Math.round(value * 100)}%` }} /></span>
      <span className="num">{Math.round(value * 100)}%</span>
    </span>
  );
}

export function Tag({ children, tone }: { children: ReactNode; tone?: "up" | "down" | "warn" | "accent" }) {
  return <span className={`tag ${tone ?? ""}`}>{children}</span>;
}

/** Modal dialog with Escape to close and focus restore. */
export function Dialog({ title, onClose, children, className = "" }: {
  title: string; onClose: () => void; children: ReactNode; className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>("input,select,textarea,button")?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      prev?.focus();
    };
  }, [onClose]);
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className={`dialog ${className}`} role="dialog" aria-modal="true" aria-label={title} ref={ref}>
        <h2>{title}</h2>
        {children}
      </div>
    </>
  );
}
