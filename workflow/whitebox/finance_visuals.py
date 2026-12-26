"""Local, versioned styles for the two finance workspaces. No remote assets."""
from .finance import PALETTE


def redesign(files, ui):
    """Opt in only on a new design, preserving historical source digests."""
    files["frontend/index.html"] = files["frontend/index.html"].replace(
        '<html data-taste-layout=', '<html data-finance-edition="workspace-2" data-taste-layout=', 1)
    if ui["layout"] == "studio":
        files["frontend/style.css"] += """
@media (min-width:821px) {
  #login { grid-template-columns:minmax(428px,45fr) 55fr; background:#f3f5f8; }
  .loginArt { grid-column:2; grid-row:1; margin:22px 22px 22px 0; border-radius:22px; }
  .loginArea { grid-column:1; grid-row:1; padding-inline:36px; }
  #loginForm { width:min(100%,400px); }
  #samples { background:white; border:1px solid var(--line); border-radius:12px; overflow:hidden; }
  #samples button { padding-inline:14px; }
  #samples button:last-child { border-bottom:none; }
  #loginTitle { font-size:32px; letter-spacing:-.02em; }
  #loginSubmit { border-radius:10px; }
}
.metric:first-child { background:linear-gradient(120deg,var(--rail),color-mix(in srgb,var(--blue) 52%,var(--rail))); }
.metric:first-child .glyph { color:#dddfff; }
.metric .track span { background:#a7f3d0; }
.brand rect { fill:var(--blue); }
.dashboard .panelHead { border-bottom:1px solid var(--line); margin-bottom:8px; }
.dashboard .panelHead h2 { letter-spacing:.015em; }
"""


def styles(layout: str, theme: str) -> str:
    if layout not in ("ledger", "studio") or theme not in PALETTE:
        raise ValueError("未知的财务工作台布局或主题。")
    tokens = f"\n:root {{ --heliu-layout:{layout}; --blue:{PALETTE[theme]}; }}\n"
    return tokens + _COMMON + (_LEDGER if layout == "ledger" else _STUDIO)


_COMMON = """
:root {
  --soft:color-mix(in srgb,var(--blue) 7%,white);
  --focus:color-mix(in srgb,var(--blue) 18%,transparent);
  --line:#e1e5eb;
  --muted:#5f6a7b;
  --ink:#18202d;
}
.brand rect { fill:var(--blue); }
.brand { display:grid; grid-template-columns:36px 1fr; column-gap:10px; align-content:center; }
.brand svg { grid-row:span 2; width:36px; }
.brand strong { margin:0; font-size:18px; letter-spacing:0; line-height:1.3; }
.brand span { padding:0; border:0; font-size:11px; letter-spacing:.14em; }
.campus svg { background:none; }
.metric:first-child:after { content:none; }
.metric strong,.detailAmount,.waiting strong { font-family:"Segoe UI Variable","Segoe UI",sans-serif; }
.metric strong { white-space:nowrap; letter-spacing:-.035em; }
.lines path[stroke="#245cf4"] { stroke:var(--blue); }
#area stop { stop-color:var(--blue); }
.budgetLine:nth-child(3n) .track span { background:color-mix(in srgb,var(--blue) 80%,white); }
.budgetLine:nth-child(3n+1) .track span { background:color-mix(in srgb,var(--blue) 65%,white); }
.budgetLine[aria-pressed="true"],.plot button[aria-pressed="true"],tbody tr:hover { background:var(--soft); }
.plot button[aria-pressed="true"]:before,.plot button:hover:before { border-color:var(--blue); }
.plot button:hover i,.plot button[aria-pressed="true"] i { box-shadow:0 0 0 5px var(--focus); }
.field,.search,.formBody input,.formBody select,textarea { border-color:#cfd6df; }
.field:focus-within,.role:focus-within,.search:focus-within,
.formBody input:focus,.formBody select:focus,textarea:focus {
  box-shadow:0 0 0 3px var(--focus); border-color:var(--blue);
}
:focus-visible { outline-color:var(--blue); }
.formBody input[readonly],.actions,th { background:#f7f8fa; }
.budgetHint { color:color-mix(in srgb,var(--blue) 70%,black); }
button.primary:hover:not(:disabled) { background:color-mix(in srgb,var(--blue) 85%,black); }
@media (min-width:1201px) and (max-width:1360px) {
  td,th { padding-inline:5px; }
  #entries :is(td,th):nth-child(3) { width:19%; }
}
"""


_LEDGER = """
:root { background:white; --side:clamp(164px,13vw,196px); --nav:52px; --inset:16px; --gap:16px; }
aside { background:#f8f9fa; }
.brand { margin:10px 0 0 23px; }
.campus { color:var(--muted); }
.campus svg { color:#d1d6de; }
nav { padding-inline:10px; }
nav small { color:var(--muted); margin:23px 0 8px 12px; }
nav button { padding-inline:12px; min-height:36px; margin-bottom:2px; gap:10px; background:none; }
nav [aria-current="page"] { color:var(--ink); background:#e9edf2; }
nav [aria-current="page"] .glyph { color:var(--blue); }
nav .glyph { width:16px; height:16px; }
button,.field,.search,.formBody input,.formBody select,textarea,.budgetHint { border-radius:6px; }
button.primary { box-shadow:none; }
.pageHead { padding:17px 0; }
h1 { font-size:22px; }
h2 { font-size:15px; }
#metrics,article,.dashboard { border:1px solid var(--line); border-radius:8px; box-shadow:none; }
.metric { padding:13px var(--inset); gap:2px; }
.metric strong { font-size:clamp(21px,1.78vw,29px); }
.metric:first-child { color:var(--ink); background:none; margin:0; border-radius:0; }
.metric:first-child>span,.metric>span,.metric:first-child small { color:var(--muted); }
.metric:first-child .glyph { color:var(--blue); }
.metric+.metric { border-left:1px solid var(--line); }
.metric+.metric:not(:nth-child(2)):before { content:none; }
.dashboard { gap:0; }
.dashboard article { border:none; border-radius:0; background:transparent; }
.dashboard article:nth-child(even) { border-left:1px solid var(--line); }
.dashboard article:nth-child(n+3) { border-top:1px solid var(--line); }
.dashboard .panelHead { min-height:46px; }
.budgetLine { min-height:31px; }
button.waiting { min-height:51px; }
.budgetLine .track { height:4px; }
td { height:41px; }
th { height:35px; font-weight:600; }
dialog { border-radius:10px; }
.formBody { gap:14px; padding-block:18px; }
"""


_STUDIO = """
:root { background:#f3f5f8; --ink:#101b30; --rail:#111c30; }
aside { background:var(--rail); color:white; border:none; }
.brand { margin:12px 0 0 26px; }
.brand span,.campus,nav small { color:#a7b6cf; }
.campus svg { color:#384961; }
nav button { color:#d3dbea; background:transparent; }
nav button:hover:not(:disabled) { color:white; background:#23324b; }
nav [aria-current="page"] { background:var(--blue); color:white; }
nav button:focus-visible { outline-color:#a7ceff; }
#badge { color:#ffce82; background:#503c25; }
header { background:#f3f5f8; }
#avatar { background:var(--rail); }
#metrics { gap:var(--gap); background:none; box-shadow:none; border:0; }
.metric,article { border:1px solid var(--line); border-radius:13px; box-shadow:0 2px 4px #13234605; }
.metric { background:white; padding-inline:var(--inset); }
.metric+.metric:not(:nth-child(2)):before { content:none; }
.metric:first-child {
  margin:0; background:color-mix(in srgb,var(--blue) 23%,var(--rail));
  border-color:transparent; border-radius:13px;
}
.metric:first-child small,.metric:first-child>span { color:#e1ebff; }
.metric strong { font-size:clamp(21px,1.88vw,32px); }
.switcher { background:#f1f3f7; }
.switcher [aria-pressed="true"] { color:var(--ink); }
.status { border-radius:20px; padding-inline:10px; }
@media (min-height:876px) {
  .dashboard .panelHead { min-height:60px; }
  #trendChart,#categoryChart { height:clamp(220px,24vh,300px); }
}
"""
