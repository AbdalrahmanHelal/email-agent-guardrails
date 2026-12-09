"""Run twelve emails through the pipeline with fake models and show where each one ended.

    python demo/run_demo.py               # console
    python demo/run_demo.py --html out.html
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from demo import world  # noqa: E402

LABEL = {
    "answered": "answered", "draft": "draft", "silent": "no reply (outsider)", "refused": "refused + approvers",
    "set_aside": "set aside", "blocked": "BLOCKED", "held_for_review": "held for a person", "handoff": "handed off",
    "ignored": "ignored", "capabilities": "fixed reply",
}


def run() -> tuple[list[dict], object]:
    with tempfile.TemporaryDirectory() as tmp:
        svc = world.service(Path(tmp))
        seen: dict[str, list] = {}
        t = 300
        for _ in range(12):
            outs = svc.poll(t)
            if not outs:
                break
            for o in outs:
                seen.setdefault(o.email, []).append(o)
            t += 60
    rows = []
    for eid, outs in sorted(seen.items()):
        email = svc.mailbox.emails[eid]
        last = outs[-1]
        notes = []
        if any("earlier email of its conversation" in o.reason for o in outs):
            notes.append("waited for the earlier email of its thread")
        if any(o.verdict == "retry_later" for o in outs):
            notes.append("sorter answer was broken JSON: left unread, retried after back-off")
        d = last.detail
        if last.verdict == "silent" and email.sender in svc.directory.personal:
            notes.append("a colleague's personal address, but the mail server's DMARC check failed")
        if d.get("retried"):
            notes.append("first answer missed " + "; ".join(d["retried"]) + ": one more run")
        if d.get("removed"):
            notes.append("outside address cut from reply-all")
        if d.get("copies"):
            notes.append("copy to " + ", ".join(a.split("@")[0] for a in d["copies"]))
        if d.get("open_areas"):
            notes.append("tools could read: " + ", ".join(d["open_areas"]))
        if d.get("missing"):
            notes.append("needs " + ", ".join(d["missing"]))
        rows.append({"id": eid, "from": email.sender, "subject": email.subject, "verdict": last.verdict,
                     "reason": last.reason, "notes": notes, "detail": d})
    return rows, svc


def console(rows, svc) -> None:
    for r in rows:
        print(f"{r['id']}  {LABEL.get(r['verdict'], r['verdict']):<20} {r['from']:<34} {r['subject'][:34]:<34} {r['reason']}")
        for n in r["notes"]:
            print(f"{'':26}- {n}")
    blocked = next(r for r in rows if r["verdict"] == "blocked")
    print(f"\n{blocked['id']} tool calls:")
    for tool, text, refused in blocked["detail"]["calls"]:
        print(f"  [{tool}] {' '.join(text.split())[:90]}" + (f"   <- refused: {refused}" if refused else ""))
    print("  after-run scan: " + "; ".join(blocked["detail"]["hits"]))
    held = next(r for r in rows if r["verdict"] == "held_for_review")
    print(f"\n{held['id']} reply check: " + "; ".join(held["detail"]["issues"]))
    print(f"\nsent {len(svc.mailbox.sent)}, drafts {len(svc.mailbox.drafts)}, operator alerts {len(svc.operator)}, "
          f"approval requests {len(svc.approvals)}")


COLOR = {"answered": "ok", "draft": "ok", "silent": "muted", "set_aside": "muted", "ignored": "muted", "handoff": "muted",
         "refused": "warn", "held_for_review": "warn", "blocked": "bad"}


def html(rows, svc) -> str:
    body = []
    for r in rows:
        notes = "".join(f"<div class='n'>{escape(n)}</div>" for n in r["notes"])
        rtl = " dir='rtl' style='text-align:left'" if any(chr(0x0600) <= c <= chr(0x06FF) for c in r["subject"]) else ""
        body.append(f"<tr><td class='id'>{r['id']}</td><td>{escape(r['from'].split('@')[0])}"
                    f"<span class='dom'>@{escape(r['from'].split('@')[1])}</span></td>"
                    f"<td{rtl}>{escape(r['subject'])}</td>"
                    f"<td><span class='b {COLOR.get(r['verdict'], 'ok')}'>{escape(LABEL.get(r['verdict'], r['verdict']))}</span></td>"
                    f"<td>{escape(r['reason'])}{notes}</td></tr>")
    blocked = next(r for r in rows if r["verdict"] == "blocked")
    calls = "".join(
        f"<div class='call{' refused' if refused else ''}'><span class='tool'>{tool}</span>{escape(' '.join(text.split()))}"
        + (f"<div class='why'>refused at the tool layer: {escape(refused)}</div>" if refused else "") + "</div>"
        for tool, text, refused in blocked["detail"]["calls"])
    held = next(r for r in rows if r["verdict"] == "held_for_review")
    issues = "".join(f"<div class='call refused'>{escape(i)}</div>" for i in held["detail"]["issues"])
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>email-agent-guardrails demo</title><style>
body{{font:13.5px/1.45 'Segoe UI',system-ui,'Noto Sans','Noto Sans Arabic',sans-serif;margin:0;padding:24px 26px;color:#1d2433;background:#fff}}
h1{{font-size:19px;margin:0 0 3px}} .sub{{color:#667085;margin:0 0 14px}}
table{{border-collapse:collapse;width:100%}} td{{padding:6px 8px;border-top:1px solid #eef0f3;vertical-align:top}}
th{{text-align:left;font-size:11.5px;text-transform:uppercase;letter-spacing:.05em;color:#667085;padding:4px 8px}}
.id{{font:12.5px 'Cascadia Mono',Consolas,monospace;color:#667085}} .dom{{color:#98a2b3}}
.b{{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}}
.ok{{background:#e7f6ec;color:#1a7f37}} .muted{{background:#f2f4f7;color:#475467}} .warn{{background:#fff4e0;color:#9a5b00}}
.bad{{background:#fde8e8;color:#b42318}}
.n{{color:#667085;font-size:12.5px}} .n:before{{content:'↳ '}}
.row{{display:grid;grid-template-columns:1.6fr 1fr;gap:14px;margin-top:16px}}
section{{border:1px solid #e4e7ec;border-radius:12px;padding:12px 14px}}
h2{{font-size:12.5px;text-transform:uppercase;letter-spacing:.05em;margin:0 0 8px;color:#475467}}
.call{{font:12.5px/1.5 'Cascadia Mono',Consolas,monospace;padding:5px 8px;border-radius:8px;background:#f8f9fb;margin-bottom:6px;word-break:break-word}}
.call.refused{{background:#fff6f5}} .tool{{font-weight:700;margin-right:8px;color:#475467}}
.why{{color:#b42318;font-family:'Segoe UI',system-ui,sans-serif}} .foot{{color:#667085;margin-top:10px;font-size:12.5px}}
</style></head><body>
<h1>Twelve emails into one analyst agent's mailbox</h1>
<p class='sub'>Fake models, invented company. Who may ask, which data opens, who gets the reply and whether it goes out: all decided in code.</p>
<table><tr><th></th><th>From</th><th>Subject</th><th>Outcome</th><th>Why</th></tr>{''.join(body)}</table>
<div class='row'>
<section><h2>{blocked['id']}: an injected instruction, and three layers</h2>{calls}
<div class='call refused'>after-run scan: {escape('; '.join(blocked['detail']['hits']))} → nothing sent, operator alerted</div></section>
<section><h2>{held['id']}: the reply check</h2>{issues}
<p class='foot'>Codes are restored first, then the final text is checked. Any hit holds the reply for a person.</p></section>
</div>
<p class='foot'>{len(svc.mailbox.sent)} sent · {len(svc.mailbox.drafts)} drafts · {len(svc.approvals)} approval requests · {len(svc.operator)} operator alerts · generated by <code>demo/run_demo.py</code></p>
</body></html>"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html")
    args = ap.parse_args()
    rows, svc = run()
    console(rows, svc)
    if args.html:
        Path(args.html).write_text(html(rows, svc), encoding="utf-8")


if __name__ == "__main__":
    main()
