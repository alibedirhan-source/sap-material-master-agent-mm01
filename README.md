# sap-material-master-agent-mm01

SAP S/4HANA'da malzeme ana verisi (MM01) oluşturan, Türkçe ve İngilizce konuşan bir ajan.
Kullanıcı malzeme türünü, mal grubunu ve açıklamayı söyler. Ajan mükerrer kontrol yapar,
malzeme türüne göre zorunlu alanları sorar, bir özet gösterir ve kullanıcı onaylarsa
malzemeyi `API_PRODUCT_SRV` üzerinden oluşturur.

*A bilingual (TR/EN) conversational agent that creates SAP material master records. English summary at the end.*

## Mimari

```
kullanıcı ── CLI (cli.py)
              │
              ▼
        MaterialAgent (agent.py) ── LLM backend (llm.py)
              │                      ├─ Anthropic API (varsayılan)
              │                      └─ SAP Generative AI Hub (AI Core)
              ├─ material_types.py   malzeme türü matrisi + doğrulama
              ├─ duplicates.py       mükerrer kontrol
              ├─ milestones.py       M1–M5 logları (+ OpenTelemetry)
              └─ sap_client.py       API_PRODUCT_SRV (OData v2): yalnızca okuma + oluşturma
```

Önceki sürümdeki LangGraph, A2A ve MCP katmanları yok. Ajan döngüsü, modelin araç çağrılarını
çalıştıran kısa bir Python döngüsüdür.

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

Anthropic API için: `ant auth login` (veya `ANTHROPIC_API_KEY`).
SAP AI Hub için: `LLM_PROVIDER=sap_ai_hub` ve AI Core servis anahtarındaki değerler
(`AICORE_*`). AI Core'da bir Anthropic Claude modeli deploy edilmiş olmalı.

## Çalıştırma

```bash
mm01-agent --mock        # sahte SAP ile (örnek verili, gerçek sisteme yazmaz)
mm01-agent               # SAP_BASE_URL, SAP_USERNAME, SAP_PASSWORD, SAP_CLIENT ile
mm01-agent -v --milestone-log milestones.jsonl
```

## Test

```bash
pytest -q
ruff check .
```

Testler API anahtarı veya SAP sistemi gerektirmez: SAP için bellek içi sahte istemci ve
`httpx.MockTransport`, LLM için senaryolu sahte bir backend kullanılır.

## Canlıya almadan önce

- Hedef sistemin `$metadata` çıktısıyla alan adlarını karşılaştırın (özellikle
  `to_ProductSupplyPlanning`, `to_ProductStorage` ve `to_SalesDelivery`).
- Dahili numaralandırma kullanılıyorsa `material_number` boş bırakılır.
- Açıklama araması SAP'ta büyük/küçük harfe duyarlıdır; ajan farklı yazımları dener ve
  sonuçları yerelde benzerlik puanıyla sıralar.
- "Satıcı malzeme numarası" API_PRODUCT_SRV'de değil, satın alma bilgi kaydında tutulur.
  Ajan bunun yerine üretici parça numarasını (`ProductManufacturerNumber`) kontrol eder.

---

## English summary

- `mm01-agent --mock` runs the agent against an in-memory SAP with sample data.
- LLM: Anthropic API by default (`claude-opus-5-5`, server-side refusal fallback on),
  or SAP Generative AI Hub with `LLM_PROVIDER=sap_ai_hub`.
- SAP: `API_PRODUCT_SRV` OData v2, search + create only (no update/delete).
- The confirmation gate, duplicate-check-before-create rule and field validation are enforced
  in code. Milestones M1–M5 are logged from real outcomes, with `missed` and a reason for
  every step that was not reached.
