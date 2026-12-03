/* Superbill Assist coding engine, in the browser.
 *
 * The same rules as superbill/engine.py, so the online demo needs no server: visit notes are
 * analyzed on the visitor's own device and never sent anywhere. tests/test_static_engine.py
 * checks that this file and the Python engine give identical results.
 */
(function () {
  'use strict';
  const ALERT_IDS = {
    '"Uncontrolled" diabetes needs a provider query': 'dm-uncontrolled',
    'BMI recorded without a weight diagnosis': 'bmi-alone',
    'Strep test result is missing': 'strep-result',
    'Sciatica needs a side': 'sciatica-side',
    'Ankle sprain needs a side': 'ankle-side',
    'X-ray views are missing': 'xray-views',
    'Laceration length is missing': 'lac-length',
    'Bill the visit only if it was separate from the repair': 'mod-25',
    'Consider add-on G2211 for Medicare patients': 'g2211',
    'No billable diagnosis found': 'no-dx'
  };

  function analyze(raw){
    const low = raw.toLowerCase();
    const codes = [], alerts = [];
    const has = re => re.test(raw);
    // First match not negated within its own clause ("no cough", "denies chest pain").
    function hit(re){
      const g = new RegExp(re.source, 'gi'); let m;
      while ((m = g.exec(raw))){
        const clause = raw.slice(Math.max(0, m.index - 40), m.index).toLowerCase().split(/[.;\n]/).pop();
        if (!/\b(no|denies|denied|without|negative for)\b/.test(clause)) return {i:m.index, len:m[0].length};
        if (m[0].length === 0) g.lastIndex++;
      }
      return null;
    }
    function evidence(h){
      if (!h) return null;
      let s = raw.lastIndexOf('\n', h.i) + 1, e = raw.indexOf('\n', h.i);
      if (e < 0) e = raw.length;
      const ps = raw.lastIndexOf('. ', h.i); if (ps + 2 > s && ps >= 0) s = ps + 2;
      const pe = raw.indexOf('. ', h.i + h.len); if (pe >= 0 && pe < e) e = pe + 1;
      let a = raw.slice(s, h.i), b = raw.slice(h.i, h.i + h.len), c = raw.slice(h.i + h.len, e);
      if (a.length > 70) a = '…' + a.slice(-70);
      if (c.length > 90) c = c.slice(0, 90) + '…';
      return {before: a, match: b, after: c};
    }
    const add = (type, code, desc, h, kind, flag) => codes.push({type, code, desc, evidence: evidence(h), kind: kind || null, flag: flag || null});

    // ---- Diagnoses ----
    const dm = hit(/type (2|ii) diabetes|\bt2dm\b|\bdm2\b/);
    if (dm){
      const hyper = hit(/hyperglycemi|poorly controlled|out of control/);
      const unc = hit(/uncontrolled/);
      if (hyper) add('dx','E11.65','Type 2 diabetes mellitus with hyperglycemia', hyper, 'chronic');
      else if (unc){
        add('dx','E11.9','Type 2 diabetes mellitus without complications', dm, 'chronic', 'query');
        alerts.push({sev:'fix', t:'"Uncontrolled" diabetes needs a provider query', d:'ICD-10 guidelines treat "uncontrolled" as ambiguous. Ask the provider to document hyperglycemia or hypoglycemia so the right E11.6- code can be used.',
          q:'The note documents type 2 diabetes as "uncontrolled." Please clarify: is the patient hyperglycemic, hypoglycemic, or neither? Please update the note.',
          ans:'Hyperglycemia', patch: r => r.replace(/uncontrolled( per patient)?/i, 'poorly controlled with hyperglycemia')});
      } else add('dx','E11.9','Type 2 diabetes mellitus without complications', dm, 'chronic');
      const ins = hit(/insulin|glargine|lispro|aspart|detemir|degludec/);
      if (ins) add('dx','Z79.4','Long term (current) use of insulin', ins, 'status');
      const oral = hit(/metformin|glipizide|glimepiride|glyburide|pioglitazone|sitagliptin/);
      if (oral) add('dx','Z79.84','Long term (current) use of oral hypoglycemic drugs', oral, 'status');
    }
    const htn = hit(/hypertension|\bhtn\b/);
    if (htn) add('dx','I10','Essential (primary) hypertension', htn, 'chronic');
    const hld = hit(/hyperlipidemia|\bhld\b|high cholesterol|dyslipidemia/);
    if (hld) add('dx','E78.5','Hyperlipidemia, unspecified', hld, 'chronic');
    const ob = hit(/obesity|\bobese\b/);
    if (ob) add('dx','E66.9','Obesity, unspecified', ob, 'chronic');
    const bmiM = /bmi\s*(?:of\s*)?(\d{2}(?:\.\d+)?)/i.exec(raw);
    if (bmiM){
      const v = parseFloat(bmiM[1]); let z = null;
      if (v < 20) z = 'Z68.1'; else if (v < 40) z = 'Z68.' + Math.floor(v);
      else if (v < 45) z = 'Z68.41'; else if (v < 50) z = 'Z68.42'; else if (v < 60) z = 'Z68.43'; else if (v < 70) z = 'Z68.44'; else z = 'Z68.45';
      const overweight = hit(/overweight/);
      if (ob || overweight) add('dx', z, 'Body mass index ' + v + ', adult', {i:bmiM.index, len:bmiM[0].length}, 'status');
      else alerts.push({sev:'tip', t:'BMI recorded without a weight diagnosis', d:'A Z68 BMI code can only be reported alongside a provider-documented condition such as obesity or overweight.'});
    }
    const gerd = hit(/\bgerd\b|reflux/);
    if (gerd) add('dx','K21.9','Gastro-esophageal reflux disease without esophagitis', gerd, 'chronic');
    const thy = hit(/hypothyroid/);
    if (thy) add('dx','E03.9','Hypothyroidism, unspecified', thy, 'chronic');
    const gad = hit(/generalized anxiety|\bgad\b/), anx = hit(/anxiety/);
    if (gad) add('dx','F41.1','Generalized anxiety disorder', gad, 'chronic');
    else if (anx) add('dx','F41.9','Anxiety disorder, unspecified', anx, 'chronic');
    const dep = hit(/depression|depressive/);
    if (dep) add('dx','F32.A','Depression, unspecified', dep, 'chronic');
    const ast = hit(/asthma/);
    if (ast) add('dx','J45.909','Unspecified asthma, uncomplicated', ast, 'chronic');

    const phar = hit(/sore throat|pharyngitis/);
    const strepTest = hit(/rapid strep|strep test|rapid antigen/);
    if (phar){
      const pos = hit(/(rapid strep|strep test)[^.\n]*\bpositive\b|strep pharyngitis|streptococcal/);
      const neg = /(rapid strep|strep test)[^.\n]*\bnegative\b/i.test(raw);
      if (pos) add('dx','J02.0','Streptococcal pharyngitis', pos, 'acute');
      else if (neg) add('dx','J02.9','Acute pharyngitis, unspecified', phar, 'acute');
      else if (strepTest){
        add('dx','J02.9','Acute pharyngitis, unspecified', phar, 'acute', 'check');
        alerts.push({sev:'fix', t:'Strep test result is missing', d:'The note says a rapid strep was done but not the result. A positive result supports J02.0 instead of J02.9.',
          q:'A rapid strep test was performed. Please document the result (positive or negative) in the note.'});
      } else add('dx','J02.9','Acute pharyngitis, unspecified', phar, 'acute');
    }
    const uri = hit(/upper respiratory infection|\buri\b|common cold/);
    if (uri) add('dx','J06.9','Acute upper respiratory infection, unspecified', uri, 'acute');
    const uti = hit(/urinary tract infection|\buti\b/);
    if (uti) add('dx','N39.0','Urinary tract infection, site not specified', uti, 'acute');
    const cough = hit(/cough/);
    if (cough && !uri && !phar) add('dx','R05.9','Cough, unspecified', cough, 'acute');

    const lbp = hit(/low back pain|lumbago|\blbp\b/), sci = hit(/sciatica/);
    if (lbp && sci){
      const sent = raw.slice(Math.max(0, sci.i - 80), sci.i + 80).toLowerCase();
      if (/\bright\b/.test(sent)) add('dx','M54.41','Lumbago with sciatica, right side', sci, 'acute');
      else if (/\bleft\b/.test(sent)) add('dx','M54.42','Lumbago with sciatica, left side', sci, 'acute');
      else {
        add('dx','M54.4-','Lumbago with sciatica, side not documented', sci, 'acute', 'incomplete');
        alerts.push({sev:'fix', t:'Sciatica needs a side', d:'M54.4- requires laterality. Ask the provider to document right or left leg (M54.41 or M54.42).',
          q:'Low back pain with sciatica is documented without a side. Which leg is affected: right, left, or both? Please update the note.',
          ans:'Left leg', patch: r => r.replace(/down the leg/i, 'down the left leg')});
      }
    } else if (lbp) add('dx','M54.50','Low back pain, unspecified', lbp, 'acute');

    const side = h => { const w = raw.slice(Math.max(0, h.i - 60), h.i + 60).toLowerCase(); return /\bright\b/.test(w) ? 'R' : /\bleft\b/.test(w) ? 'L' : null; };
    const sprain = hit(/ankle sprain|sprained (his |her |their |the )?(right |left )?ankle/);
    if (sprain){
      const sd = side(sprain);
      if (sd === 'R') add('dx','S93.401A','Sprain of unspecified ligament of right ankle, initial encounter', sprain, 'acute');
      else if (sd === 'L') add('dx','S93.402A','Sprain of unspecified ligament of left ankle, initial encounter', sprain, 'acute');
      else {
        add('dx','S93.409A','Sprain of unspecified ligament of unspecified ankle, initial encounter', sprain, 'acute', 'check');
        alerts.push({sev:'fix', t:'Ankle sprain needs a side', d:'Payers often deny unspecified laterality. Ask the provider to document right or left ankle.',
          q:'The ankle sprain is documented without a side. Is it the right or left ankle? Please update the note.'});
      }
    }
    const lac = hit(/laceration/);
    const lacHand = lac && /\b(hand|palm)\b/i.test(raw.slice(Math.max(0, lac.i - 60), lac.i + 80));
    if (lacHand){
      const sd = side(lac);
      if (sd === 'R') add('dx','S61.411A','Laceration without foreign body of right hand, initial encounter', lac, 'acute');
      else if (sd === 'L') add('dx','S61.412A','Laceration without foreign body of left hand, initial encounter', lac, 'acute');
      else add('dx','S61.419A','Laceration without foreign body of unspecified hand, initial encounter', lac, 'acute', 'check');
    }


    // ---- Procedures ----
    const a1cPoc = hit(/(a1c|hemoglobin a1c)[^.\n]*(in office|point[- ]of[- ]care|\bpoc\b)|(\bpoc\b|point[- ]of[- ]care)[^.\n]*a1c/);
    if (a1cPoc) add('cpt','83036','Hemoglobin A1c, in-office', a1cPoc);
    if (strepTest && /(in office|performed|today)/i.test(raw.slice(strepTest.i, strepTest.i + 60))) add('cpt','87880','Rapid strep antigen test (Group A), direct optical', strepTest);
    const veni = hit(/venipuncture|blood draw|labs drawn|drawn today/);
    if (veni) add('cpt','36415','Routine venipuncture', veni);
    const ecg = hit(/\b(ecg|ekg)\b[^.\n]*(performed|obtained|in office|today)/);
    if (ecg) add('cpt','93000','Electrocardiogram with interpretation and report', ecg);
    const ua = hit(/(urine dip|dipstick|urinalysis)[^.\n]*(in office|performed|today)/);
    if (ua) add('cpt','81002','Urinalysis, non-automated, without microscopy', ua);
    const xr = hit(/x-?ray[^.\n]*ankle|ankle[^.\n]*x-?ray/);
    if (xr){
      const seg = raw.slice(xr.i, xr.i + 80);
      if (/\b(3|three)\s*views\b/i.test(seg)) add('cpt','73610','X-ray of ankle, complete, minimum of 3 views', xr);
      else if (/\b(2|two)\s*views\b/i.test(seg)) add('cpt','73600','X-ray of ankle, 2 views', xr);
      else {
        add('cpt','7360-','X-ray of ankle, number of views not documented', xr, null, 'incomplete');
        alerts.push({sev:'fix', t:'X-ray views are missing', d:'73600 (2 views) and 73610 (3+ views) pay differently. Document how many views were taken.',
          q:'An ankle x-ray is documented without the number of views. How many views were taken?'});
      }
    }
    const repair = hit(/simple repair|sutured|sutures|stitches/);
    let minorProc = false;
    if (lac && repair){
      minorProc = true;
      const cm = /(\d+(?:\.\d+)?)\s*cm\b/i.exec(raw);
      if (cm){
        const v = parseFloat(cm[1]);
        const c = v <= 2.5 ? ['12001','2.5 cm or less'] : v <= 7.5 ? ['12002','2.6 to 7.5 cm'] : v <= 12.5 ? ['12004','7.6 to 12.5 cm'] : null;
        if (c) add('cpt', c[0], 'Simple repair of wound, extremities incl. hands, ' + c[1], {i:cm.index, len:cm[0].length});
      } else {
        add('cpt','1200-','Simple wound repair, length not documented', repair, null, 'incomplete');
        alerts.push({sev:'fix', t:'Laceration length is missing', d:'Repair codes (12001-12007) are chosen by total length in centimeters. Without it the repair can\'t be billed.',
          q:'The hand laceration repair is documented without a length. Please add the total length repaired, in centimeters.',
          ans:'2.0 cm', patch: r => r.replace(/closed with simple repair/i, 'closed with simple repair, length 2.0 cm')});
      }
    }
    const tdap = hit(/\btdap\b[^.\n]*(given|administered|today)/);
    if (tdap){
      add('cpt','90715','Tdap vaccine, 7 years or older, intramuscular', tdap);
      add('cpt','90471','Immunization administration, first vaccine', tdap);
      add('dx','Z23','Encounter for immunization', tdap, 'status');
    }

    // ---- MDM (2021+ office E/M, simplified: 2 of 3 elements) ----
    const dx = codes.filter(c => c.type === 'dx');
    const chronic = dx.filter(c => c.kind === 'chronic').length;
    const acute = dx.filter(c => c.kind === 'acute').length;
    const exac = chronic > 0 && has(/not at goal|worsen|uncontrolled|poorly controlled|exacerbat|progress|up from/i);
    let pLvl = 1, pWhy = 'One minor problem';
    if (exac){ pLvl = 3; pWhy = 'Chronic illness with exacerbation or not at goal'; }
    else if (chronic >= 2){ pLvl = 3; pWhy = chronic + ' stable chronic illnesses'; }
    else if (chronic === 1){ pLvl = 2; pWhy = '1 stable chronic illness'; }
    else if (acute >= 1){ pLvl = 2; pWhy = 'Acute, uncomplicated illness'; }
    if (dx.length === 0){ pLvl = 1; pWhy = 'No problem identified'; }

    const tests = [/a1c/, /\bbmp\b|basic metabolic/, /\bcmp\b|comprehensive metabolic/, /lipid panel/, /\bcbc\b/, /\btsh\b/, /urinalysis|urine dip|\bua\b/, /rapid strep|strep test/, /x-?ray|\bmri\b|\bct scan\b/];
    if (!ecg) tests.push(/\b(ecg|ekg)\b/);
    let n = tests.filter(re => hit(re)).length;
    if (has(/independent historian|outside records|records from/i)) n++;
    const dLvl = n >= 3 ? 3 : n === 2 ? 2 : 1;
    const dWhy = n === 0 ? 'No tests ordered or reviewed' : n + (n === 1 ? ' test' : ' tests') + ' ordered or reviewed';

    const rx = has(/\b(start|started|starting|increase|increased|decrease|decreased|titrate|adjust|adjusted|prescribe|prescribed|refill|continue|continued)\b[^.\n]*(\d+\s*(mg|units|mcg)|insulin|metformin|lisinopril|amoxicillin)/i);
    const otc = has(/\b(otc|over the counter|ibuprofen|acetaminophen)\b/i);
    const rLvl = rx ? 3 : otc ? 2 : 1;
    const rWhy = rx ? 'Prescription drug management' : otc ? 'Over-the-counter drugs' : 'Minimal risk';

    const mdm = [pLvl, dLvl, rLvl].sort((a,b) => b - a)[1];
    const isNew = has(/new patient/i);
    const EM = isNew ? [null,'99202','99203','99204','99205'] : [null,'99212','99213','99214','99215'];
    const mdmCode = EM[mdm];
    let timeCode = null, mins = null;
    const tm = /total time[^\d]{0,40}(\d+)\s*min/i.exec(raw);
    if (tm){
      mins = +tm[1];
      const th = isNew ? [[60,4],[45,3],[30,2],[15,1]] : [[40,4],[30,3],[20,2],[10,1]];
      const f = th.find(([m]) => mins >= m); if (f) timeCode = EM[f[1]];
    }
    let em = mdmCode, basis = 'Based on medical decision-making (' + ['', 'straightforward', 'low', 'moderate', 'high'][mdm] + ').';
    if (timeCode){
      if (timeCode > mdmCode){ em = timeCode; basis = 'Based on ' + mins + ' minutes total time, which beats MDM (' + mdmCode + ').'; }
      else basis += ' Time (' + mins + ' min) supports only ' + timeCode + ', so MDM is used.';
    }
    if (minorProc) alerts.push({sev:'tip', t:'Bill the visit only if it was separate from the repair', d:'The decision to repair is included in the repair code. Bill the office visit with modifier 25 only if a separate problem was also evaluated and documented.'});
    if (!isNew && chronic > 0) alerts.push({sev:'tip', t:'Consider add-on G2211 for Medicare patients', d:'If you are the continuing focal point for this patient\'s ongoing care, Medicare allows the visit-complexity add-on G2211 with the office visit.'});
    if (!dx.length) alerts.push({sev:'fix', t:'No billable diagnosis found', d:'Every claim needs at least one diagnosis code. Document the assessment for this visit.'});

    return {codes, alerts, em, isNew, basis, minorProc, m:[
      {lbl:'Problems', lvl:pLvl, why:pWhy}, {lbl:'Data', lvl:dLvl, why:dWhy}, {lbl:'Risk', lvl:rLvl, why:rWhy}]};
  }

  function toDict(r) {
    return {
      codes: r.codes,
      alerts: r.alerts.map(a => ({id: ALERT_IDS[a.t], sev: a.sev, title: a.t, detail: a.d, query: a.q || null,
                                  answer: a.ans || null, can_apply: !!a.patch})),
      em: r.em, is_new: r.isNew, basis: r.basis, minor_procedure: r.minorProc,
      mdm: r.m.map(x => ({label: x.lbl, level: x.lvl, why: x.why})),
      ready_for_coder: !r.alerts.some(a => a.sev === 'fix')
    };
  }

  function applyAnswer(note, id) {
    const a = analyze(note).alerts.find(x => ALERT_IDS[x.t] === id);
    if (!a) throw new Error('No open alert ' + id + ' for this note.');
    if (!a.patch) throw new Error('Alert ' + id + ' has no sample answer; the provider must edit the note.');
    return a.patch(note);
  }

  function superbillText(note, label) {
    const r = toDict(analyze(note)), row = c => '  ' + c.code.padEnd(9) + ' ' + c.desc;
    let lines = ['SUPERBILL · ' + label, '', 'Office visit: ' + r.em, '  ' + r.basis, '', 'Diagnoses (ICD-10-CM):'];
    lines = lines.concat(r.codes.filter(c => c.type === 'dx').map(row), ['', 'Procedures (CPT):']);
    const cpt = r.codes.filter(c => c.type === 'cpt').map(row);
    lines = lines.concat(cpt.length ? cpt : ['  none']);
    if (!r.ready_for_coder) lines = lines.concat(['', 'NOT READY: open documentation gaps:'], r.alerts.filter(a => a.sev === 'fix').map(a => '  - ' + a.title));
    return lines.concat(['', 'Suggestions only. A certified coder reviews and signs off.']).join('\n');
  }

  const SAMPLES = {"notes": {"dm": "Established patient, 58 y/o, here for follow-up of type 2 diabetes and hypertension.\nReports home sugars running 180-220. A1c today in office 8.9%, up from 7.6% in spring. Diabetes poorly controlled with hyperglycemia.\nBP 146/92, hypertension not at goal.\nCurrent meds: metformin 1000 mg BID, lisinopril 10 mg daily.\nBMI 32.4. Obesity discussed, diet and walking plan reviewed.\nPlan: start insulin glargine 10 units nightly. Increase lisinopril to 20 mg daily.\nBMP and lipid panel ordered, labs drawn today by venipuncture.\nFollow up in 3 months.", "strep": "New patient, 24 y/o, 3 days of sore throat and fever to 101.2. No cough.\nExam: tonsillar exudate, tender anterior nodes.\nRapid strep performed in office: positive.\nAssessment: strep pharyngitis.\nPrescribed amoxicillin 500 mg BID x 10 days. Return if not improving in 48 hours.", "back": "Established patient, 45 y/o, low back pain for 2 weeks after lifting boxes. Pain with sciatica down the leg.\nAlso has type 2 diabetes, uncontrolled per patient.\nContinue metformin 500 mg BID.\nRecommend ibuprofen OTC, heat, and PT referral.\nTotal time spent on the date of the encounter: 25 minutes.", "ankle": "New patient, 31 y/o, rolled right ankle playing basketball today.\nExam: swelling and tenderness over the lateral malleolus. Able to bear weight with pain.\nX-ray of right ankle, 3 views, done in office: no fracture.\nAssessment: right ankle sprain.\nPlan: rest, ice, ACE wrap, elevation. Ibuprofen OTC as needed. Follow up if not improving in 1 week.", "lac": "Established patient, 27 y/o, cut right hand on a kitchen knife 1 hour ago.\nExam: laceration on the palm of the right hand, no foreign body, tendons intact, sensation normal.\nWound irrigated and closed with simple repair, 4 sutures.\nLast tetanus shot over 10 years ago. Tdap given today.\nAssessment: laceration of right hand.\nPlan: keep dry 24 hours, suture removal in 10 days."}, "visits": {"strep": {"niche": "uc", "time": "8:40", "pt": "A.L., 24", "ttl": "Sore throat", "lines": [["dr", "Hi, I'm Dr. Patel. Welcome, this is your first visit with us. What brings you in?"], ["pt", "My throat has been killing me for three days, and I had a fever of 101.2 last night."], ["dr", "Any cough?"], ["pt", "No, no cough."], ["dr", "I see white patches on your tonsils, and the nodes in your neck are tender. Let's do a rapid strep in the office."], ["dr", "Your rapid strep came back positive, so this is strep pharyngitis."], ["dr", "I'm prescribing amoxicillin 500 milligrams twice a day for 10 days. Come back if you're not better in 48 hours."]]}, "ankle": {"niche": "uc", "time": "9:25", "pt": "D.K., 31", "ttl": "Ankle injury", "lines": [["dr", "Welcome in. What happened?"], ["pt", "I rolled my right ankle playing basketball this morning. It swelled up right away."], ["dr", "There's swelling and tenderness over the outside of the ankle bone. You can bear weight, but it hurts."], ["dr", "Let's get an x-ray of the right ankle, three views, here in the office."], ["dr", "Good news: no fracture. This is a right ankle sprain."], ["dr", "Rest, ice, an ACE wrap and elevation. Ibuprofen over the counter as needed. Come back if it's not better in a week."]]}, "lac": {"niche": "uc", "time": "10:10", "pt": "S.R., 27", "ttl": "Hand laceration", "lines": [["pt", "I cut my hand on a kitchen knife about an hour ago."], ["dr", "Let's take a look. It's a cut across the palm of your right hand. Nothing stuck in it, tendons work, and feeling is normal."], ["dr", "I'll clean it out and close it with a simple repair. That'll be four stitches."], ["pt", "I don't think I've had a tetanus shot in over ten years."], ["dr", "Then we'll give you a Tdap today."], ["dr", "Keep it dry for 24 hours, and we'll take the stitches out in 10 days."]]}, "dm": {"niche": "pc", "time": "8:30", "pt": "R.M., 58", "ttl": "Diabetes follow-up", "lines": [["dr", "Hi, good to see you again. We're here to follow up on your diabetes and blood pressure. How have your sugars been?"], ["pt", "Not great. My home readings have been running 180 to 220 most mornings."], ["dr", "I ran your A1c today in office and it's 8.9%, up from 7.6% in the spring. So your diabetes is poorly controlled with hyperglycemia right now."], ["pt", "I've been taking the metformin, 1000 milligrams twice a day."], ["dr", "Your blood pressure today is 146 over 92, so your hypertension is not at goal on lisinopril 10 milligrams."], ["dr", "Your BMI is 32.4, which is in the obesity range. Let's keep working on the diet and walking plan."], ["dr", "We'll start insulin glargine, 10 units every night, and increase your lisinopril to 20 milligrams daily."], ["dr", "I'm also ordering a BMP and a lipid panel. We'll draw those labs today."], ["dr", "Let's see you again in three months."]]}, "back": {"niche": "pc", "time": "9:15", "pt": "J.T., 45", "ttl": "Back pain", "lines": [["dr", "What's going on with your back?"], ["pt", "I hurt my lower back lifting boxes about two weeks ago, and now the pain shoots down my leg."], ["dr", "That sounds like sciatica along with the low back pain. How's the diabetes going?"], ["pt", "Honestly, it's pretty uncontrolled. I'm still on the metformin, 500 twice a day."], ["dr", "Let's continue the metformin. For your back, take ibuprofen over the counter, use heat, and I'll send a PT referral."], ["dr", "I spent 25 minutes total on your visit today."]]}}};

  function visits() {
    const v = SAMPLES.visits;
    return Object.keys(v).map(k => ({id: k, title: v[k].ttl, time: v[k].time, patient: v[k].pt,
      setting: v[k].niche === 'uc' ? 'Urgent care' : 'Primary care', transcript: v[k].lines, note: SAMPLES.notes[k]}));
  }

  // Same routes and answers as the Flask API, answered locally.
  async function localApi(url, body) {
    const json = (o, status = 200) => new Response(JSON.stringify(o), {status, headers: {'Content-Type': 'application/json'}});
    try {
      if (url === '/api/visits') return json(visits());
      const note = body && body.note;
      if (typeof note !== 'string' || !note.trim()) return json({error: "Send a non-empty 'note' string."}, 400);
      if (note.length > 20000) return json({error: 'Notes are limited to 20,000 characters.'}, 413);
      if (url === '/api/analyze') return json(toDict(analyze(note)));
      if (url === '/api/answer') { const fixed = applyAnswer(note, String(body.alert_id)); return json({note: fixed, analysis: toDict(analyze(fixed))}); }
      if (url === '/api/superbill') return new Response(superbillText(note, String(body.label || 'Visit').replace(/[^\w .,:-]/g, '').slice(0, 60)), {headers: {'Content-Type': 'text/plain'}});
      return json({error: 'Not found'}, 404);
    } catch (e) { return json({error: e.message}, 400); }
  }

  const api = {analyze: n => toDict(analyze(n)), applyAnswer, superbillText, visits, localApi};
  if (typeof window !== 'undefined') { window.superbillEngine = api; window.superbillLocalApi = localApi; }
  if (typeof module !== 'undefined') module.exports = api;
})();
