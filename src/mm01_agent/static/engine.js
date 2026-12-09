/*
 * Browser-only PoC engine. Mirrors the Python offline flow (offline.py) and
 * the agent's gates (agent.py): validation from the shared matrix data,
 * duplicate check against the demo SAP, confirmation before create, and
 * honest M1-M5 milestones. Used when the page is opened without the Python
 * server (e.g. from a hosted link). No network calls.
 */
(function (root) {
  "use strict";

  const TR_FOLD = { "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
                    "Ç": "c", "Ğ": "g", "İ": "i", "Ö": "o", "Ş": "s", "Ü": "u" };
  function fold(s) {
    return s.replace(/[çğıöşüÇĞİÖŞÜ]/g, (c) => TR_FOLD[c]).normalize("NFKD")
      .replace(/[̀-ͯ]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  }

  // Ratcliff/Obershelp ratio, like Python's difflib.SequenceMatcher.ratio().
  function matches(a, b) {
    if (!a.length || !b.length) return 0;
    let best = 0, ai = 0, bi = 0;
    for (let i = 0; i < a.length; i++) {
      for (let j = 0; j < b.length; j++) {
        let k = 0;
        while (i + k < a.length && j + k < b.length && a[i + k] === b[j + k]) k++;
        if (k > best) { best = k; ai = i; bi = j; }
      }
    }
    if (!best) return 0;
    return best + matches(a.slice(0, ai), b.slice(0, bi)) +
      matches(a.slice(ai + best), b.slice(bi + best));
  }
  function similarity(a, b) {
    a = fold(a); b = fold(b);
    return a.length + b.length ? (2 * matches(a, b)) / (a.length + b.length) : 1;
  }

  const TR_CHARS = /[çğıöşüÇĞİÖŞÜ]/;
  const TR_WORDS = new Set(["ve", "bir", "bu", "için", "icin", "malzeme", "oluştur", "olustur",
    "istiyorum", "yeni", "evet", "hayır", "hayir", "mal", "grubu", "lütfen", "merhaba"]);
  const EN_WORDS = new Set(["the", "and", "a", "an", "i", "want", "to", "create", "new", "please",
    "is", "it", "yes", "no", "material", "group", "type", "with", "for", "of", "use"]);
  function detectLanguage(text) {
    if (TR_CHARS.test(text)) return "TR";
    const words = new Set((text.toLowerCase().match(/\w+/g) || []));
    let tr = 0, en = 0;
    words.forEach((w) => { if (TR_WORDS.has(w)) tr++; if (EN_WORDS.has(w)) en++; });
    return tr > en ? "TR" : en > tr ? "EN" : null;
  }

  function eanError(v) {
    if (!/^\d+$/.test(v) || ![8, 12, 13, 14].includes(v.length)) return "EAN/GTIN must be 8, 12, 13 or 14 digits.";
    const d = v.split("").map(Number);
    const check = d.pop();
    let total = 0;
    d.reverse().forEach((x, i) => { total += x * (i % 2 === 0 ? 3 : 1); });
    return (10 - (total % 10)) % 10 === check ? null : "EAN/GTIN check digit is wrong.";
  }

  function makeValidator(rule) {
    switch (rule.kind) {
      case "regex": { const re = new RegExp("^(?:" + rule.pattern + ")$");
        return (v) => (re.test(v) ? null : rule.message); }
      case "enum": return (v) => (rule.values.includes(v) ? null : rule.message);
      case "decimal": return (v) => {
        const s = v.replace(",", ".");
        if (!/^-?\d+(\.\d+)?$/.test(s)) return "Must be a number (decimal allowed).";
        return Number(s) < 0 ? "Must not be negative." : null; };
      case "int": return (v) => (/^\d+$/.test(v) ? null : "Must be a whole number of days.");
      case "ean": return eanError;
      case "description": { const re = new RegExp("^(?:" + rule.pattern + ")$");
        return (v) => {
          if (!v) return "Description must not be empty.";
          if (v.length > 40) return `Description is ${v.length} characters; SAP allows at most 40.`;
          return re.test(v) ? null : "Description may only contain letters, digits, spaces and hyphens."; }; }
      default: throw new Error("unknown rule " + rule.kind);
    }
  }

  const TEXTS = {
    welcome: { TR: "Merhaba! Yeni malzeme kaydı için birkaç soru soracağım.",
               EN: "Hello! I'll ask a few questions to create the new material." },
    ask: { TR: "{label} nedir? ({hint})", EN: "What is the {label}? ({hint})" },
    ask_typical: { TR: "{label} nedir? ({hint}) Bu tür için tipik değer: {typical}",
                   EN: "What is the {label}? ({hint}) Typical for this type: {typical}" },
    invalid: { TR: "Bu değer geçersiz: {error}", EN: "That value is not valid: {error}" },
    no_dups: { TR: "Mevcut malzemeler arasında benzer kayıt bulunamadı. Yeni malzeme oluşturma adımına geçiyoruz.",
               EN: "No similar materials found. Let's continue with the new material." },
    dups: { TR: "Mevcut malzemeler arasında aşağıdaki benzer kayıtlar bulundu:",
            EN: "The following similar materials were found in the system:" },
    dup_line: { TR: "{i}. Malzeme No: {material_number} | Açıklama: {description} | Tür: {material_type} | Mal Grubu: {material_group} | Neden: {match_reason}",
                EN: "{i}. Material No: {material_number} | Description: {description} | Type: {material_type} | Group: {material_group} | Reason: {match_reason}" },
    dup_question: { TR: "Birini kullanmak için numarasını yazın, yeni kayıt için 'yeni', vazgeçmek için 'iptal' yazın.",
                    EN: "Type a number to use that material, 'new' to create a new one, or 'cancel'." },
    use_existing: { TR: "{number} numaralı mevcut malzemeyi seçtiniz. İşleminizi bu malzeme ile sürdürebilirsiniz.",
                    EN: "You selected existing material {number}. You can continue with this material." },
    cancelled: { TR: "Tamam, işlem iptal edildi.", EN: "OK, the process was cancelled." },
    ask_optional: { TR: "Ek bilgiler (ağırlık, EAN, satış verileri vb.) girmek ister misiniz? (evet/hayır)",
                    EN: "Would you like to add optional fields (weight, EAN, sales data, etc.)? (yes/no)" },
    optional_field: { TR: "{label} ({hint}). Boş geçmek için '-' yazın.", EN: "{label} ({hint}). Type '-' to skip." },
    created: { TR: "Malzeme SAP'ta oluşturuldu. Malzeme numarası: {number}",
               EN: "The material was created in SAP. Material number: {number}" },
    declined: { TR: "Hiçbir şey kaydedilmedi. Değiştirmek istediğiniz alanın anahtarını yazın ({keys}).",
                EN: "Nothing was saved. Type the key of the field to change ({keys})." },
    unknown_key: { TR: "Bu alan anahtarını tanımıyorum.", EN: "I don't know that field key." },
    create_error: { TR: "Malzeme oluşturulamadı: {error}\nBir alanı düzeltmek için alan anahtarını yazın.",
                    EN: "The material could not be created: {error}\nType the key of a field to fix." },
    done: { TR: "Bu oturum tamamlandı. Yeni bir malzeme için 'Yeni oturum'a tıklayın.",
            EN: "This session is complete. Click 'New session' for another material." },
    block_errors: { TR: "Girdiğiniz bilgilerde {n} hata var:", EN: "There are {n} problems in what you entered:" },
    empty_value: { TR: "zorunlu alan boş", EN: "required field is empty" },
    ignored: { TR: "Not: '{label}' malzeme ana verisinde değil, satın alma siparişinde tutulur. Bu alan kaydedilmedi.",
               EN: "Note: '{label}' belongs to the purchase order, not the material master, so it was not stored." },
    not_for_type: { TR: "Not: '{label}' alanı {type} türü için kullanılmıyor ve çıkarıldı.",
                    EN: "Note: '{label}' is not used for type {type} and was removed." },
    summary_title: { TR: "MALZEME OLUŞTURMA ÖZETİ", EN: "MATERIAL CREATION SUMMARY" },
    type: { TR: "Tür", EN: "Type" },
    duplicates_note: { TR: "Not: Benzer malzemeler bulunmakla birlikte, isteğiniz üzerine yeni kayıt oluşturulacaktır.",
                       EN: "Note: Similar materials exist, but a new record will be created as requested." },
  };
  const MILESTONES = {
    M1: ["material basic info collected", "basic info collection incomplete"],
    M2: ["duplicate check completed", "duplicate check failed or skipped"],
    M3: ["all required fields collected", "field collection incomplete"],
    M4: ["material created in SAP", "material creation failed"],
    M5: ["session completed", "summary not delivered"],
  };
  const YES = new Set(["e", "evet", "y", "yes", "ok", "tamam"]);
  const NEW = new Set(["yeni", "new", "devam", "proceed"]);
  const CANCEL = new Set(["iptal", "cancel", "vazgeç", "vazgec"]);
  const SKIP = new Set(["-", "geç", "gec", "skip", ""]);

  class LocalEngine {
    constructor(data) {
      this.data = data;
      this.validators = {};
      Object.entries(data.fields).forEach(([k, f]) => { this.validators[k] = makeValidator(f.rule); });
      this.products = data.products.map((p) => ({ ...p }));
      this.aliases = new Map();
      Object.entries(data.aliases || {}).forEach(([k, list]) => list.forEach((a) => this.aliases.set(fold(a), k)));
      Object.keys(data.fields).forEach((k) => this.aliases.set(fold(k.replace(/_/g, " ")), k));
      this.nextNumber = 40000001;
      this.reset();
    }

    reset() {
      this.sessionId = Math.random().toString(16).slice(2, 14);
      this.started = Date.now();
      this.language = null;
      this.draft = {};
      this.stage = "start";
      this.queue = [];
      this.current = null;
      this.candidates = [];
      this.events = [];
      this.created = null;
      this.outcome = null;
      this.pendingConfirm = null;
      this.finished = false;
    }

    // ---- milestones ---------------------------------------------------- //
    status(m) {
      for (let i = this.events.length - 1; i >= 0; i--) if (this.events[i].milestone === m) return this.events[i].status;
      return null;
    }
    log(m, status, detail) {
      this.events.push({ milestone: m, status, detail, session_id: this.sessionId, at: Date.now() / 1000 });
      if (typeof console !== "undefined" && console.info)
        console.info(`${m}.${status}: ${MILESTONES[m][status === "achieved" ? 0 : 1]} — ` +
          Object.entries(detail).map(([k, v]) => `${k}=${v}`).join(", "));
    }
    finish() {
      if (this.finished) return;
      this.finished = true;
      const reason = { use_existing: "user_chose_existing_material", cancel: "user_cancelled" }[this.outcome] || "session_ended";
      Object.keys(MILESTONES).forEach((m) => { if (this.status(m) !== "achieved") this.log(m, "missed", { reason }); });
    }

    // ---- helpers ------------------------------------------------------- //
    t(key, kw = {}) {
      return TEXTS[key][this.language || "TR"].replace(/\{(\w+)\}/g, (_, k) => (k in kw ? kw[k] : ""));
    }
    label(key) {
      const f = this.data.fields[key];
      return this.language === "EN" ? f.label_en : f.label_tr;
    }
    normalise(key, raw) {
      const v = String(raw ?? "").trim();
      return this.data.fields[key] && this.data.fields[key].normalise === "upper" ? v.toUpperCase() : v;
    }
    validateDraft(draft) {
      const values = {}, errors = {};
      Object.entries(draft).forEach(([k, raw]) => {
        const v = this.normalise(k, raw);
        if (!v) return;
        const err = this.validators[k] ? this.validators[k](v) : "unknown field";
        if (err) errors[k] = err; else values[k] = v;
      });
      const missingBasic = this.data.basic_fields.filter((k) => !(k in draft));
      const type = this.data.types[values.material_type];
      const missing = type ? type.mandatory.filter((k) => !(k in values) && !(k in errors)) : [];
      Object.keys(values).forEach((k) => {
        (this.data.fields[k].requires || []).forEach((d) => {
          if (!(d in values) && !errors[k]) { errors[k] = `Needs '${d}' as well.`; delete values[k]; }
        });
      });
      const basicComplete = !missingBasic.length && !this.data.basic_fields.some((k) => k in errors);
      return { values, errors, missingBasic, missing, basicComplete,
               complete: basicComplete && !!type && !missing.length && !Object.keys(errors).length };
    }
    trackValidation(r) {
      if (r.basicComplete) {
        if (this.status("M1") !== "achieved")
          this.log("M1", "achieved", { type: r.values.material_type, group: r.values.material_group });
        if (r.complete) { if (this.status("M3") !== "achieved") this.log("M3", "achieved", { type: r.values.material_type }); }
        else if (this.status("M3") === null) this.log("M3", "missed", { missing: [...r.missing, ...Object.keys(r.errors)].join("|") });
      } else if (this.status("M1") === null) {
        this.log("M1", "missed", { missing_fields: r.missingBasic.join("|") });
      }
    }

    findDuplicates(description, type, group) {
      const found = new Map();
      this.products.forEach((p) => {
        const s = similarity(description, p.description);
        if (s >= 0.7) found.set(p.material_number, { ...p, match_reason: "description_similar", similarity: +s.toFixed(2) });
      });
      this.products.forEach((p) => {
        if (found.has(p.material_number) || p.material_type !== type || p.material_group !== group) return;
        const s = similarity(description, p.description);
        if (s >= 0.5) found.set(p.material_number, { ...p, match_reason: "same_type_and_group", similarity: +s.toFixed(2) });
      });
      const order = { description_similar: 0, same_type_and_group: 1 };
      return [...found.values()].sort((a, b) => order[a.match_reason] - order[b.match_reason] || b.similarity - a.similarity).slice(0, 10);
    }

    summary(values) {
      const tr = this.language !== "EN";
      const type = this.data.types[values.material_type];
      const lines = ["=".repeat(50), this.t("summary_title"), "=".repeat(50),
        `${this.t("type")}: ${values.material_type} — ${tr ? type.name_tr : type.name_en}`];
      [...type.mandatory, ...type.optional].forEach((k) => {
        if (k in values && k !== "material_type") lines.push(`  ${this.label(k)}: ${values[k]}`);
      });
      if (this.candidates.length) lines.push(this.t("duplicates_note"));
      lines.push("=".repeat(50));
      return lines.join("\n");
    }

    // "Label: value" lines, e.g. a pasted test scenario. Returns null if none found.
    parseBlock(text) {
      const pairs = [], ignored = [];
      text.split(/\n/).forEach((line) => {
        const m = line.match(/^\s*([^:\n]{2,40}?)\s*:\s*(.*)$/);
        if (!m) return;
        const label = fold(m[1]);
        let value = m[2].split("←")[0].trim();
        if (/^\((boş|bos|empty)\)$/i.test(value)) value = "";
        if (this.aliases.has(label)) pairs.push([this.aliases.get(label), value, m[1].trim()]);
        else if ((this.data.ignored_aliases || {})[label]) ignored.push(m[1].trim());
      });
      return pairs.length || ignored.length ? { pairs, ignored } : null;
    }

    applyBlock(block) {
      const notes = [], errors = [];
      block.ignored.forEach((label) => notes.push(this.t("ignored", { label })));
      block.pairs.forEach(([key, raw, label]) => {
        const v = this.normalise(key, raw);
        if (!v) { errors.push(`${this.label(key)}: ${this.t("empty_value")}`); delete this.draft[key]; return; }
        const err = this.validators[key](v);
        if (err) { errors.push(`${this.label(key)}: '${raw}' — ${err}`); delete this.draft[key]; }
        else this.draft[key] = v;
      });
      const type = this.data.types[this.draft.material_type];
      if (type) {
        const allowed = new Set([...type.mandatory, ...type.optional]);
        Object.keys(this.draft).forEach((k) => {
          if (!allowed.has(k)) { notes.push(this.t("not_for_type", { label: this.label(k), type: this.draft.material_type })); delete this.draft[k]; }
        });
      }
      const parts = [];
      if (errors.length) parts.push([this.t("block_errors", { n: errors.length }), ...errors.map((e, i) => `${i + 1}. ${e}`)].join("\n"));
      if (notes.length) parts.push(notes.join("\n"));
      if (errors.length && this.status("M1") === null) {
        this.log("M1", "missed", { missing_fields: errors.length + " invalid" });
      }
      return parts.join("\n\n");
    }

    ask(key, optional) {
      this.current = key;
      const hint = this.data.fields[key].hint;
      if (optional) return this.t("optional_field", { label: this.label(key), hint });
      const typical = key === "valuation_class" ? this.data.types[this.draft.material_type]?.typical_valuation_class : null;
      return typical ? this.t("ask_typical", { label: this.label(key), hint, typical })
                     : this.t("ask", { label: this.label(key), hint });
    }

    next(prefix = "") {
      while (this.queue.length && this.queue[0] in this.draft) this.queue.shift();
      if (this.queue.length) {
        const q = this.ask(this.queue[0], this.stage === "optional");
        return prefix ? `${prefix}\n\n${q}` : q;
      }
      if (this.stage === "basic") return this.afterBasics(prefix);
      if (this.stage === "mandatory") { this.stage = "ask_optional"; return `${prefix}\n\n${this.t("ask_optional")}`.trim(); }
      const out = this.requestCreate();
      return typeof out === "string" && prefix ? `${prefix}\n\n${out}` : out;
    }

    afterBasics(prefix = "") {
      this.trackValidation(this.validateDraft(this.draft));
      this.candidates = this.findDuplicates(this.draft.description, this.draft.material_type, this.draft.material_group);
      const join = (...parts) => parts.filter(Boolean).join("\n\n");
      if (!this.candidates.length) {
        this.log("M2", "achieved", { duplicates_found: 0, user_decision: "proceed" });
        return this.startMandatory(join(prefix, this.t("no_dups")));
      }
      this.stage = "duplicates";
      const lines = [this.t("dups"), ""];
      this.candidates.forEach((c, i) => lines.push(this.t("dup_line", { i: i + 1, ...c })));
      return join(prefix, [...lines, "", this.t("dup_question")].join("\n"));
    }

    startMandatory(prefix) {
      this.stage = "mandatory";
      this.queue = [...this.data.types[this.draft.material_type].mandatory];
      if (!this.draft.description_language) this.draft.description_language = this.language || "TR";
      return this.next(prefix);
    }

    requestCreate() {
      const r = this.validateDraft(this.draft);
      this.trackValidation(r);
      if (!r.complete) {
        this.stage = "choose_fix";
        const err = Object.entries(r.errors).map(([k, v]) => `${k}: ${v}`).concat(r.missing.map((k) => `${k}: missing`)).join("; ");
        return this.t("create_error", { error: err });
      }
      this.stage = "confirm";
      this.pendingConfirm = r.values;
      return { confirm: this.summary(r.values) };
    }

    // ---- public API (same event shape as the Python server) ------------ //
    state() {
      const milestones = Object.keys(MILESTONES).map((id) => ({ id, status: this.status(id), label: MILESTONES[id][0] }));
      return { session_id: this.sessionId, language: this.language, milestones, events: this.events,
               materials: this.products, created_material: this.created, draft: { ...this.draft },
               live_sap: false, outcome: this.outcome };
    }
    wrap(out) {
      if (out && typeof out === "object" && out.confirm)
        return { type: "confirm", summary: out.confirm, language: this.language || "TR", ...this.state() };
      return { type: "reply", text: out, ...this.state() };
    }

    send(text) {
      text = String(text).trim();
      this.language = detectLanguage(text) || this.language || "TR";
      return this.wrap(this.handle(text));
    }

    handle(text) {
      const a = text.toLowerCase();
      const block = ["start", "basic", "mandatory", "optional", "fix"].includes(this.stage) ? this.parseBlock(text) : null;
      if (this.stage === "start") {
        this.stage = "basic";
        this.queue = [...this.data.basic_fields];
        const intro = block ? this.applyBlock(block) : "";
        return this.next([this.t("welcome"), intro].filter(Boolean).join("\n\n"));
      }
      if (block) {
        const intro = this.applyBlock(block);
        if (this.stage === "fix") { this.stage = "mandatory"; }
        if (this.stage === "optional") this.queue = this.queue.filter((k) => !(k in this.draft));
        return this.next(intro);
      }
      if (["basic", "mandatory", "fix"].includes(this.stage) && this.current) {
        const v = this.normalise(this.current, text);
        const err = this.validators[this.current](v);
        if (err) return `${this.t("invalid", { error: err })}\n\n${this.ask(this.current)}`;
        this.draft[this.current] = v;
        if (this.stage === "fix") return this.requestCreate();
        return this.next();
      }
      if (this.stage === "optional" && this.current) {
        if (!SKIP.has(a)) {
          const v = this.normalise(this.current, text);
          const err = this.validators[this.current](v);
          if (err) return this.t("invalid", { error: err });
          this.draft[this.current] = v;
        }
        this.queue = this.queue.filter((k) => k !== this.current);
        this.queue = this.queue.filter((k) => (this.data.fields[k].requires || [])
          .every((d) => this.queue.includes(d) || d in this.draft));
        return this.next();
      }
      if (this.stage === "ask_optional") {
        if (YES.has(a)) {
          this.stage = "optional";
          this.queue = [...this.data.types[this.draft.material_type].optional];
          return this.next();
        }
        return this.requestCreate();
      }
      if (this.stage === "duplicates") {
        if (NEW.has(a)) {
          this.log("M2", "achieved", { duplicates_found: this.candidates.length, user_decision: "proceed" });
          return this.startMandatory("");
        }
        if (CANCEL.has(a)) {
          this.log("M2", "achieved", { duplicates_found: this.candidates.length, user_decision: "cancel" });
          this.outcome = "cancel"; this.stage = "done";
          return this.t("cancelled");
        }
        const n = parseInt(a, 10);
        if (n >= 1 && n <= this.candidates.length) {
          this.log("M2", "achieved", { duplicates_found: this.candidates.length, user_decision: "use_existing" });
          this.outcome = "use_existing"; this.stage = "done";
          return this.t("use_existing", { number: this.candidates[n - 1].material_number });
        }
        return this.t("dup_question");
      }
      if (this.stage === "choose_fix") {
        const key = a.trim();
        if (this.data.fields[key] && key !== "material_type") {
          this.stage = "fix"; delete this.draft[key];
          return this.ask(key);
        }
        return this.t("unknown_key");
      }
      return this.t("done");
    }

    answer(approved) {
      if (this.stage !== "confirm" || !this.pendingConfirm) return { type: "error", text: "no confirmation pending", ...this.state() };
      const values = this.pendingConfirm;
      this.pendingConfirm = null;
      if (!approved) {
        this.stage = "choose_fix";
        return this.wrap(this.t("declined", { keys: Object.keys(this.draft).sort().join(", ") }));
      }
      const number = values.material_number || String(this.nextNumber++);
      if (this.products.some((p) => p.material_number === number)) {
        this.log("M4", "missed", { sap_error: "M3/351" });
        this.stage = "choose_fix";
        return this.wrap(this.t("create_error", { error: `Material ${number} already exists (M3/351)` }));
      }
      this.products.push({ material_number: number, description: values.description, material_type: values.material_type,
                           material_group: values.material_group, ean: values.ean || "",
                           manufacturer_part_number: values.manufacturer_part_number || "" });
      this.created = number; this.outcome = "created"; this.stage = "done";
      this.log("M4", "achieved", { material_number: number, type: values.material_type });
      this.log("M5", "achieved", { material_number: number, duration_seconds: Math.round((Date.now() - this.started) / 1000) });
      return this.wrap(this.t("created", { number }));
    }

    newSession() {
      this.finish();
      this.reset();
      return { type: "session", ...this.state() };
    }
  }

  const api = { LocalEngine, similarity, fold, detectLanguage, eanError };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.MM01 = api;
})(typeof window !== "undefined" ? window : globalThis);
