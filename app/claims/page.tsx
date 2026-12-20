"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

type Role = "employee" | "manager" | "validator" | "senior";
type Status = "submitted" | "manager_approved" | "validated" | "disbursed" | "rejected";
type HistoryItem = { status: Status; actor: string; at: string; comment: string };
type Claim = {
  id: string; employeeName: string; employeeId: string; email: string; plan: "Basic" | "Platinum";
  type: "Mobile" | "Broadband"; period: string; amount: number; status: Status; submittedAt: string;
  fileName: string; fileType: string; fileSize: number; file: Blob; history: HistoryItem[];
};

const DB_NAME = "adlc-claims-demo";
const STORE = "claims";
const MAX_FILE_SIZE = 2 * 1024 * 1024;
const ALLOWED_EXTENSIONS = new Set(["pdf", "gif", "tiff", "png", "jpg", "jpeg"]);
const CURRENT_MONTH = (() => { const date = new Date(); return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`; })();
const ROLE_LABEL: Record<Role, string> = {
  employee: "Employee", manager: "Reporting Manager", validator: "Department Validation", senior: "Senior Approval",
};
const STATUS_LABEL: Record<Status, string> = {
  submitted: "Submitted · Manager review", manager_approved: "Manager Approved · Department validation",
  validated: "Validated · Senior approval", disbursed: "Final Approved / Dispersed", rejected: "Rejected",
};

function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "id" });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("Could not open local claims storage."));
  });
}

async function readClaims(): Promise<Claim[]> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, "readonly");
    const request = tx.objectStore(STORE).getAll();
    request.onsuccess = () => resolve((request.result as Claim[]).sort((a, b) => b.submittedAt.localeCompare(a.submittedAt)));
    request.onerror = () => reject(request.error ?? new Error("Could not load claims."));
    tx.oncomplete = () => db.close();
    tx.onerror = () => db.close();
  });
}

async function writeClaim(claim: Claim): Promise<void> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).put(claim);
    tx.oncomplete = () => { db.close(); resolve(); };
    tx.onerror = () => { db.close(); reject(tx.error ?? new Error("Could not save claim.")); };
    tx.onabort = () => { db.close(); reject(tx.error ?? new Error("Claim save was cancelled.")); };
  });
}

function actorFor(role: Role): string {
  return ({ employee: "employee.demo", manager: "manager.demo", validator: "validator.demo", senior: "senior.demo" })[role];
}

export default function ClaimsPortal() {
  const [role, setRole] = useState<Role>("employee");
  const [claims, setClaims] = useState<Claim[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [employeeName, setEmployeeName] = useState("Alex Morgan");
  const [employeeId, setEmployeeId] = useState("EMP-1001");
  const [email, setEmail] = useState("alex.morgan@example.test");
  const [plan, setPlan] = useState<"Basic" | "Platinum">("Basic");
  const [claimType, setClaimType] = useState<"Mobile" | "Broadband">("Mobile");
  const [period, setPeriod] = useState(CURRENT_MONTH);
  const [amount, setAmount] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [rejectionReasons, setRejectionReasons] = useState<Record<string, string>>({});

  useEffect(() => {
    readClaims().then(setClaims).catch(e => setError(e instanceof Error ? e.message : "Could not load local claims."))
      .finally(() => setLoading(false));
  }, []);

  const queue = useMemo(() => {
    if (role === "employee") return claims.filter(c => c.employeeId === employeeId.trim());
    const status: Record<Exclude<Role, "employee">, Status> = { manager: "submitted", validator: "manager_approved", senior: "validated" };
    return claims.filter(c => c.status === status[role]);
  }, [claims, role, employeeId]);
  const approved = claims.filter(c => c.status === "disbursed" && (role !== "employee" || c.employeeId === employeeId.trim()));
  const monthlyTotal = claims.filter(c => c.employeeId === employeeId.trim() && c.period === period && c.status !== "rejected")
    .reduce((total, claim) => total + claim.amount, 0);

  async function submitClaim(event: FormEvent) {
    event.preventDefault(); setError(""); setMessage("");
    const cleanId = employeeId.trim();
    const value = Number(amount);
    if (!employeeName.trim() || !cleanId || !email.trim()) return setError("Enter your name, employee ID, and email.");
    if (!email.includes("@")) return setError("Enter a valid employee email address.");
    if (plan !== "Basic" && plan !== "Platinum") return setError("Only Basic and Platinum plans are eligible.");
    if (!Number.isFinite(value) || value <= 0) return setError("Enter a claim amount greater than ₹0.");
    if (monthlyTotal + value > 1500) return setError(`Monthly reimbursement limit is ₹1,500. You have ₹${Math.max(0, 1500 - monthlyTotal)} remaining for ${period}.`);
    if (!file) return setError("Attach a bill or receipt before submitting.");
    const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
    if (!ALLOWED_EXTENSIONS.has(extension)) return setError("Use a PDF, GIF, TIFF, PNG, JPG, or JPEG receipt.");
    if (file.size === 0) return setError("The selected receipt file is empty.");
    if (file.size > MAX_FILE_SIZE) return setError("Receipt must be 2 MB or smaller.");
    setBusy(true);
    try {
      const now = new Date().toISOString();
      const claim: Claim = {
        id: `CLM-${new Date().getFullYear()}-${crypto.randomUUID().slice(0, 8).toUpperCase()}`,
        employeeName: employeeName.trim(), employeeId: cleanId, email: email.trim(), plan, type: claimType,
        period, amount: value, status: "submitted", submittedAt: now, fileName: file.name,
        fileType: file.type || extension, fileSize: file.size, file,
        history: [{ status: "submitted", actor: actorFor("employee"), at: now, comment: "Claim submitted. Manager notification recorded in the demo inbox." }],
      };
      await writeClaim(claim);
      setClaims(previous => [claim, ...previous]); setAmount(""); setFile(null);
      const input = document.getElementById("receipt") as HTMLInputElement | null; if (input) input.value = "";
      setMessage(`${claim.id} submitted and routed to the Reporting Manager.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save the claim on this device."); }
    finally { setBusy(false); }
  }

  async function decide(claim: Claim, approve: boolean) {
    setError(""); setMessage("");
    const reason = (rejectionReasons[claim.id] ?? "").trim();
    if (!approve && !reason) return setError("A rejection reason is required.");
    setBusy(true);
    const next: Status = approve ? (role === "manager" ? "manager_approved" : role === "validator" ? "validated" : "disbursed") : "rejected";
    const updated: Claim = { ...claim, status: next, history: [...claim.history, {
      status: next, actor: actorFor(role), at: new Date().toISOString(),
      comment: approve ? (next === "disbursed" ? "Final approval and payout confirmation recorded in the demo inbox." : "Approved and routed to the next review stage.") : reason,
    }] };
    try {
      await writeClaim(updated);
      setClaims(previous => previous.map(item => item.id === claim.id ? updated : item));
      setRejectionReasons(previous => ({ ...previous, [claim.id]: "" }));
      setMessage(approve ? `${claim.id} ${next === "disbursed" ? "approved and marked dispersed" : "approved and routed forward"}.` : `${claim.id} rejected; reason recorded for the employee.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save this decision."); }
    finally { setBusy(false); }
  }

  function downloadReceipt(claim: Claim) {
    const url = URL.createObjectURL(claim.file);
    const link = document.createElement("a"); link.href = url; link.download = claim.fileName;
    document.body.appendChild(link); link.click(); link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <main className="claims-shell">
    <header className="claims-header"><a href="/" className="claims-brand"><span>CP</span><b>Claims Portal</b></a><div className="claims-role"><label htmlFor="role">Demo role</label><select id="role" value={role} onChange={e => { setRole(e.target.value as Role); setError(""); setMessage(""); }}>
      {(Object.keys(ROLE_LABEL) as Role[]).map(key => <option key={key} value={key}>{ROLE_LABEL[key]}</option>)}
    </select></div></header>
    <section className="claims-hero"><div><p className="claims-kicker">MOBILE & BROADBAND REIMBURSEMENT</p><h1>Claims, made<br/><em>clear.</em></h1><p>Submit a claim, follow each review, and see approved reimbursements in one place.</p></div><div className="claims-summary"><span>MONTHLY LIMIT</span><b>₹1,500</b><small>Basic and Platinum plans</small></div></section>
    <div className="claims-demo-notice"><b>Local demo</b><span>Roles are simulated on this device. Claims and receipts are stored in this browser only. This is not authenticated, encrypted, email-enabled, or suitable for real employee data.</span></div>
    <div className="claims-workspace">
      {role === "employee" && <section className="claims-card"><div className="claims-section-head"><div><p className="claims-kicker">NEW REQUEST</p><h2>Submit a claim</h2></div><span className="claims-count">₹{Math.max(0, 1500 - monthlyTotal)} LEFT THIS MONTH</span></div>
        <form className="claim-form" onSubmit={submitClaim}>
          <div className="claims-form-grid"><label>Employee name<input value={employeeName} onChange={e => setEmployeeName(e.target.value)} required maxLength={100}/></label><label>Employee ID<input value={employeeId} onChange={e => setEmployeeId(e.target.value)} required maxLength={40}/></label>
            <label>Work email<input type="email" value={email} onChange={e => setEmail(e.target.value)} required maxLength={200}/></label><label>Plan type<select value={plan} onChange={e => setPlan(e.target.value as "Basic" | "Platinum")}><option>Basic</option><option>Platinum</option></select></label>
            <label>Claim type<select value={claimType} onChange={e => setClaimType(e.target.value as "Mobile" | "Broadband")}><option>Mobile</option><option>Broadband</option></select></label><label>Billing period<input type="month" value={period} onChange={e => setPeriod(e.target.value)} required/></label>
            <label>Amount (₹)<input type="number" min="1" max="1500" step="0.01" value={amount} onChange={e => setAmount(e.target.value)} placeholder="e.g. 899" required/></label>
            <label className="receipt-field">Bill or receipt <small>PDF, GIF, TIFF, PNG, JPG, JPEG · max 2 MB</small><input id="receipt" type="file" accept=".pdf,.gif,.tiff,.png,.jpg,.jpeg,application/pdf,image/gif,image/tiff,image/png,image/jpeg" onChange={e => setFile(e.target.files?.[0] ?? null)} required/></label>
          </div>
          <button className="claims-primary" disabled={busy}>{busy ? "Submitting…" : "Submit claim →"}</button>
        </form>
      </section>}
      <section className="claims-card"><div className="claims-section-head"><div><p className="claims-kicker">{role === "employee" ? "YOUR REQUESTS" : "REVIEW QUEUE"}</p><h2>{role === "employee" ? "My claims" : `${ROLE_LABEL[role]} queue`}</h2></div><span className="claims-count">{queue.length} {queue.length === 1 ? "CLAIM" : "CLAIMS"}</span></div>
        {loading ? <p className="claims-empty">Loading local claims…</p> : queue.length === 0 ? <p className="claims-empty">{role === "employee" ? "No claims yet. Submit your first request above." : "No claims are waiting at this stage."}</p> : <div className="claim-list">{queue.map(claim => <article className="claim-item" key={claim.id}>
          <div className="claim-main"><div><span className={`claim-status ${claim.status}`}>{STATUS_LABEL[claim.status]}</span><h3>{claim.type} reimbursement · ₹{claim.amount.toFixed(2)}</h3><p>{claim.employeeName} · {claim.employeeId} · {claim.period} · {claim.plan} plan</p><small>{claim.id} · Submitted {new Date(claim.submittedAt).toLocaleString()}</small></div><button type="button" className="receipt-button" onClick={() => downloadReceipt(claim)}>Download receipt · {claim.fileName}</button></div>
          {role !== "employee" && <div className="claim-decision"><label>{role === "senior" ? "Decision comment" : "Review comment"}<textarea value={rejectionReasons[claim.id] ?? ""} onChange={e => setRejectionReasons(previous => ({ ...previous, [claim.id]: e.target.value }))} rows={2} placeholder="Required if rejecting; optional if approving"/></label><div><button type="button" className="claims-primary" disabled={busy} onClick={() => decide(claim, true)}>{role === "senior" ? "Approve & mark paid" : "Approve & route forward"}</button><button type="button" className="claims-reject" disabled={busy || !(rejectionReasons[claim.id] ?? "").trim()} onClick={() => decide(claim, false)}>Reject with reason</button></div></div>}
          <details className="claim-history"><summary>Audit trail & notifications ({claim.history.length})</summary><ol>{claim.history.map((item, index) => <li key={`${claim.id}-${index}`}><b>{STATUS_LABEL[item.status]}</b><span>{item.actor} · {new Date(item.at).toLocaleString()}</span><p>{item.comment}</p></li>)}</ol><small>Notifications are recorded here for this demo; no email is sent.</small></details>
        </article>)}</div>}
      </section>
      <section className="claims-card approved-card"><div className="claims-section-head"><div><p className="claims-kicker">COMPLETED REIMBURSEMENTS</p><h2>{role === "employee" ? "My approved claims" : "Approved & dispersed"}</h2></div><span className="claims-count">{approved.length} PAID</span></div>
        {approved.length === 0 ? <p className="claims-empty">Approved claims will appear here after senior approval.</p> : <div className="approved-list">{approved.map(claim => <div key={claim.id}><b>{claim.employeeName} · {claim.type}</b><span>₹{claim.amount.toFixed(2)} · {claim.period} · {claim.id}</span></div>)}</div>}
      </section>
    </div>
    {error && <p className="claims-alert" role="alert">{error}</p>}{message && <p className="claims-success" role="status">{message}</p>}
    <footer className="claims-footer"><a href="/">ADLC ACCELERATOR</a><span>CLAIMS PORTAL · LOCAL DEMO</span></footer>
  </main>;
}
