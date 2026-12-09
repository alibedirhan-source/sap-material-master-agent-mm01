# sap-material-master-agent-mm01

SAP S/4HANA'da malzeme ana verisi (MM01) oluşturan, Türkçe ve İngilizce konuşan bir ajan.
Kullanıcı malzeme türünü, mal grubunu ve açıklamayı söyler. Ajan mükerrer kontrol yapar,
malzeme türüne göre zorunlu alanları sorar, bir özet gösterir ve kullanıcı onaylarsa
malzemeyi `API_PRODUCT_SRV` üzerinden oluşturur.

*A bilingual (TR/EN) conversational agent that creates SAP material master records. English summary at the end.*

> **PoC durumu:** Varsayılan olarak hiçbir dış sisteme bağlanmaz. Sohbet, API anahtarı
> gerektirmeyen çevrimdışı yönlendirmeli bir akışla (`LLM_PROVIDER=offline`) yürür; SAP yerine
> örnek verili bellek içi bir sahte sistem kullanılır.
>
> 🚧 **Geliştirme aşamasında (under development):** Gerçek SAP S/4HANA bağlantısı
> (`--live-sap`), Anthropic API (`LLM_PROVIDER=anthropic`) ve SAP Generative AI Hub
> (`LLM_PROVIDER=sap_ai_hub`). Kodları ve birim testleri var, ancak canlı sistemlerle henüz
> test edilmedi. Açıldıklarında program bir uyarı yazar.

## Mimari

```
kullanıcı ── CLI (cli.py)
              │
              ▼
        MaterialAgent (agent.py) ── LLM backend
              │                      ├─ offline.py: çevrimdışı yönlendirmeli akış (PoC varsayılanı)
              │                      ├─ llm.py: Anthropic API            🚧 geliştirme aşamasında
              │                      └─ llm.py: SAP Generative AI Hub    🚧 geliştirme aşamasında
              ├─ material_types.py   malzeme türü matrisi + doğrulama
              ├─ duplicates.py       mükerrer kontrol
              ├─ milestones.py       M1–M5 logları (+ OpenTelemetry)
              └─ sap_client.py       sahte SAP (PoC varsayılanı)
                                     API_PRODUCT_SRV OData v2, okuma + oluşturma 🚧 geliştirme aşamasında
```

Önceki sürümdeki LangGraph, A2A ve MCP katmanları yok. Ajan döngüsü, araç çağrılarını
çalıştıran kısa bir Python döngüsüdür. Çevrimdışı akış da aynı araçları çağırdığı için onay
kapısı, mükerrer kontrol, doğrulama ve kilometre taşı logları PoC'de de gerçekte olduğu gibi çalışır.

### Kodda zorunlu tutulan kurallar

Bu kurallar prompta bırakılmadı, kod uyguluyor:

- **Onay kapısı:** `create_material` aracı özeti kodda oluşturur ve kullanıcıya kendisi sorar.
  Kullanıcı "evet" demezse SAP'a hiçbir şey yazılmaz.
- **Önce kontrol, sonra oluşturma:** Aynı açıklama, tür ve mal grubu için mükerrer kontrol
  yapılmadan (ya da kullanıcı hata sonrası açıkça atlamayı seçmeden) oluşturma reddedilir.
- **Tam doğrulama:** Zorunlu alan eksikse veya bir değer geçersizse oluşturma reddedilir.
- **Kapsam:** SAP istemcisinde güncelleme ve silme yöntemi hiç yok.
- **Malzeme numarası:** Oluşturma başarılıysa numara, model unutsa bile yanıta eklenir.

### Kilometre taşları (M1–M5)

Her adım gerçek sonuca göre `achieved` veya `missed` olarak loglanır. Oturum bittiğinde
ulaşılmamış her kilometre taşı nedeniyle birlikte `missed` yazılır (ör. `reason=user_cancelled`).
`--milestone-log dosya.jsonl` ile JSON satırları olarak da yazılabilir.

### Malzeme türü matrisi

FERT, ROH, HALB, HAWA, DIEN ve VERP için zorunlu ve isteğe bağlı alanlar
[`docs/material-type-matrix.md`](docs/material-type-matrix.md) dosyasında. Bu dosya
`src/mm01_agent/material_types.py` dosyasından üretilir (`python scripts/gen_matrix_doc.py`).
CI, ikisinin uyumlu olduğunu kontrol eder.

Eski skill'e göre değişiklikler:
- `plant` (üretim yeri) tüm türlerde zorunlu: MRP, satın alma ve değerleme verileri SAP'ta
  üretim yeri seviyesinde tutulur.
- DIEN'deki "hesap atama kategorisi" satın alma siparişine ait olduğu için çıkarıldı.
- VERP'teki ambalaj malzeme tipi ve istif faktörü, API_PRODUCT_SRV ile yazılamadığı için çıkarıldı.

## Kurulum

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # değerleri doldurun ve ortamınıza yükleyin
```

PoC için başka ayar gerekmez.

🚧 Geliştirme aşamasındaki bağlantılar için:
- Anthropic API: `LLM_PROVIDER=anthropic` ve `ant auth login` (veya `ANTHROPIC_API_KEY`).
- SAP AI Hub: `LLM_PROVIDER=sap_ai_hub` ve AI Core servis anahtarındaki değerler (`AICORE_*`).
  AI Core'da bir Anthropic Claude modeli deploy edilmiş olmalı.
- Gerçek SAP: `--live-sap` ve `SAP_BASE_URL`, `SAP_USERNAME`, `SAP_PASSWORD`, `SAP_CLIENT`.

## Çalıştırma

```bash
mm01-agent                                 # PoC: çevrimdışı akış + sahte SAP
mm01-agent -v --milestone-log milestones.jsonl
LLM_PROVIDER=anthropic mm01-agent           # 🚧 Claude ile serbest sohbet (sahte SAP)
mm01-agent --live-sap                       # 🚧 gerçek S/4HANA
```

## Web arayüzü

SAP Fiori / BTP düzeninde (shell bar, nesne sayfası, sağda asistan paneli) turuncu temalı bir
arayüz. Sayfada demo notu, dil modeli bilgisi, intent / PRD bağlantıları, KPI'lar, canlı bağlantı
gereksinimleri ve 6 test senaryosu ("Asistana gönder" düğmesiyle) bulunur.

**Kurulum gerektirmeden, her bilgisayardan:** [`web/mm01-poc.html`](web/mm01-poc.html) tek bir
dosyadır. Tarayıcıda açmanız yeterli; ajan tamamen tarayıcıda çalışır (sunucu, Python veya API
anahtarı gerekmez). Bu dosya herhangi bir statik barındırmaya da konabilir.

**Kendi bilgisayarınızda, Python ajanıyla:**

```bash
mm01-web          # http://127.0.0.1:8765 adresini tarayıcıda açar
```

Bu modda tarayıcı yerel Python ajanıyla konuşur. İleride canlı SAP ve LLM bağlantıları bu mod
üzerinden açılacak (🚧 geliştirme aşamasında: `mm01-web --live-sap`, `LLM_PROVIDER=...`).

Sayfa `src/mm01_agent/static/index.html` (arayüz) ve `src/mm01_agent/static/engine.js`
(tarayıcı motoru) dosyalarından üretilir: `python scripts/build_web.py`. Malzeme türü matrisi ve
doğrulama kuralları Python'daki tek kaynaktan sayfaya aktarılır; CI, sayfanın güncel olduğunu ve
tarayıcı motorunun 6 senaryoda Python ajanıyla aynı davrandığını kontrol eder.

Bilgiler "Alan: değer" satırları halinde toplu yapıştırılabilir (ör. `Malzeme türü: FERT`).
Hatalı değerlerin hepsi tek mesajda, tek tek listelenir.

## Test

```bash
pytest -q
ruff check .
```

Testler API anahtarı veya SAP sistemi gerektirmez: SAP için bellek içi sahte istemci ve
`httpx.MockTransport`, LLM için senaryolu sahte bir backend ve çevrimdışı akış kullanılır.

## Canlıya almadan önce (🚧 geliştirme aşamasındaki kısımlar)

- Hedef sistemin `$metadata` çıktısıyla alan adlarını karşılaştırın (özellikle
  `to_ProductSupplyPlanning`, `to_ProductStorage` ve `to_SalesDelivery`).
- Dahili numaralandırma kullanılıyorsa `material_number` boş bırakılır.
- Açıklama araması SAP'ta büyük/küçük harfe duyarlıdır; ajan farklı yazımları dener ve
  sonuçları yerelde benzerlik puanıyla sıralar.
- "Satıcı malzeme numarası" API_PRODUCT_SRV'de değil, satın alma bilgi kaydında tutulur.
  Ajan bunun yerine üretici parça numarasını (`ProductManufacturerNumber`) kontrol eder.

---

## English summary

- **PoC:** `mm01-agent` runs fully offline by default: a rule-based guided conversation
  (no API key) against an in-memory SAP with sample data.
- 🚧 **Under development** (implemented and unit-tested, not tested against live systems):
  Anthropic API (`LLM_PROVIDER=anthropic`, `claude-opus-5-5` with server-side refusal fallback),
  SAP Generative AI Hub (`LLM_PROVIDER=sap_ai_hub`), and real S/4HANA via `API_PRODUCT_SRV`
  OData v2 (`--live-sap`, search + create only, no update/delete).
- The confirmation gate, duplicate-check-before-create rule and field validation are enforced
  in code. Milestones M1–M5 are logged from real outcomes, with `missed` and a reason for
  every step that was not reached.
