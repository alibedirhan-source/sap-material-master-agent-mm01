// Runs the browser engine under Node and prints scenario results as JSON.
console.info = () => {};
const { LocalEngine, similarity, detectLanguage, eanError } = require(process.argv[2]);
const data = JSON.parse(require("fs").readFileSync(process.argv[3], "utf8"));

function run(answers, confirms) {
  const e = new LocalEngine(data);
  const out = [];
  for (const a of answers) {
    let ev = e.send(a);
    while (ev.type === "confirm") { out.push({ type: "confirm", summary: ev.summary }); ev = e.answer(confirms.shift()); }
    out.push(ev.text);
  }
  e.finish();
  return { out, milestones: Object.fromEntries(["M1", "M2", "M3", "M4", "M5"].map((m) => [m, e.status(m)])),
           created: e.created, draft: e.draft };
}

const result = {
  helpers: {
    sim_same: similarity("Çelik Vida", "celik vida"),
    sim_diff: similarity("Pompa", "Hortum"),
    lang_tr: detectLanguage("Yeni malzeme oluşturmak istiyorum"),
    lang_en: detectLanguage("I want to create a new material"),
    lang_none: detectLanguage("EA 1010"),
    ean_ok: eanError("8690000000012"),
    ean_bad: eanError("8690000000019"),
  },
  happy: run(["Yeni malzeme oluşturmak istiyorum", "HAWA", "TICARI", "Hidrolik Hortum 1 Metre",
              "M", "M", "1010", "1010", "10", "3100", "hayır"], [true]),
  invalid: run(["Yeni malzeme oluşturmak istiyorum", "XXXX"], []),
  duplicate: run(["Yeni malzeme oluşturmak istiyorum", "ROH", "001", "Celik Vida M8x20", "1"], []),
  decline_fix: run(["I want to create a new material please", "ROH", "HYD", "Hydraulic Oil",
                    "L", "C", "1010", "VB", "001", "3000", "no", "plant", "1020"], [false, true]),
};
result.scenarios = data.scenarios.map((sc) => run([sc.text, ...sc.follow_up], sc.follow_up.map(() => true)));
console.log(JSON.stringify(result));
