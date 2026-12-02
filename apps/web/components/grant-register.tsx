"use client";

import { localizedError } from "@/i18n/display";
import { formatCurrency, formatShortDate } from "@/i18n/format";
import { useEffect, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { apiRequest } from "@/lib/http";
import type { AuthUser } from "@/lib/auth-types";
import type { ComplianceDocument } from "@/lib/types";

type Totals = { sanctioned_paise: number; received_paise: number; budget_paise: number; spent_paise: number; unspent_paise: number;
  admin_share: number; draft_utilisation: number; reports_pending: number; reports_overdue: number; next_report_due: string | null };
type Grant = { id: string; title: string; funder_name: string; funder_type: string; reference: string; sanctioned_paise: number; currency: string;
  start_date: string | null; end_date: string | null; is_foreign_contribution: boolean; status: string; closing_note: string; totals: Totals; warnings: string[] };
type Detail = Grant & {
  tranches: Array<{ id: string; label: string; expected_on: string | null; expected_paise: number; condition: string; received_on: string | null; received_paise: number; bank_account_label: string }>;
  budget_lines: Array<{ id: string; head: string; budget_paise: number; is_admin_cost: boolean; spent_paise: number }>;
  utilisation: Array<{ id: string; head: string; period_start: string; period_end: string; spent_paise: number; description: string; status: string; entered_by_name: string; confirmed_by: string; has_evidence: boolean }>;
  reports: Array<{ id: string; kind: string; title: string; due_on: string; status: string; submitted_on: string | null }>;
};
type Account = { id: string; label: string; kind: string; active: boolean };

const funderTypes = ["FOUNDATION", "CSR_COMPANY", "GOVERNMENT", "FOREIGN", "INDIVIDUAL", "OTHER"];
const reportKinds = ["NARRATIVE", "FINANCIAL", "UTILISATION_CERTIFICATE"];
const nextStatus: Record<string, string[]> = { PROPOSED: ["SANCTIONED", "CANCELLED"], SANCTIONED: ["ACTIVE", "CANCELLED"], ACTIVE: ["CLOSED", "CANCELLED"] };

export default function GrantRegister({ organizationId, user, documents }: { organizationId: string; user: AuthUser; documents: ComplianceDocument[] }) {
  const uiText = useTranslations();
  const t = useTranslations("Grants");
  const [grants, setGrants] = useState<Grant[]>([]);
  const [selected, setSelected] = useState<Detail | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const canWrite = user.role !== "VIEWER";
  const orgDocuments = documents.filter((item) => item.organization_id === organizationId);
  const money = (paise: number, currency = "INR") => formatCurrency(paise / 100, currency);
  const text = (data: FormData, key: string) => String(data.get(key) || "").trim();
  const paise = (value: string) => Math.round(Number(value || 0) * 100);
  const open = !!selected && !["CLOSED", "CANCELLED"].includes(selected.status);

  async function load(keep?: string) {
    setError("");
    try {
      const [rows, accountRows] = await Promise.all([
        apiRequest<Grant[]>(`/grants?organization_id=${encodeURIComponent(organizationId)}`),
        apiRequest<Account[]>(`/donations/bank-accounts?organization_id=${encodeURIComponent(organizationId)}`).catch(() => []),
      ]);
      setGrants(rows); setAccounts(accountRows);
      if (keep) setSelected(await apiRequest<Detail>(`/grants/${keep}`));
    } catch (reason) { setError(localizedError(reason, uiText, t("loadError"))); }
  }
  useEffect(() => { void load(); }, [organizationId]); // eslint-disable-line react-hooks/exhaustive-deps

  async function act(path: string, method: string, body?: unknown, done = t("saved")): Promise<boolean> {
    setBusy(true); setError(""); setMessage("");
    try {
      const result = await apiRequest<Detail>(path, method, body);
      if (result && "budget_lines" in result) setSelected(result);
      await load(); setMessage(done); return true;
    } catch (reason) { setError(localizedError(reason, uiText, t("saveError"))); return false; }
    finally { setBusy(false); }
  }
  function submit(event: FormEvent<HTMLFormElement>, path: string, build: (data: FormData) => unknown) {
    event.preventDefault();
    const form = event.currentTarget;
    void act(path, "POST", build(new FormData(form))).then((saved) => { if (saved) form.reset(); });
  }
  async function choose(id: string) {
    setError("");
    try { setSelected(await apiRequest<Detail>(`/grants/${id}`)); } catch (reason) { setError(localizedError(reason, uiText, t("loadError"))); }
  }
  function changeStatus(status: string) {
    if (!selected) return;
    let note = "";
    if (status === "CLOSED" || status === "CANCELLED") {
      const answer = window.prompt(t(status === "CLOSED" ? "closePrompt" : "cancelPrompt"));
      if (answer === null) return;
      note = answer.trim();
    }
    void act(`/grants/${selected.id}/status`, "POST", { status, note });
  }
  const documentSelect = (name: string, required = false, label?: string) => <select name={name} required={required} aria-label={label}>
    {!required && <option value="">{t("noDocument")}</option>}
    {required && <option value="">{t("chooseDocument")}</option>}
    {orgDocuments.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
  </select>;

  return <div className="grant-register">
    <div className="notice info"><strong>{t("rulesNotice")}</strong></div>
    {error && <p className="auth-alert error" role="alert">{error}</p>}
    {message && <p className="auth-alert success" role="status">{message}</p>}

    {!selected && <section aria-labelledby="grants-heading">
      <h3 id="grants-heading">{t("title")}</h3>
      <div className="report-table-scroll"><table className="report-table"><thead><tr><th>{t("grant")}</th><th>{t("status")}</th><th>{t("sanctioned")}</th><th>{t("received")}</th><th>{t("spent")}</th><th>{t("nextReport")}</th><th>{t("checks")}</th></tr></thead>
        <tbody>{grants.map((item) => <tr key={item.id}>
          <td><button type="button" className="text-button" onClick={() => void choose(item.id)}>{item.title}</button><br /><small>{item.funder_name}{item.is_foreign_contribution && ` · ${t("foreign")}`}</small></td>
          <td><span>{t(`statuses.${item.status}`)}</span></td>
          <td>{money(item.sanctioned_paise, item.currency)}</td>
          <td>{money(item.totals.received_paise, item.currency)}</td>
          <td>{money(item.totals.spent_paise, item.currency)}</td>
          <td>{item.totals.next_report_due ? formatShortDate(item.totals.next_report_due) : "—"}</td>
          <td>{item.warnings.length ? <ul className="plain-list">{item.warnings.map((code) => <li key={code}>{t(`warnings.${code}`)}</li>)}</ul> : t("noIssues")}</td>
        </tr>)}</tbody></table></div>
      {!grants.length && <p className="muted">{t("empty")}</p>}
      {canWrite && <form onSubmit={(event) => submit(event, "/grants", (data) => ({
        organization_id: organizationId, title: text(data, "title"), funder_name: text(data, "funder_name"), funder_type: text(data, "funder_type"),
        reference: text(data, "reference"), sanctioned_paise: paise(text(data, "sanctioned")), currency: text(data, "currency") || "INR",
        start_date: text(data, "start_date") || null, end_date: text(data, "end_date") || null, agreement_document_id: text(data, "agreement") || null,
        is_foreign_contribution: data.get("foreign") === "on",
      }))}>
        <h4>{t("newGrant")}</h4>
        <div className="organization-form">
          <label>{t("grantTitle")}<input name="title" required minLength={2} maxLength={200} /></label>
          <label>{t("funder")}<input name="funder_name" required minLength={2} maxLength={200} /></label>
          <label>{t("funderType")}<select name="funder_type">{funderTypes.map((value) => <option key={value} value={value}>{t(`funderTypes.${value}`)}</option>)}</select></label>
          <label>{t("reference")}<input name="reference" maxLength={120} /></label>
          <label>{t("sanctioned")}<input name="sanctioned" type="number" min="0" step="0.01" inputMode="decimal" required /></label>
          <label>{t("currency")}<input name="currency" defaultValue="INR" pattern="[A-Z]{3}" maxLength={3} /></label>
          <label>{t("startDate")}<input name="start_date" type="date" /></label>
          <label>{t("endDate")}<input name="end_date" type="date" /></label>
          <label>{t("agreement")}{documentSelect("agreement")}</label>
          <label><span><input name="foreign" type="checkbox" /> {t("foreignContribution")}</span></label>
        </div>
        <div className="organization-actions"><button className="button primary" disabled={busy}>{t("addGrant")}</button></div>
      </form>}
    </section>}

    {selected && <section aria-labelledby="grant-heading">
      <p><button type="button" className="text-button" onClick={() => { setSelected(null); setMessage(""); }}>{t("back")}</button></p>
      <h3 id="grant-heading">{selected.title}</h3>
      <p>{selected.funder_name} · {t(`funderTypes.${selected.funder_type}`)} · <span>{t(`statuses.${selected.status}`)}</span>
        {selected.start_date && ` · ${formatShortDate(selected.start_date)}`}{selected.end_date && ` – ${formatShortDate(selected.end_date)}`}</p>
      {selected.closing_note && <p className="muted">{selected.closing_note}</p>}
      <div className="report-metrics">
        {([["sanctioned", money(selected.sanctioned_paise, selected.currency)], ["received", money(selected.totals.received_paise, selected.currency)],
          ["spent", money(selected.totals.spent_paise, selected.currency)], ["unspent", money(selected.totals.unspent_paise, selected.currency)],
          ["adminShare", `${Math.round(selected.totals.admin_share * 100)}%`], ["reportsPending", selected.totals.reports_pending]] as Array<[string, string | number]>)
          .map(([key, value]) => <article className="report-metric" key={key}><span>{t(key)}</span><strong>{value}</strong></article>)}
      </div>
      {selected.warnings.length > 0 && <ul className="plain-list" role="list">{selected.warnings.map((code) => <li key={code} className="auth-alert error">{t(`warnings.${code}`)}</li>)}</ul>}
      {canWrite && nextStatus[selected.status] && <div className="organization-actions">
        {nextStatus[selected.status].map((status) => <button key={status} type="button" className={status === "CANCELLED" ? "button secondary" : "button primary"} disabled={busy}
          onClick={() => changeStatus(status)}>{t(`actions.${status}`)}</button>)}
      </div>}

      <h4>{t("budget")}</h4>
      <div className="report-table-scroll"><table className="report-table"><thead><tr><th>{t("head")}</th><th>{t("budgeted")}</th><th>{t("spent")}</th><th>{t("remaining")}</th></tr></thead>
        <tbody>{selected.budget_lines.map((line) => <tr key={line.id}><td>{line.head}{line.is_admin_cost && <><br /><small>{t("adminCost")}</small></>}</td>
          <td>{money(line.budget_paise, selected.currency)}</td><td>{money(line.spent_paise, selected.currency)}</td>
          <td>{money(line.budget_paise - line.spent_paise, selected.currency)}</td></tr>)}</tbody></table></div>
      {!selected.budget_lines.length && <p className="muted">{t("noBudget")}</p>}
      {canWrite && open && <form onSubmit={(event) => submit(event, `/grants/${selected.id}/budget-lines`, (data) => ({
        head: text(data, "head"), budget_paise: paise(text(data, "budget")), is_admin_cost: data.get("admin") === "on" }))}>
        <div className="organization-form">
          <label>{t("head")}<input name="head" required minLength={2} maxLength={120} /></label>
          <label>{t("budgeted")}<input name="budget" type="number" min="0" step="0.01" required /></label>
          <label><span><input name="admin" type="checkbox" /> {t("adminCost")}</span></label>
        </div>
        <div className="organization-actions"><button className="button secondary" disabled={busy}>{t("addLine")}</button></div>
      </form>}

      <h4>{t("tranches")}</h4>
      <div className="report-table-scroll"><table className="report-table"><thead><tr><th>{t("tranche")}</th><th>{t("expected")}</th><th>{t("received")}</th><th>{t("actionsLabel")}</th></tr></thead>
        <tbody>{selected.tranches.map((item) => <tr key={item.id}>
          <td>{item.label}{item.condition && <><br /><small>{item.condition}</small></>}</td>
          <td>{money(item.expected_paise, selected.currency)}{item.expected_on && <><br /><small>{formatShortDate(item.expected_on)}</small></>}</td>
          <td>{item.received_on ? <>{money(item.received_paise, selected.currency)}<br /><small>{formatShortDate(item.received_on)}{item.bank_account_label && ` · ${item.bank_account_label}`}</small></> : "—"}</td>
          <td>{canWrite && open && !item.received_on && <form className="organization-actions" onSubmit={(event) => { event.preventDefault(); const data = new FormData(event.currentTarget);
            void act(`/grants/tranches/${item.id}/receive`, "POST", { received_on: text(data, "received_on"), received_paise: paise(text(data, "amount")), bank_account_id: text(data, "account") || null }); }}>
            <input name="received_on" type="date" required aria-label={t("receivedOn")} />
            <input name="amount" type="number" min="0.01" step="0.01" required aria-label={t("received")} defaultValue={item.expected_paise ? item.expected_paise / 100 : undefined} />
            <select name="account" aria-label={t("bankAccount")}><option value="">{t("noAccount")}</option>{accounts.filter((a) => a.active).map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}</select>
            <button className="button secondary" disabled={busy}>{t("markReceived")}</button></form>}</td>
        </tr>)}</tbody></table></div>
      {canWrite && open && <form onSubmit={(event) => submit(event, `/grants/${selected.id}/tranches`, (data) => ({
        label: text(data, "label"), expected_paise: paise(text(data, "expected")), expected_on: text(data, "expected_on") || null, condition: text(data, "condition") }))}>
        <div className="organization-form">
          <label>{t("tranche")}<input name="label" required minLength={2} maxLength={120} /></label>
          <label>{t("expected")}<input name="expected" type="number" min="0" step="0.01" /></label>
          <label>{t("expectedOn")}<input name="expected_on" type="date" /></label>
          <label>{t("condition")}<input name="condition" maxLength={300} /></label>
        </div>
        <div className="organization-actions"><button className="button secondary" disabled={busy}>{t("addTranche")}</button></div>
      </form>}

      <h4>{t("utilisation")}</h4>
      <div className="report-table-scroll"><table className="report-table"><thead><tr><th>{t("period")}</th><th>{t("head")}</th><th>{t("spent")}</th><th>{t("status")}</th><th>{t("actionsLabel")}</th></tr></thead>
        <tbody>{selected.utilisation.map((item) => <tr key={item.id}>
          <td>{formatShortDate(item.period_start)} – {formatShortDate(item.period_end)}{item.description && <><br /><small>{item.description}</small></>}</td>
          <td>{item.head}</td><td>{money(item.spent_paise, selected.currency)}</td>
          <td><span>{t(`utilisationStatus.${item.status}`)}</span><br /><small>{item.confirmed_by ? t("confirmedBy", { name: item.confirmed_by }) : t("recordedBy", { name: item.entered_by_name })}</small>
            {!item.has_evidence && <><br /><small>{t("noEvidence")}</small></>}</td>
          <td>{canWrite && open && item.status === "DRAFT" && <div className="organization-actions">
            <button type="button" className="text-button" disabled={busy} onClick={() => void act(`/grants/utilisation/${item.id}/confirm`, "POST")}>{t("confirm")}</button>
            <button type="button" className="text-button" disabled={busy} onClick={() => { if (window.confirm(t("deleteDraftConfirm"))) void act(`/grants/utilisation/${item.id}`, "DELETE"); }}>{t("deleteDraft")}</button>
          </div>}</td>
        </tr>)}</tbody></table></div>
      {!selected.utilisation.length && <p className="muted">{t("noUtilisation")}</p>}
      {canWrite && selected.status === "ACTIVE" && selected.budget_lines.length > 0 && <form onSubmit={(event) => submit(event, `/grants/${selected.id}/utilisation`, (data) => ({
        budget_line_id: text(data, "line"), period_start: text(data, "start"), period_end: text(data, "end"), spent_paise: paise(text(data, "spent")),
        description: text(data, "description"), document_id: text(data, "document") || null }))}>
        <div className="organization-form">
          <label>{t("head")}<select name="line" required>{selected.budget_lines.map((line) => <option key={line.id} value={line.id}>{line.head}</option>)}</select></label>
          <label>{t("periodStart")}<input name="start" type="date" required /></label>
          <label>{t("periodEnd")}<input name="end" type="date" required /></label>
          <label>{t("spent")}<input name="spent" type="number" min="0.01" step="0.01" required /></label>
          <label>{t("description")}<input name="description" maxLength={300} /></label>
          <label>{t("evidence")}{documentSelect("document")}</label>
        </div>
        <p className="muted">{t("utilisationHelp")}</p>
        <div className="organization-actions"><button className="button secondary" disabled={busy}>{t("recordSpend")}</button></div>
      </form>}

      <h4>{t("reports")}</h4>
      <div className="report-table-scroll"><table className="report-table"><thead><tr><th>{t("report")}</th><th>{t("due")}</th><th>{t("status")}</th><th>{t("actionsLabel")}</th></tr></thead>
        <tbody>{selected.reports.map((item) => <tr key={item.id}>
          <td>{item.title}<br /><small>{t(`reportKinds.${item.kind}`)}</small></td><td>{formatShortDate(item.due_on)}</td>
          <td><span>{t(`reportStatus.${item.status}`)}</span>{item.submitted_on && <><br /><small>{formatShortDate(item.submitted_on)}</small></>}</td>
          <td>{canWrite && item.status === "PENDING" && <form className="organization-actions" onSubmit={(event) => { event.preventDefault(); const data = new FormData(event.currentTarget);
            void act(`/grants/reports/${item.id}/submit`, "POST", { submitted_on: text(data, "submitted_on"), document_id: text(data, "document") }); }}>
            <input name="submitted_on" type="date" required aria-label={t("submittedOn")} />
            {documentSelect("document", true, t("submittedCopy"))}
            <button className="button secondary" disabled={busy}>{t("markSubmitted")}</button></form>}</td>
        </tr>)}</tbody></table></div>
      {!selected.reports.length && <p className="muted">{t("noReports")}</p>}
      {canWrite && open && <form onSubmit={(event) => submit(event, `/grants/${selected.id}/reports`, (data) => ({
        kind: text(data, "kind"), title: text(data, "title"), due_on: text(data, "due_on") }))}>
        <div className="organization-form">
          <label>{t("reportKind")}<select name="kind">{reportKinds.map((value) => <option key={value} value={value}>{t(`reportKinds.${value}`)}</option>)}</select></label>
          <label>{t("report")}<input name="title" required minLength={2} maxLength={200} /></label>
          <label>{t("due")}<input name="due_on" type="date" required /></label>
        </div>
        <p className="muted">{t("reportHelp")}</p>
        <div className="organization-actions"><button className="button secondary" disabled={busy}>{t("scheduleReport")}</button></div>
      </form>}
    </section>}
  </div>;
}
