// Product names select a drawing. Only local shapes ever enter the SVG.
function productArtwork(listing) {
  const title = listing.title;
  let shapes;
  if (/摄影(?:作品|画|图)?集|写真集|相册|画册|影集|photo\s*(?:book|album)/i.test(title)) {
    shapes = `
      <g transform="rotate(-10 120 85)">
        <rect x="62" y="34" width="125" height="108" rx="5" fill="#24334c"/>
        <path d="M71 34h114v105H71z" fill="#fff6e1"/>
        <path d="M80 134h102m-8-5h8V43" stroke="#dccab1" stroke-width="2" fill="none"/>
        <rect x="55" y="26" width="125" height="105" rx="4" fill="#fbf3dc"/>
        <path d="M69 26v105h-9q-5 0-5-5V31q0-5 5-5Z" fill="#3d5075"/>
        <path d="M63 26v105" stroke="#6d80aa" stroke-width="2"/>
        <path d="M80 37h89v64H80z" fill="#f4bb88"/>
        <circle cx="144" cy="58" r="12" fill="#fff3c0"/>
        <path d="M80 66h15V48h10v22h12V57h9v18h20V65h10V50h6v26h7v25H80Z" fill="#b37169"/>
        <path d="M80 76h19V61h13v25h23V70h8v13h17V72h9v29H80Z" fill="#324265"/>
        <path d="M104 68v12m35-6v7m-52 1v10m75-12v9" stroke="#ffe0a5" stroke-width="3" stroke-dasharray="3 3"/>
        <path d="M80 112h47" stroke="#283651" stroke-width="5"/>
        <path d="M80 119h25m52-7h12" stroke="#a17761" stroke-width="2"/>
      </g>`;
  } else if (/铅笔|彩铅|pencils?/i.test(title)) {
    const colors = ['#453884', '#5964c9', '#4f9bd2', '#278e89', '#83ab67', '#e9b332', '#e57736', '#cf4855', '#bd5b8f'];
    shapes = `<g transform="rotate(14 120 85)">
      <rect x="53" y="44" width="134" height="94" rx="7" fill="#263352"/>
      <rect x="56" y="48" width="128" height="80" rx="6" fill="#151c2d"/>
      ${colors.map((color, i) => `
        <g transform="translate(${64 + 14 * i} ${18 + (i % 3) * 4})" fill="${color}">
          <path d="M-6 20 0 0l6 20Z" fill="#f6d6ab"/>
          <path d="M-2 7 0 0l2 7Z"/>
          <path d="M-6 20q3-4 6 0 3-4 6 0v75H-6Z"/>
          <path d="M-3 20v71" stroke="#fff" stroke-width="3" opacity=".3"/>
        </g>`).join('')}
      <rect x="53" y="82" width="134" height="53" rx="5" fill="#465ca7"/>
      <path d="M53 87h134" stroke="#8da3ec" stroke-width="2"/>
      <path d="M68 112h36m-36 6h19" stroke="#fbf4e0" stroke-width="3"/>
      <circle cx="147" cy="109" r="13" fill="#ed704b"/>
      <circle cx="161" cy="109" r="13" fill="#ffd270" opacity=".9"/>
    </g>`;
  } else if (/露营椅|折叠椅|月亮椅|野营椅|(?:camping|folding) chair/i.test(title)) {
    shapes = `
      <g fill="none" stroke="#2e3441" stroke-width="6" stroke-linecap="round">
        <path d="M63 29 79 87l82 55m8-107-8 56-95 51"/>
        <path d="m53 93 49 43m81-43-48 43" stroke="#565c66"/>
      </g>
      <path d="M62 25Q112 17 171 31L161 91 79 87Z" fill="#365652"/>
      <path d="M70 30Q113 23 164 35l-9 43q-37-11-72-2Z" fill="#527975"/>
      <path d="M80 62q39-5 79 3" stroke="#7fa59e" stroke-width="2" fill="none"/>
      <path d="M103 39h28v9h-28z" fill="#f6d7a6"/>
      <path d="M78 76q37 10 84 4l23 19q-80 9-134-4Z" fill="#668b7d"/>
      <path d="M51 95q68 10 134 4v6q-68 7-134-4Z" fill="#294e46"/>
      <path d="M54 96V69l18-5m111 35V74l-18-6" stroke="#353c42" stroke-width="5" fill="none"/>
      <path d="m46 69 30-8m88 5 28 9" stroke="#be7842" stroke-width="8" stroke-linecap="round"/>
      <circle cx="118" cy="116" r="5" fill="url(#metal)" stroke="#242838" stroke-width="3"/>
      <path d="M62 142h10m84 0h10" stroke="#21212e" stroke-width="6" stroke-linecap="round"/>`;
  } else if (/羽毛球拍|羽球拍|网球拍|(?:badminton|tennis) rac(?:k|qu)et/i.test(title)) {
    const lines = Array.from({length: 13}, (_, i) => {
      const f = (i - 6) / 7, k = Math.sqrt(1 - f * f);
      return 'M' + (34*f) + ' ' + (-43*k) + 'v' + (86*k) + 'M' + (-34*k) + ' ' + (43*f) + 'h' + (68*k);
    });
    shapes = `
      <g transform="translate(155 58) rotate(55)">
        <path d="M0 42v88" stroke="url(#ink)" stroke-width="5"/>
        <path d="M0 91v39" stroke="#224884" stroke-width="12"/>
        <path d="M0 91v39" stroke="#809bd3" stroke-width="10" stroke-dasharray="2 5"/>
        <path d="M0 86v6m0 35v5" stroke="#1d2844" stroke-width="14"/>
        <ellipse rx="34" ry="43" fill="#ffffff57" stroke="#2b395d" stroke-width="7"/>
        <path d="${lines.join('')}" stroke="#697594" stroke-width="1" fill="none"/>
        <path d="M-34 0a34 43 0 0 1 68 0" fill="none" stroke="#4775db" stroke-width="7"/>
        <path d="M-31 17q7 21 31 29 25-8 31-29" fill="none" stroke="#db663d" stroke-width="4"/>
      </g>
      <g transform="translate(159 132) rotate(30)">
        <circle r="10" fill="url(#metal)"/>
        <path d="M-9-3-17-34q17-6 34 0L9-3Z" fill="#fffdf1" stroke="#cbbeab"/>
        <path d="M-5-6-9-36M0-6v-31M5-6l4-30m-22 12h26" stroke="#d9cfbb" stroke-width="2"/>
        <path d="M-10-3h20" stroke="#27364b" stroke-width="5"/>
      </g>`;
  } else if (/双肩包|背包|书包|backpack/i.test(title)) {
    shapes = `
      <path d="M105 37q0-33 30 0" fill="none" stroke="#543d33" stroke-width="7"/>
      <rect x="57" y="78" width="126" height="59" rx="12" fill="#354f4e"/>
      <rect x="68" y="30" width="104" height="115" rx="24" fill="#4c716b"/>
      <path d="M71 109V69q0-32 24-32h50q23 0 23 32v40" fill="none" stroke="#78a095" stroke-width="3"/>
      <rect x="73" y="86" width="94" height="54" rx="13" fill="#354f4e"/>
      <rect x="76" y="84" width="88" height="52" rx="12" fill="#659089"/>
      <path d="M80 98h80" stroke="#2e4147" stroke-width="4"/>
      <path d="M143 98v12" stroke="#e9be7f" stroke-width="5"/>
      <path d="m120 45 14 13-14 13-14-13Z" fill="#d09861"/>
      <path d="M117 54v8m6-8v8" stroke="#785333" stroke-width="2"/>`;
  } else {
    return null;
  }
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 240 170');
  svg.setAttribute('aria-hidden', 'true');
  svg.innerHTML = '<use href="#shadow"/>' + shapes;
  return svg;
}
