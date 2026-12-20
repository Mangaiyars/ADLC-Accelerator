"use client";

import { ChangeEvent, FormEvent, useEffect, useMemo, useState } from "react";

type Event = { type: string; stage?: string; output?: any; summary?: string; attempt?: number; tests_passed?: boolean; test_output?: string; coverage?: any[]; refs?: Record<string,string>; error?: string; failing?: string[]; passed?: boolean; story?: string; project?: string; process?: string; url?: string };
type Activity = { stage: string; role: string; story?: string; number?: number; total?: number };
type Snapshot = { id: string; status: string; activity?: Activity | null; events: Event[]; pending?: Event; result?: Event; error?: string; outDir?: string; config?: { tracker: string; live: boolean } };
type Artifact = { path: string; content: string };
const phases = ["inception", "construction", "verification"];
const stageName: Record<string,string> = { requirements: "Requirements", stories: "User stories", design: "Design", "work-items": "Work items", construction: "Construction", verification: "Verification" };
const stageAgent: Record<string,string> = { requirements: "Business Analyst agent", stories: "Product Manager agent", design: "Solution Architect agent", "work-items": "Scrum Master agent", construction: "Developer + QA Engineer agents", verification: "Test runner + Fixer agent" };
const roleActivity: Record<string,string> = { analyst: "Business Analyst agent is writing requirements", pm: "Product Manager agent is writing stories", architect: "Solution Architect agent is writing the design", scrum_master: "Scrum Master agent is planning work items", tracker: "Saving work items to the tracker", developer: "Developer agent is writing code", qa: "QA Engineer agent is writing tests", test_runner: "Running the generated tests", fixer: "Fixer agent is repairing" };
function activityText(a: Activity) { return `${roleActivity[a.role] ?? "Working"}${a.story ? ` · ${a.story}` : ""}${a.total ? ` (${a.number} of ${a.total})` : ""}…`; }

async function api(path: string, init?: RequestInit) {
  const res = await fetch(`/api/${path}`, { ...init, headers: { "content-type": "application/json", ...init?.headers } });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error ?? `Request failed (${res.status})`);
  return data;
}

export default function Home() {
  const [name, setName] = useState("");
  const [intent, setIntent] = useState("");
  const [llm, setLlm] = useState("mock");
  const [tracker, setTracker] = useState("local");
  const [live, setLive] = useState(false);
  const [confirmLive, setConfirmLive] = useState(false);
  const [run, setRun] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [artifactNames, setArtifactNames] = useState<string[]>([]);
  const [artifact, setArtifact] = useState<Artifact | null>(null);
  const [trace, setTrace] = useState<any>(null);
  const [nodeId, setNodeId] = useState("");
  const [repairNote, setRepairNote] = useState("");
  const [codeOpen, setCodeOpen] = useState(true);
  const [artifactsOpen, setArtifactsOpen] = useState(true);

  useEffect(() => {
    const id = window.localStorage.getItem("adlc-last-run");
    if (!id) return;
    api(`runs/${id}`).then((saved: Snapshot) => {
      // A failed or stopped run cannot resume, so do not bring its error back after a refresh.
      if (["failed", "stopped"].includes(saved.status)) window.localStorage.removeItem("adlc-last-run");
      else setRun(saved);
    }).catch(e => setError((e as Error).message));
  }, []);
  useEffect(() => {
    if (!run || ["completed", "failed", "stopped"].includes(run.status)) return;
    const timer = window.setInterval(async () => {
      try { setRun(await api(`runs/${run.id}`)); } catch (e) { setError((e as Error).message); }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [run?.id, run?.status]);
  useEffect(() => {
    if (!run?.id || !run.outDir) return;
    api(`runs/${run.id}/artifacts`).then(d => setArtifactNames(d.artifacts)).catch(e => setError(e.message));
  }, [run?.id, run?.outDir, run?.events.length]);

  const stages = useMemo(() => Object.fromEntries(["requirements", "stories", "design", "work-items", "construction", "verification"].map(stage => [stage, run?.events.filter(e => e.stage === stage && e.type === "stage_result").at(-1)])), [run?.events]);
  const sourceFiles = useMemo(() => artifactNames.filter(path => path.startsWith("project/src/") || path.startsWith("project/tests/")), [artifactNames]);
  const phaseIndex = run?.events.some(e => e.type === "stage_started" && e.stage === "verification") ? 2 : run?.events.some(e => (e.stage === "construction")) ? 1 : run ? 0 : -1;

  const working = !!run && ["queued", "running"].includes(run.status);
  const activeStage = working ? run?.activity?.stage ?? (run?.status === "queued" ? "requirements" : undefined) : undefined;
  const testsFailed = run?.status === "completed" && run.result?.tests_passed === false;
  const testLog = run?.events.filter(e => e.type === "verification_attempt" || e.type === "repair_attempt") ?? [];
  const failing = testLog.filter(e => e.type === "verification_attempt").at(-1)?.failing ?? [];

  async function chooseFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]; if (!file) return;
    if (file.size > 30000) { setError("Intent files must be 30 KB or smaller."); return; }
    setIntent(await file.text()); setError("");
  }
  async function start(e: FormEvent) {
    e.preventDefault(); setError(""); setBusy(true); setRun(null); setArtifact(null); setTrace(null);
    try { const created = await api("runs", { method: "POST", body: JSON.stringify({ name, intent, llm, tracker, live, confirmLive }) }); window.localStorage.setItem("adlc-last-run", created.id); setRun(created); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  function clearRun() {
    window.localStorage.removeItem("adlc-last-run");
    setRun(null); setArtifact(null); setArtifactNames([]); setTrace(null); setNodeId(""); setFeedback(""); setError("");
  }
  async function decide(decision: string) {
    if (!run) return;
    setBusy(true); setError("");
    try { await api(`runs/${run.id}/action`, { method: "POST", body: JSON.stringify({ decision, feedback }) }); setFeedback(""); setRun(await api(`runs/${run.id}`)); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function repair() {
    if (!run) return;
    setBusy(true); setError("");
    try { setRun(await api(`runs/${run.id}/repair`, { method: "POST", body: JSON.stringify({ feedback: repairNote }) })); setRepairNote(""); setArtifact(null); setTrace(null); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function openArtifact(path: string) {
    if (!run) return;
    try { setArtifact(await api(`runs/${run.id}/artifacts/${path.split("/").map(encodeURIComponent).join("/")}`)); }
    catch (e) { setError((e as Error).message); }
  }
  async function loadTrace(node?: string) {
    if (!run) return;
    try { setTrace(await api(`runs/${run.id}/trace${node ? `?node=${encodeURIComponent(node)}` : ""}`)); }
    catch (e) { setError((e as Error).message); }
  }

  return <main className="shell">
    <header className="topbar"><a className="brand" href="#home"><span className="brand-mark">A</span><span>ADLC <b>ACCELERATOR</b></span></a><div className="top-actions"><a className="claims-link" href="/claims">Open Claims Portal ↗</a><span className="top-tag"><i /> HUMAN APPROVALS ENABLED</span></div></header>
    <section className="hero" id="home"><div><p className="eyebrow">INTENT → VERIFIED PROJECT</p><h1>From idea to<br/><em>implementation.</em></h1><p className="lede">Turn a plain-language intent into requirements, a grounded design, work items, and tested code. Review every stage before it proceeds.</p></div><div className="hero-art" aria-hidden="true"><div className="orbit o1"/><div className="orbit o2"/><div className="orbit o3"/><div className="core">ADLC<span>FLOW</span></div><b className="orbit-label l1">INCEPTION</b><b className="orbit-label l2">CONSTRUCTION</b><b className="orbit-label l3">VERIFY</b></div></section>
    <section className="workspace">
      <aside className="setup card"><div className="section-head"><div><p className="eyebrow">01 / CONFIGURE</p><h2>Start a project</h2></div><span className="step-count">NEW RUN</span></div>
        <form onSubmit={start}>
          <label>Project name<input required maxLength={100} value={name} onChange={e=>setName(e.target.value)} placeholder="e.g. Claims Portal"/></label>
          <label>Statement of intent<textarea required maxLength={30000} rows={5} value={intent} onChange={e=>setIntent(e.target.value)} placeholder="Describe what you want to build, who it serves, and what it should do…"/></label>
          <label className="file-pick"><span>↥</span> Load intent from a text file<input type="file" accept=".txt,.md,text/plain,text/markdown" onChange={chooseFile}/></label>
          <div className="select-row"><label>LLM provider<select value={llm} onChange={e=>setLlm(e.target.value)}><option value="mock">Mock · offline</option><option value="openai">OpenAI</option><option value="anthropic">Anthropic</option></select></label><label>Work-item tracker<select value={tracker} onChange={e=>setTracker(e.target.value)}><option value="local">Local</option><option value="ado">Azure DevOps</option><option value="jira">Jira</option><option value="asana">Asana</option><option value="github">GitHub Issues</option></select></label></div>
          {tracker !== "local" && <div className="tracker-mode"><label className="check-line"><input type="checkbox" checked={live} onChange={e=>{setLive(e.target.checked);setConfirmLive(false)}}/> Create items in the live tracker</label>{live && <label className="check-line confirm"><input type="checkbox" checked={confirmLive} onChange={e=>setConfirmLive(e.target.checked)}/> I understand this will create items in {tracker === "ado" ? "Azure DevOps, and the project if it does not exist" : tracker === "github" ? "GitHub Issues" : tracker}</label>}{!live && <p>Dry-run is on. Planned work items are saved to run artifacts.</p>}</div>}
          <button className="primary" disabled={busy || (live && !confirmLive)}>{busy ? <><span className="spinner"/> Starting…</> : <>Start Inception <span>↗</span></>}</button>
        </form>
      </aside>
      <div className="progress-column"><section className="card progress-card"><div className="section-head"><div><p className="eyebrow">02 / FOLLOW</p><h2>Workflow progress</h2></div><div className="run-status">{run && ["completed","failed","stopped"].includes(run.status) && <button type="button" className="secondary" onClick={clearRun}>Clear</button>}<span className={`status ${run?.status ?? "idle"}`}>{run?.status?.replace("_"," ") ?? "READY"}</span></div></div>
        <div className="phase-track">{phases.map((phase,i)=><div key={phase} className={`phase ${phaseIndex===i?"active":""} ${phaseIndex>i?"done":""}`}><span className="phase-dot">{phaseIndex>i?"✓":`0${i+1}`}</span><span>{phase}</span></div>)}</div>
        <div className="stage-list">{["requirements","stories","design","work-items","construction","verification"].map(stage=>{const result:any=stages[stage]; const pending=run?.pending?.stage===stage; const active=activeStage===stage; const failed=stage==="verification"&&testsFailed; return <div key={stage} aria-current={active||pending?"step":undefined} className={`stage-row ${pending?"waiting":""} ${active?"active":""} ${failed?"failed":""} ${result&&!active?"has-result":""}`}><span className="stage-icon">{active?<span className="stage-spinner"/>:failed?"!":result?"✓":pending?"!":"○"}</span><div><b>{stageName[stage]} <span className="agent-chip">{stageAgent[stage]}</span></b><small>{active?(run?.activity?activityText(run.activity):"Starting…"):failed?`Tests failed${failing.length?`: ${failing.join(", ")}`:""} · repair available below`:result?(stage==="construction"?`${result.output?.modules} modules + tests`:stage==="verification"?(run?.result?.tests_passed?"Tests passed":"Verification results ready"):result.summary?.split("\n")[0]):pending?"Review needed to continue":"Waiting"}</small></div>{active&&<span className="review-chip">IN PROGRESS</span>}{pending&&<span className="review-chip">REVIEW</span>}</div>})}</div>
        {run?.pending && <div className="approval"><div className="approval-title"><span>✳</span><div><b>Approval required · {stageName[run.pending.stage ?? ""]}</b><small>{run.pending.summary ?? "Choose how the workflow should proceed."}</small></div></div>
          {run.pending.output && <Draft stage={run.pending.stage ?? ""} output={run.pending.output}/>}
          <label className="feedback-label">Revision feedback<textarea value={feedback} onChange={e=>setFeedback(e.target.value)} rows={2} placeholder="Required when requesting a revision"/></label>
          <div className="button-row"><button className="approve" disabled={busy} onClick={()=>decide("approve")}>{run.pending.stage === "construction" ? "Run verification" : "Approve stage"} <span>→</span></button>{(run.pending.attempt ?? 1)<=2&&<button className="secondary" disabled={busy||!feedback.trim()} onClick={()=>decide("revise")}>Request revision</button>}<button className="quiet" disabled={busy} onClick={()=>decide("quit")}>Quit</button></div>
        </div>}
        {run?.events.filter(e=>e.type==="tracker_project_created").map(e=><div className="notice created" key={e.url}>Created Azure DevOps project <a href={e.url} target="_blank" rel="noreferrer">{e.project}</a> ({e.process} process)</div>)}
        {run?.error && <div className={`notice ${run.status}`}>{run.error}</div>}
        {run?.status === "completed" && <div className="try-link"><div><b>Try the generated code</b><a href={`/try/${run.id}`} target="_blank" rel="noreferrer">{`${window.location.origin}/try/${run.id}`}</a><small>Run each user story with your own input and check it against the acceptance criteria. Works on this computer while both servers are running.</small></div><a className="try-open" href={`/try/${run.id}`} target="_blank" rel="noreferrer">Open ↗</a></div>}
        {run?.status === "completed" && typeof run.result?.tests_passed === "boolean" && <div className={`verify-result ${run.result.tests_passed?"passed":"failed"}`}><b>{run.result.tests_passed?"Verification passed":"Verification needs attention"}</b><p>{run.result.test_output}</p>{testsFailed&&<div className="repair-panel"><label className="feedback-label">Guidance for the Fixer agent (optional)<textarea value={repairNote} onChange={e=>setRepairNote(e.target.value)} rows={2} maxLength={4000} placeholder="e.g. Check the file type from its first bytes instead of using an image library"/></label><div className="button-row"><button className="approve" disabled={busy} onClick={repair}>Repair & retest <span>→</span></button></div><small>Reruns the tests, then makes up to 2 more repair attempts. Work items are not changed.</small></div>}</div>}
        {testLog.length>0&&<details className="verify-log"><summary>Test runs & repair attempts <span>{testLog.filter(e=>e.type==="repair_attempt").length} repairs</span></summary>{testLog.map((e,i)=>e.type==="repair_attempt"?<div className="verify-attempt repair" key={i}><b>Fixer agent repaired {e.story}</b></div>:<div className="verify-attempt" key={i}><b>Test run {testLog.slice(0,i+1).filter(x=>x.type==="verification_attempt").length} · {e.passed?"passed":"failed"}</b>{(e.failing?.length ?? 0)>0&&<small>Needs repair: {(e.failing ?? []).join(", ")}</small>}</div>)}</details>}
      </section>
      {run?.outDir && sourceFiles.length > 0 && <section className="card code-card"><div className="section-head"><div><p className="eyebrow">CONSTRUCTION OUTPUT</p><h2>Generated code & tests</h2></div><div className="run-status"><span className="step-count">{sourceFiles.length} FILES</span><button type="button" className="secondary" aria-expanded={codeOpen} onClick={()=>setCodeOpen(!codeOpen)}>{codeOpen?"Collapse":"Expand"}</button></div></div>
        {codeOpen&&<><div className="run-instructions"><div><b>Project folder</b><code>{`${run.outDir}\\project`}</code></div><div><b>Run verification</b><code>{`cd "${run.outDir}\\project"; python -m pytest -q`}</code></div><p>This workflow generates a Python package and tests. When the run completes, a link to try the code in your browser appears above.</p></div>
        <div className="code-browser"><nav className="artifact-tree" aria-label="Generated source and tests">{sourceFiles.map(path=><button key={path} className={artifact?.path===path?"selected":""} onClick={()=>openArtifact(path)}><span>{path.includes("/tests/")?"T":"{}"}</span>{path}</button>)}</nav><div className="artifact-view">{artifact && sourceFiles.includes(artifact.path)?<><div className="artifact-title">{artifact.path}<button type="button" onClick={()=>setArtifact(null)}>Close file ×</button></div><pre>{artifact.content}</pre></>:<p className="empty">Select a source or test file to view its contents.</p>}</div></div></>}
      </section>}
      <section className="card artifacts-card"><div className="section-head"><div><p className="eyebrow">03 / INSPECT</p><h2>Run artifacts</h2></div>{run?.outDir&&<div className="run-status"><span className="step-count">{artifactNames.length} FILES</span><button type="button" className="secondary" aria-expanded={artifactsOpen} onClick={()=>setArtifactsOpen(!artifactsOpen)}>{artifactsOpen?"Collapse":"Expand"}</button></div>}</div>
        {!run && <p className="empty">Generated specifications, source, graph, traceability, audit log, and work-item output will appear here.</p>}
        {run && artifactsOpen && <div className="artifact-layout"><nav className="artifact-tree" aria-label="Run artifacts">{artifactNames.length?artifactNames.map(path=><button key={path} className={artifact?.path===path?"selected":""} onClick={()=>openArtifact(path)}><span>{path.includes("/")?"↳":"▧"}</span>{path}</button>):<p className="empty">Artifacts will appear as the run progresses.</p>}</nav><div className="artifact-view">{artifact?<><div className="artifact-title">{artifact.path}<button type="button" onClick={()=>setArtifact(null)}>Close file ×</button></div><pre>{artifact.content}</pre></>:<p className="empty">Select an artifact to preview it.</p>}</div></div>}
      </section>
      {run?.status === "completed" && <section className="card trace-card"><div className="section-head"><div><p className="eyebrow">04 / TRACE</p><h2>Traceability & impact</h2></div></div><div className="trace-actions"><button className="secondary" onClick={()=>loadTrace()}>Run coverage</button><label>Analyze node impact<input value={nodeId} onChange={e=>setNodeId(e.target.value)} placeholder="e.g. REQ-1"/></label><button className="secondary" onClick={()=>loadTrace(nodeId)}>Analyze impact →</button></div>{trace?.coverage&&<div className="coverage-grid">{trace.coverage.map((r:any)=><div className="coverage" key={r.requirement}><b>{r.requirement}</b><span>{r.title}</span><small>Story {r.story?"✓":"—"} · Task {r.task?"✓":"—"} · Code {r.code?"✓":"—"} · Test {r.test?"✓":"—"} · Verified {r.verified?"✓":"—"}</small></div>)}</div>}{trace?.impact&&<div className="impact-grid"><div><b>Affects</b>{trace.impact.affects.map((n:any)=><span key={n.id}>{n.id} · {n.title??n.type}</span>)}</div><div><b>Because of</b>{trace.impact.because_of.map((n:any)=><span key={n.id}>{n.id} · {n.title??n.type}</span>)}</div></div>}</section>}
      {run?.events.some(e=>e.type==="run_completed")&&<section className="card results-card"><div className="section-head"><div><p className="eyebrow">STAGE RESULTS</p><h2>Generated work</h2></div></div>{run.events.filter(e=>e.type==="stage_result"&&e.stage!=="construction"&&stages[e.stage??""]===e).map((e,i)=><details key={`${e.stage}-${i}`}><summary>{stageName[e.stage??""]}<span>{e.stage==="work-items"?((run.config?.tracker??"local")==="local"?"LOCAL OUTPUT":run.config?.live?"LIVE TRACKER":"DRY-RUN · PLANNED"):"VIEW DRAFT"}</span></summary><Draft stage={e.stage??""} output={e.output}/></details>)}{run.result?.coverage&&<p className="micro">Traceability covers {run.result.coverage.filter((c:any)=>c.complete).length}/{run.result.coverage.length} complete requirements. Repair attempts are recorded in audit.jsonl.</p>}</section>}
      {error&&<div className="toast" role="alert">{error}<button onClick={()=>setError("")} aria-label="Dismiss error">×</button></div>}
    </div></section>
    <footer><span>ADLC ACCELERATOR</span><span>INCEPTION · CONSTRUCTION · VERIFICATION</span><span>LOCAL FIRST · HUMAN REVIEW</span></footer>
  </main>;
}

function Draft({stage,output}:{stage:string;output:any}) {
  if (!output) return null;
  if (stage==="requirements") return <div className="draft-list">{output.requirements?.map((r:any)=><div key={r.id}><b>{r.id}</b><span>{r.text}</span><small>{r.priority}</small></div>)}</div>;
  if (stage==="stories") return <div className="draft-list">{output.stories?.map((s:any)=><details key={s.id}><summary><b>{s.id} · {s.title}</b><small>{s.req}</small></summary><p>As a {s.as_a}, I want {s.i_want} so that {s.so_that}.</p><b>Acceptance criteria</b><ul>{s.acceptance?.map((x:string,i:number)=><li key={i}>{x}</li>)}</ul></details>)}</div>;
  if (stage==="design") return <pre className="draft-code">{output.design_md}</pre>;
  if (stage==="work-items") return <div className="draft-list"><div><b>Epic</b><span>{output.epic?.title}</span></div>{output.tasks?.map((t:any)=><div key={t.id}><b>{t.id}</b><span>{t.title} · {t.story}</span></div>)}</div>;
  if (stage==="construction") return <p className="micro">Generated {output.modules} project modules with tests.</p>;
  return <pre className="draft-code">{JSON.stringify(output,null,2)}</pre>;
}
