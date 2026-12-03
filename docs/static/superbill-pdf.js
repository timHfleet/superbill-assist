/* Superbill PDF: builds a one-page (or longer) superbill as a PDF, right in the browser.
   No libraries and no network: the note never leaves this device. Uses the PDF standard fonts
   (Helvetica, Courier), so the file is small and opens anywhere.

   superbillPdf({analysis, visit: {label, patient, setting}, date}) -> Uint8Array
   In the page: window.superbillPdf(...). In Node (tests): require('./superbill-pdf.js'). */
(function (root) {
  'use strict';
  const W = 612, H = 792, M = 42;                         // US Letter, points
  const C = {deep: [10, 61, 52], green: [13, 102, 86], mint: [127, 224, 196], ink: [16, 32, 28],
             muted: [76, 95, 90], line: [217, 227, 224], tint: [238, 246, 243], warn: [180, 80, 10], warnSoft: [253, 238, 221]};
  // Helvetica advance widths (1/1000 em) for ASCII 32-126, from the standard font metrics.
  const HV = [278,278,355,556,556,889,667,191,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,278,278,584,584,584,556,
    1015,667,667,722,722,667,611,778,722,278,500,667,556,833,722,778,667,778,722,667,611,722,667,944,667,667,611,278,278,278,469,556,333,
    556,556,500,556,556,278,556,556,222,222,500,222,833,556,556,556,556,333,500,278,556,500,722,500,500,500,334,260,334,584];
  const HB = [278,333,474,556,556,889,722,238,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,333,333,584,584,584,611,
    975,722,722,722,722,667,611,778,722,278,556,722,611,833,722,778,667,778,722,667,611,722,667,944,667,667,611,333,278,333,584,556,333,
    556,611,556,611,556,333,611,611,278,278,556,278,889,611,611,611,611,389,556,333,611,556,778,556,556,500,389,280,389,584];
  // Characters outside ASCII that the standard fonts' WinAnsi encoding can show.
  const WIN = {'–': 0x96, '—': 0x97, '‘': 0x91, '’': 0x92, '“': 0x93, '”': 0x94, '·': 0xb7,
               '•': 0x95, 'é': 0xe9, '°': 0xb0, '…': 0x85, ' ': 0x20};

  const code = ch => { const c = ch.charCodeAt(0); return c >= 32 && c < 127 ? c : (WIN[ch] || 63); };
  function width(text, font, size){
    if (font === 'F3') return text.length * 600 * size / 1000;
    const t = font === 'F2' ? HB : HV;
    let w = 0; for (const ch of text){ const c = code(ch); w += c >= 32 && c < 127 ? t[c - 32] : 556; }
    return w * size / 1000;
  }
  function wrap(text, font, size, max){
    const out = []; let line = '';
    for (const word of String(text).split(/\s+/).filter(Boolean)){
      const next = line ? line + ' ' + word : word;
      if (line && width(next, font, size) > max){ out.push(line); line = word; } else line = next;
    }
    if (line) out.push(line);
    return out.length ? out : [''];
  }
  const esc = s => [...s].map(ch => { const c = code(ch); return c === 40 || c === 41 || c === 92 ? '\\' + ch : c > 126 ? '\\' + c.toString(8).padStart(3, '0') : String.fromCharCode(c); }).join('');
  const rgb = c => c.map(v => (v / 255).toFixed(3)).join(' ');

  function superbillPdf({analysis: a, visit = {}, date = new Date()}){
    const pages = []; let ops, y;
    const newPage = () => { ops = []; pages.push(ops); y = H - M; };
    const ensure = h => { if (y - h < 64) { newPage(); y -= 8; } };
    const rect = (x, yy, w, h, fill) => ops.push(`${rgb(fill)} rg ${x.toFixed(1)} ${yy.toFixed(1)} ${w.toFixed(1)} ${h.toFixed(1)} re f`);
    const hline = (x1, x2, yy, col = C.line, lw = 0.8) => ops.push(`${rgb(col)} RG ${lw} w ${x1} ${yy.toFixed(1)} m ${x2} ${yy.toFixed(1)} l S`);
    const text = (x, yy, s, font = 'F1', size = 10, col = C.ink) => ops.push(`BT /${font} ${size} Tf ${rgb(col)} rg ${x.toFixed(1)} ${yy.toFixed(1)} Td (${esc(String(s))}) Tj ET`);
    const right = (xr, yy, s, font, size, col) => text(xr - width(String(s), font, size), yy, s, font, size, col);
    const heading = (s, next = 30) => { ensure(34 + next); y -= 22; text(M, y, s, 'F2', 11.5, C.green); y -= 7; hline(M, W - M, y, C.green, 1.2); y -= 4; };
    const dateText = date.toLocaleDateString('en-US', {year: 'numeric', month: 'short', day: 'numeric'});

    newPage();
    // Header band
    rect(0, H - 80, W, 80, C.deep);
    text(M, H - 44, 'SUPERBILL', 'F2', 22, [255, 255, 255]);
    text(M, H - 62, 'Superbill Assist  ·  prototype with invented sample visits', 'F1', 9.5, C.mint);
    const ready = !!a.ready_for_coder, stamp = ready ? 'READY FOR CODER' : 'NOT READY', sw = width(stamp, 'F2', 11) + 24;
    rect(W - M - sw, H - 56, sw, 26, ready ? C.mint : C.warnSoft);
    text(W - M - sw + 12, H - 47, stamp, 'F2', 11, ready ? C.deep : C.warn);
    y = H - 80 - 20;

    // Visit details: four labelled boxes in a row
    const fields = [['Patient', visit.patient || 'Not given'], ['Visit', visit.label || 'Visit'], ['Setting', visit.setting || 'Not given'], ['Date', dateText]];
    const fw = (W - 2 * M - 3 * 10) / 4;
    fields.forEach(([k, v], i) => {
      const x = M + i * (fw + 10);
      rect(x, y - 46, fw, 52, C.tint);
      text(x + 10, y - 8, k, 'F1', 8.5, C.muted);
      wrap(v, 'F2', 10, fw - 20).slice(0, 2).forEach((l, j) => text(x + 10, y - 24 - j * 12, l, 'F2', 10));
    });
    y -= 54;

    // Office visit (E/M)
    heading('Office visit (E/M)');
    y -= 24; text(M, y, a.em || '-', 'F3', 22, C.green);
    const em = (a.is_new ? 'Office or outpatient visit, new patient' : 'Office or outpatient visit, established patient');
    text(M + 110, y + 8, em, 'F2', 10.5);
    const basis = wrap(a.basis || '', 'F1', 9.5, W - 2 * M - 110);
    basis.forEach((l, i) => text(M + 110, y - 6 - i * 12, l, 'F1', 9.5, C.muted));
    y -= 14 + basis.length * 12;
    const levels = ['', 'Straightforward', 'Low', 'Moderate', 'High'], mw = (W - 2 * M - 2 * 10) / 3;
    const why = (a.mdm || []).map(m => wrap(m.why || '', 'F1', 9, mw - 20));
    const mh = 18 + 11 * Math.max(1, ...why.map(l => l.length));
    (a.mdm || []).forEach((m, i) => {
      const x = M + i * (mw + 10);
      rect(x, y - mh, mw, mh, C.tint);
      text(x + 10, y - 13, `${m.label}: ${levels[m.level] || ''}`, 'F2', 9.5);
      why[i].forEach((l, j) => text(x + 10, y - 27 - j * 11, l, 'F1', 9, C.muted));
    });
    if (why.length) y -= mh;

    // Code tables
    const table = (title, cols, rows) => {
      heading(title);
      if (!rows.length){ y -= 16; text(M, y, 'None', 'F1', 10, C.muted); return; }
      ensure(20); y -= 16;
      cols.forEach(c => c.align === 'r' ? right(c.x + c.w, y, c.head, 'F2', 8.5, C.muted) : text(c.x, y, c.head, 'F2', 8.5, C.muted));
      y -= 6;
      rows.forEach(r => {
        const desc = wrap(r.desc, 'F1', 10, cols[2].w - 4), h = 6 + desc.length * 12;
        ensure(h + 4);
        hline(M, W - M, y);
        const top = y - 13;
        if (r.warn) rect(M, y - h - 2, W - 2 * M, h + 2, C.warnSoft);
        text(cols[0].x, top, r.ref, 'F2', 10, C.muted);
        text(cols[1].x, top, r.code, 'F3', 10.5, r.warn ? C.warn : C.ink);
        desc.forEach((l, i) => text(cols[2].x, top - i * 12, l, 'F1', 10));
        cols.slice(3).forEach((c, i) => right(c.x + c.w, top, r.extra[i], 'F1', 10));
        y -= h + 2;
      });
      hline(M, W - M, y);
    };
    const dx = (a.codes || []).filter(c => c.type === 'dx'), cpt = (a.codes || []).filter(c => c.type === 'cpt');
    table('Diagnoses (ICD-10-CM)',
      [{x: M, w: 24, head: '#'}, {x: M + 30, w: 90, head: 'Code'}, {x: M + 120, w: W - 2 * M - 120, head: 'Description'}],
      dx.map((c, i) => ({ref: String.fromCharCode(65 + i), code: c.code, desc: c.desc, warn: !!c.flag, extra: []})));
    const pw = W - 2 * M;
    table('Procedures and services (CPT)',
      [{x: M, w: 24, head: '#'}, {x: M + 30, w: 90, head: 'Code'}, {x: M + 120, w: pw - 120 - 120, head: 'Description'},
       {x: W - M - 110, w: 50, head: 'Modifier', align: 'r'}, {x: W - M - 40, w: 40, head: 'Units', align: 'r'}],
      [{code: a.em, desc: em}, ...cpt].filter(c => c.code).map((c, i) => ({ref: String(i + 1), code: c.code, desc: c.desc, warn: !!c.flag, extra: ['', '1']})));

    // Open gaps and coder notes
    const fix = (a.alerts || []).filter(x => x.sev === 'fix'), tips = (a.alerts || []).filter(x => x.sev !== 'fix');
    if (fix.length){
      const gapLines = x => wrap('Query: ' + (x.query || x.detail || ''), 'F1', 9.5, W - 2 * M - 28);
      heading('Open documentation gaps: do not bill yet', 30 + gapLines(fix[0]).length * 12);
      fix.forEach(x => {
        const lines = gapLines(x);
        ensure(30 + lines.length * 12); y -= 8;
        const h = 22 + lines.length * 12;
        rect(M, y - h, W - 2 * M, h, C.warnSoft); rect(M, y - h, 4, h, C.warn);
        text(M + 14, y - 15, x.title, 'F2', 10.5, C.warn);
        lines.forEach((l, i) => text(M + 14, y - 29 - i * 12, l, 'F1', 9.5));
        y -= h;
      });
    }
    if (tips.length){
      const tipLines = x => wrap(`${x.title}. ${x.detail || ''}`, 'F1', 9.5, W - 2 * M - 14);
      heading('Coder notes', 10 + tipLines(tips[0]).length * 12);
      tips.forEach(x => {
        const lines = tipLines(x);
        ensure(8 + lines.length * 12); y -= 6;
        text(M, y - 9, '•', 'F2', 10, C.green);
        lines.forEach((l, i) => text(M + 14, y - 9 - i * 12, l, 'F1', 9.5));
        y -= 6 + lines.length * 12;
      });
    }

    // Sign-off
    ensure(50); y -= 38;
    hline(M, M + 260, y, C.ink); hline(M + 300, W - M, y, C.ink);
    text(M, y - 13, 'Certified coder signature', 'F1', 8.5, C.muted); text(M + 300, y - 13, 'Date reviewed', 'F1', 8.5, C.muted);

    // Footer on every page
    pages.forEach((p, i) => {
      ops = p;
      hline(M, W - M, 40);
      text(M, 26, 'Suggestions only. A certified coder reviews and signs off before any claim is sent.', 'F1', 8, C.muted);
      right(W - M, 26, `Page ${i + 1} of ${pages.length}`, 'F1', 8, C.muted);
    });
    return build(pages, `Superbill - ${visit.label || 'Visit'}`);
  }

  // Assemble the PDF file: objects, cross-reference table and trailer.
  function build(pages, title){
    const objs = [];
    const add = s => { objs.push(s); return objs.length; };
    const catalog = add(''), pagesId = add('');
    const fonts = [add('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>'),
                   add('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>'),
                   add('<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>')];
    const res = `<< /Font << /F1 ${fonts[0]} 0 R /F2 ${fonts[1]} 0 R /F3 ${fonts[2]} 0 R >> >>`;
    const kids = pages.map(ops => {
      const body = ops.join('\n');
      const content = add(`<< /Length ${body.length} >>\nstream\n${body}\nendstream`);
      return add(`<< /Type /Page /Parent ${pagesId} 0 R /MediaBox [0 0 ${W} ${H}] /Resources ${res} /Contents ${content} 0 R >>`);
    });
    objs[catalog - 1] = `<< /Type /Catalog /Pages ${pagesId} 0 R >>`;
    objs[pagesId - 1] = `<< /Type /Pages /Kids [${kids.map(k => k + ' 0 R').join(' ')}] /Count ${kids.length} >>`;
    const info = add(`<< /Title (${esc(title)}) /Producer (Superbill Assist) >>`);
    let out = '%PDF-1.4\n%âãÏÓ\n'; const offsets = [];
    objs.forEach((o, i) => { offsets.push(out.length); out += `${i + 1} 0 obj\n${o}\nendobj\n`; });
    const xref = out.length;
    out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n` + offsets.map(o => String(o).padStart(10, '0') + ' 00000 n \n').join('');
    out += `trailer\n<< /Size ${objs.length + 1} /Root ${catalog} 0 R /Info ${info} 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
    const bytes = new Uint8Array(out.length);
    for (let i = 0; i < out.length; i++) bytes[i] = out.charCodeAt(i) & 255;   // every character is one byte
    return bytes;
  }

  root.superbillPdf = superbillPdf;
  if (typeof module !== 'undefined') module.exports = {superbillPdf, width, wrap};
})(typeof window !== 'undefined' ? window : globalThis);
