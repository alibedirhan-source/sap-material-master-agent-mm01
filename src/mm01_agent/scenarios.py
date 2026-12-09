"""Test scenarios shown on the web page (texts as provided by the business owner).

``text`` is shown and sent as-is. ``follow_up`` lists answers for the questions
the agent asks afterwards (used by the automated tests; the page only offers
the first message).
"""

SCENARIOS = [
    {
        "id": 1,
        "title": "Mamul Ürün (FERT) Oluşturma",
        "text": "Malzeme türü: FERT\nMal grubu: 001\nAçıklama: Çelik Kask 400gr\n"
                "Temel ölçü birimi: EA\nEndüstri sektörü: M\nMRP tipi: PD\nTemin tipi: E\n"
                "Değerleme sınıfı: 7920",
        "expect": "Benzer kayıt bulunmaz; ajan eksik olan üretim yerini sorar, özeti gösterir ve "
                  "onaydan sonra malzeme numarası verir.",
        "follow_up": ["1010", "hayır"],
    },
    {
        "id": 2,
        "title": "Hammadde (ROH) Oluşturma",
        "text": "Material type: ROH\nMaterial group: RAW01\nDescription: Steel Sheet Cold Rolled 2mm\n"
                "Base unit: KG\nIndustry sector: M\nMRP type: PD\nPurchasing group: 001\n"
                "Valuation class: 3000\nGross weight: 1000",
        "expect": "The agent answers in English, asks for the plant, then shows the summary.",
        "follow_up": ["1010", "no"],
    },
    {
        "id": 3,
        "title": "Mükerrer Kontrol Testi",
        "text": "Malzeme türü: FERT\nMal grubu: 001\nAçıklama: Çelik Levha 2mm ← mevcut malzemeye benzer",
        "expect": "Ajan size benzer kayıtlar listesini sunmalı ve devam etmek isteyip "
                  "istemediğinizi sormalıdır.",
        "follow_up": [],
    },
    {
        "id": 4,
        "title": "Hizmet Malzemesi (DIEN)",
        "text": "Malzeme türü: DIEN\nMal grubu: SRV01\nAçıklama: Bakım Onarım Hizmeti\n"
                "Temel ölçü birimi: HR\nHesap atama kategorisi: K\nDeğerleme sınıfı: 5000",
        "expect": "Ajan, hesap atama kategorisinin satın alma siparişine ait olduğunu not eder; "
                  "endüstri sektörü ve üretim yerini sorup kaydı oluşturur.",
        "follow_up": ["M", "1010", "hayır"],
    },
    {
        "id": 5,
        "title": "Hatalı Giriş (Validasyon Testi)",
        "text": "Malzeme türü: XXXX ← geçersiz tür\nMal grubu: (boş) ← zorunlu alan boş\n"
                "Açıklama: Bu açıklama çok uzun yazılmıştır ve kırk karakteri aşmaktadır bak",
        "expect": "Ajan tüm hataları tek tek bildirmelidir.",
        "follow_up": [],
    },
    {
        "id": 6,
        "title": "İngilizce Oturum",
        "text": "I need to create a new semi-finished product.\nMaterial type: HALB\n"
                "Material group: SEMI01\nDescription: Aluminum Frame Pre-Assembled\nBase unit: PC\n"
                "MRP type: PD\nProcurement type: E\nValuation class: 7900",
        "expect": "The agent continues in English, asks for industry sector and plant, then "
                  "creates the material.",
        "follow_up": ["M", "1010", "no"],
    },
]
