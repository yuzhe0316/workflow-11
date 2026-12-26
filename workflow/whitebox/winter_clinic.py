"""Optional winter artwork for a resource workspace. No catalogue or business logic."""


def apply(files: dict) -> None:
    html = files["frontend/index.html"]
    anchor = '<div class="intro">'
    if html.count(anchor) != 1 or 'class="winter-town"' in html:
        raise ValueError("冬日插画需要唯一的工作台标题区。")
    files["frontend/index.html"] = html.replace(anchor, anchor + _TOWN)
    files["frontend/style.css"] += _STYLE


_TOWN = """
        <svg class="winter-town" viewBox="0 0 580 154" aria-hidden="true" focusable="false"
             xmlns="http://www.w3.org/2000/svg" stroke-linecap="round" stroke-linejoin="round">
          <defs>
            <g id="fir">
              <path d="M0 0L-12 27l5-1-12 19 8-2-14 23 24-4 24 4-13-22 7 2-11-20 6 1Z" fill="currentColor"/>
              <path d="M0 0L-10 22l7-4 3 4 3-5 6 4ZM-8 28l-9 15 10-6 4 3 6-6 10 5-6-11-6 4Z" fill="#e7f3ed"/>
              <path d="M0 27v48M0 58l12-7M0 53l-10-6" stroke="#0e3b35" stroke-width="2"/>
            </g>
            <g id="pane">
              <rect width="14" height="17" rx="1" fill="#265354"/>
              <path fill="#ffd490" d="M2 2h10v13H2z"/>
              <path d="M7 1v15M1 7h12" stroke="#976854" stroke-width="1.3"/>
              <path d="M-1 17h16" stroke="#fff8e9" stroke-width="3"/>
            </g>
            <path id="glint" d="M0-7 1.6-1.6 6 0 1.6 1.5 0 7-1.6 1.5-6 0-1.6-1.6Z" fill="#ffe8ad"/>
            <g id="lamp">
              <path d="M0 0v26" stroke="#153a35" stroke-width="3"/>
              <circle r="10" fill="#ffe8b0" opacity=".16"/>
              <circle r="4.5" fill="#ffeac4"/>
            </g>
          </defs>
          <circle cx="400" cy="45" r="31" fill="#ffe7aa"/>
          <path d="M38 135Q122 111 193 76T310 79Q383 44 429 72T590 49V156H38Z" fill="#386659"/>
          <path d="M31 145Q85 132 114 118T209 104Q273 82 350 98T478 90L580 69V155H20Z" fill="#8baea0"/>
          <g fill="none" stroke="#a9c9bf" stroke-width="1.5" opacity=".65">
            <path d="M56 100q52 1 82-16t57-18M466 82q42-20 98-23M12 115l38-4"/>
          </g>
          <g fill="#fff8ea">
            <circle cx="57" cy="54" r="2"/><circle cx="101" cy="30" r="1.4"/>
            <circle cx="139" cy="68" r="2"/><circle cx="205" cy="19" r="2.3"/>
            <circle cx="245" cy="52" r="1.5"/><circle cx="321" cy="32" r="2.2"/>
            <circle cx="419" cy="84" r="1.7"/><circle cx="449" cy="44" r="2.3"/>
            <circle cx="552" cy="45" r="1.8"/><circle cx="526" cy="18" r="1.3"/>
          </g>
          <use href="#glint" x="30" y="76"/><use href="#glint" x="173" y="35"/>
          <use href="#glint" x="358" y="16"/><use href="#glint" x="470" y="18"/>
          <g color="#366c5c">
            <use href="#fir" transform="translate(120 59) scale(.94)"/>
            <use href="#fir" transform="translate(195 49) scale(1.05)"/>
            <use href="#fir" transform="translate(446 61) scale(.95)"/>
            <use href="#fir" transform="translate(555 32) scale(1.4)"/>
          </g>
          <path d="M194 79h206v58H194Z" fill="#f1c498"/>
          <path d="M192 81h211v8H192ZM351 80v54h-19V80" fill="#d89876"/>
          <path d="M183 82l23-25h177l26 25Z" fill="#a83b3c"/>
          <path d="M185 79l20-22h179l22 22M186 82h220" fill="none" stroke="#fff8eb" stroke-width="5"/>
          <path d="M220 58v-12h11v12" fill="#b55e46"/><path d="M219 46h13" stroke="#fff8eb" stroke-width="4"/>
          <path d="M227 38q7-6 0-11t3-12" fill="none" stroke="#daebdd" stroke-width="5" opacity=".4"/>
          <use href="#pane" x="206" y="91"/><use href="#pane" x="234" y="91"/>
          <use href="#pane" x="349" y="91"/><use href="#pane" x="376" y="91"/>
          <use href="#pane" x="206" y="115"/><use href="#pane" x="234" y="115"/>
          <use href="#pane" x="349" y="115"/><use href="#pane" x="376" y="115"/>
          <path d="M257 136V63L297 29l40 34v73Z" fill="#fff2d9"/>
          <path d="M253 73l44-40 45 40M262 76h70" fill="none" stroke="#b2483e" stroke-width="4"/>
          <path d="M251 69l46-41 47 41" fill="none" stroke="#fcfdf3" stroke-width="5"/>
          <path d="M297 28V9l20 5-20 6" fill="#e85148" stroke="#fff2d9"/>
          <circle cx="297" cy="57" r="12" fill="#225249"/>
          <path d="M297 49v9l6 3" fill="none" stroke="#ffe3a5" stroke-width="2"/>
          <path d="M280 134v-25a17 17 0 0 1 34 0v25" fill="#24564f"/>
          <path d="M286 132v-22a11 11 0 0 1 22 0v22" fill="#ffcf7a"/>
          <path d="M297 100v34M286 112h22" stroke="#24564f" stroke-width="2"/>
          <path d="M266 87v44M328 87v44" stroke="#e9caab" stroke-width="6"/>
          <path d="M260 77q20 19 37 0 16 19 36 0" fill="none" stroke="#19614f" stroke-width="4"/>
          <path d="M277 86h.1m38 0h.1M297 79h.1" stroke="#cd3546" stroke-width="6"/>
          <path d="M0 154Q82 124 189 130T372 128Q454 119 580 133v21Z" fill="#faf9ec"/>
          <path d="M263 154l31-22h10l37 22M78 154l127-13-37 13M368 139l200 10-42 5" fill="#cce0da"/>
          <use href="#lamp" x="249" y="110"/><use href="#lamp" x="345" y="111"/>
          <g color="#185344">
            <use href="#fir" transform="translate(92 91) scale(.7)"/>
            <use href="#fir" transform="translate(168 41) scale(1.38)"/>
            <use href="#fir" transform="translate(410 64) scale(1.05)"/>
            <use href="#fir" transform="translate(506 24) scale(1.64)"/>
            <use href="#fir" transform="translate(544 79) scale(.9)"/>
          </g>
          <path d="M506 10l3 7h8l-6 5 2 8-7-5-7 5 2-8-6-5h8Z" fill="#ffd066"/>
          <path d="M488 69q13 11 33-3m-39 28q27 10 49-8m-57 31q36 12 62-10" fill="none" stroke="#c79b58" stroke-width="1.6"/>
          <path d="M491 72h.1M514 71h.1M500 98h.1M529 89h.1M485 121h.1M522 117h.1" stroke="#ffdc85" stroke-width="6"/>
          <path d="M502 75h.1M484 95h.1M516 95h.1M503 122h.1M533 111h.1" stroke="#e55251" stroke-width="6"/>
          <g transform="translate(135 127)">
            <circle r="12" fill="#fff" stroke="#cedfdc"/><circle cy="-16" r="9" fill="#fff"/>
            <path d="M-6-18h.1M0-18h.1M0-2h.1M0 4h.1" stroke="#253a40" stroke-width="2.4"/>
            <path d="M-4-16l-10 2 10 1" fill="#ef8936"/><path d="M-8-9q14 4 21-1L18 2" stroke="#bc3342" stroke-width="4" fill="none"/>
            <path d="M-9-21q6-18 18 0Z" fill="#bc3342"/><circle cy="-30" r="3" fill="white"/>
          </g>
        </svg>"""


_STYLE = """
:root {
  --pine:#123f37;--berry:#ad3143;--ink:#19372e;--muted:#566b62;
  --line:#dddcd2;--quiet:#f6f4ed;--wash:#eaf3ec;
}
body{background:#f7f5ee}
header{background:#fffef9}
header .frame{height:60px}
.brand svg{color:var(--pine)}
.identity select{background:#fffef9;border-radius:7px}
main.frame{padding-top:18px}
.intro{background:var(--pine);color:#fffaf1;position:relative;isolation:isolate;
  min-height:clamp(132px,11vw,154px);padding:20px 30px;align-items:center;justify-content:flex-start;
  gap:18px;overflow:hidden;border-radius:16px;margin-bottom:16px}
.intro>div{max-width:calc(53% - 92px)}
.winter-town{position:absolute;pointer-events:none;right:0;bottom:0;width:49%;height:auto;z-index:-1}
#eyebrow{color:#ffdf9c;font-size:13px;letter-spacing:.04em}
h1{letter-spacing:.01em;font-size:clamp(25px,2.15vw,32px)}
.refresh{background:#ffffff0c;color:#fffbea;border-color:#ffffff59;flex-shrink:0}
.refresh:hover{background:#ffffff20}
.refresh:focus-visible{outline-color:#f9d78b}
#util{padding:6px 0 0;border:none;margin:0 0 16px}
#util>div:first-child{flex-wrap:wrap;gap:5px 16px}
#util-groups{gap:8px 12px}
#util-groups button{min-width:0;grid-template-columns:minmax(0,1fr) auto;background:#fffefb;
  border-radius:10px;border:1px solid var(--line);padding:11px 15px;gap:9px 6px}
#util-groups button:is(:hover,[aria-pressed=true]){color:var(--pine);border-color:#679784}
#util-groups span{font-size:12px;color:var(--muted)}
#util-groups progress{height:6px;min-width:0;appearance:none;accent-color:var(--berry)}
#util-groups progress::-webkit-progress-bar{background:#ece9df;border-radius:6px}
#util-groups progress::-webkit-progress-value{background:var(--berry);border-radius:6px}
.workspace{gap:18px}
.workspace>section,aside{background:#fffefb;border:1px solid var(--line);border-radius:14px;padding:18px;min-width:0}
#calendar{gap:7px}
.day{padding:9px 4px;border-radius:9px;background:#fffefb}
.day strong{font-size:18px}
.day[aria-pressed=true]{background:var(--pine);border-color:var(--pine)}
.day[aria-pressed=true] span{color:#ffdf9c}
#calendar:not([hidden])+.filters{margin-top:16px}
.filters{margin-bottom:12px}
#categories{flex-wrap:wrap;min-width:0}
#categories button{border-radius:20px;padding:7px 12px}
#categories button[aria-pressed=true]{color:var(--berry);background:#fcebea}
.find{flex-shrink:0;background:white}
.find:focus-within{border-color:var(--pine);box-shadow:0 0 0 3px #123f3715}
.room{grid-template-columns:minmax(150px,2.4fr) repeat(8,minmax(0,1fr));min-height:74px;gap:6px}
.room>div{padding-right:5px}
.slot{color:#1b5848;font-weight:600;height:36px}
.slot:hover:not(:disabled){border-color:#648d7f}
.slot[aria-pressed=true],.legend span:last-child:before,.primary{background:var(--berry);color:white}
.slot:disabled{color:#717571}
.detail{padding:18px;background:#eff4ee;border-radius:10px}
.label,#notice,#selection b{color:var(--pine)}
.label{display:flex;align-items:center;gap:8px}
.label:before{content:"";width:8px;height:8px;border-radius:50%;background:var(--berry)}
#selection{min-height:76px}
.primary{border-radius:7px}
.primary:disabled{background:#d8e3da;color:#4c6359;opacity:1}
.records{margin-top:8px}
#history .none{border-top:1px solid var(--line);margin-top:12px;padding-block:18px}
@media(max-width:1120px){
  .workspace>section,aside{padding:13px}
  .room{grid-template-columns:minmax(122px,2fr) repeat(8,minmax(0,1fr));gap:4px}
}
@media(max-width:780px){
  .intro{padding:18px 18px 23vw}
  .intro>div{max-width:calc(100% - 95px)}
  .winter-town{width:88%}
}
"""
