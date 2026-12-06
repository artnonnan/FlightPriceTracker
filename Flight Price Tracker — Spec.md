# Flight Price Tracker — Spec

Dec 6, 2026 · @Nontanan Samkhamlue

## ภาพรวม

Git hub : https://github.com/artnonnan/FlightPriceTracker

ระบบนี้เช็คราคาตั๋ว**เที่ยวเดียว (ขาไป)** จาก Google Flights ด้วย library `fast-flights` วันละ 3 รอบผ่าน GitHub Actions เก็บประวัติราคาเป็นไฟล์ใน repo แสดงผลบน dashboard static ที่ GitHub Pages และแจ้งเตือนทาง Telegram ค่าใช้จ่าย 0 บาท ไม่มี server และไม่มี API key ที่ต้องจ่ายเงิน

เส้นทางแรกคือ CNX → FUK และเพิ่มเส้นทางอื่น (เช่น BKK → KIX หรือขากลับ FUK → CNX แยกเป็นอีก route) ได้ด้วยการแก้ `routes.yaml` อย่างเดียว

**เป้าหมาย**

- รู้ว่าวันออกเดินทางไหนในช่วงที่สนใจถูกที่สุดตอนนี้
- เก็บประวัติราคาของแต่ละวันออกเดินทาง เพื่อดูว่าราคาลงช่วงไหน
- แจ้งเตือนเมื่อราคาต่ำกว่าเป้า หรือต่ำสุดเท่าที่เคยเจอ
- dashboard เปิดดูจากมือถือได้

**ไม่ทำ**

- ไม่ค้นแบบไป-กลับ (ถ้าต้องการขากลับ ให้เพิ่มเป็น route เที่ยวเดียวอีกเส้น)
- ไม่จองตั๋ว แค่ส่งลิงก์ไป Google Flights
- ไม่มี backend, login หรือปุ่มสั่งค้นจากหน้าเว็บ (สั่งรันเองผ่าน `workflow_dispatch` ใน GitHub)

## สถาปัตยกรรม

ทุกอย่างรันใน GitHub Actions workflow เดียว ไม่มี server รันค้างไว้ แต่ละรอบทำงานต่อกันตามลำดับนี้:

1. **Scrape** — อ่าน `routes.yaml` สร้างรายการวันออกเดินทาง แล้วเรียก fast-flights ทีละวัน
2. **Store** — ต่อผลลงไฟล์ CSV ใน `data/` และเขียนทับ snapshot ล่าสุด
3. **Alert** — เทียบราคากับเกณฑ์ แล้วส่ง Telegram
4. **Build** — สรุปข้อมูลเป็น JSON ขนาดเล็กสำหรับ dashboard ไว้ใน `site/data/`
5. **Commit** — commit `data/` กลับเข้า repo (ถ้ามีการเปลี่ยนแปลง)
6. **Deploy** — อัปโหลด `site/` ขึ้น GitHub Pages

| ส่วน | เทคโนโลยี |
| --- | --- |
| ภาษา / dependency | Python 3.12 + `uv` |
| ดึงราคา | `fast-flights` (pin เวอร์ชันใน `uv.lock`) |
| Config | YAML + Pydantic v2 |
| ข้อมูล | CSV (ประวัติ) + JSON (snapshot และข้อมูลหน้าเว็บ) |
| Dashboard | HTML + vanilla JS + Chart.js จาก CDN ไม่มี build step |
| Scheduler | GitHub Actions `schedule` + `workflow_dispatch` |
| Hosting | GitHub Pages ผ่าน `actions/deploy-pages` |
| แจ้งเตือน | Telegram Bot API |

repo ต้องเป็น **public** เพราะ GitHub Free เปิดให้ใช้ GitHub Pages เฉพาะ repo public ([GitHub plans](https://docs.github.com/en/get-started/learning-about-github/githubs-plans)) และ repo public ใช้ Actions ได้ฟรีไม่จำกัดนาที ข้อมูลราคาและเส้นทางที่ตามจึงเปิดให้คนอื่นเห็นได้ ส่วน token ของ Telegram เก็บใน GitHub Secrets

## การตั้งค่า route (config/routes.yaml)

เพิ่มเส้นทางใหม่ด้วยการเพิ่ม entry แล้ว commit รอบถัดไปจะค้นเส้นทางนั้นทันที ไม่ต้องแก้โค้ด

```yaml
defaults:
  currency: THB
  language: en
  adults: 1
  seat: economy
  max_stops: 0          # 0 = บินตรงเท่านั้น (ตัดสินใจ 6 ธ.ค. 2026) ส่งให้ Google กรองด้วย และกรองซ้ำหลังดึง (null = ไม่กรอง)
  max_duration_h: null  # เวลารวมรวมต่อเครื่อง (null = ไม่กรอง)
  keep_top_n: 10        # เก็บกี่เที่ยวที่ถูกสุดต่อวันใน snapshot

routes:
  - key: cnx-fuk
    name: "Chiang Mai → Fukuoka"
    enabled: true
    from: CNX
    to: FUK
    depart_from: 2027-01-01
    depart_to:   2027-05-31
    weekdays: []          # ว่าง = ทุกวัน, หรือ [THU, FRI, SAT]
    exclude_airlines: []  # ชื่อหรือรหัสสายการบิน
    alert:
      target_price: null  # THB สำหรับผู้ใหญ่ 1 คน; null = แจ้งเฉพาะต่ำสุดใหม่
      notify_new_low: true
      min_drop_pct: 0

  - key: bkk-kix
    name: "Bangkok → Osaka"
    enabled: false
    from: BKK
    to: KIX
    depart_from: 2027-06-01
    depart_to:   2027-08-31
    alert: { target_price: null, notify_new_low: true }
```

ค่า default และค่าใน `defaults` ใช้กับทุก route และ route ไหนตั้งค่าเองจะใช้ค่าของ route นั้นแทน ตอนนี้คิดราคาสำหรับผู้ใหญ่ 1 คน (`adults: 1`) ทั้งตอนเก็บและตอนเทียบ ยังไม่ตั้งราคาเป้า เพราะเป้าหมายคือหาราคาที่ถูกที่สุด และปิดตัวกรองเวลาเดินทางไว้ เพราะเที่ยวที่ถูกที่สุดของ CNX→FUK ต้องค้างคืนที่ HKG ใช้เวลารวมราว 18–21 ชม.

กติกา validation:

- รหัสสนามบินเป็น IATA 3 ตัวอักษรพิมพ์ใหญ่, `key` ต้องไม่ซ้ำและใช้เป็นชื่อโฟลเดอร์ได้
- `from`/`to` ใส่ได้หลายสนามบิน เช่น `from: [BKK, DMK]` ระบบจะค้นทุกสนามบินพร้อมกันใน request เดียว แบบเดียวกับที่ Google Flights เลือกหลายสนามบิน ถ้าใส่แค่ BKK จะไม่เห็นเที่ยวบินที่ออกจากดอนเมือง เช่น Thai AirAsia DMK→FUK บินตรงที่ถูกกว่า (fast-flights รองรับแค่สนามบินเดียว `source.py` จึงต่อสนามบินที่เหลือเข้าไปใน protobuf เอง)
- `depart_to` ต้องไม่ก่อน `depart_from`; วันที่ผ่านไปแล้วถูกตัดทิ้งอัตโนมัติ
- route ที่หมดช่วงวันแล้วไม่ค้นต่อ แต่ยังแสดงประวัติบน dashboard
- config ผิดให้ workflow ล้มพร้อมข้อความชัดเจน ก่อนเริ่มค้น

## การค้นด้วย fast-flights

ทุกรอบค้นทุกวันออกเดินทางในช่วงของทุก route ที่เปิดอยู่ 1 วัน = 1 request เช่น ม.ค.–พ.ค. 2027 = 151 request ต่อรอบ เพราะเป็นเที่ยวเดียวจึงไม่ต้องมีคู่วันที่และไม่ต้องมี planner ซับซ้อน

**การเรียก**

- ห่อ fast-flights ไว้ใน `tracker/source.py` ฟังก์ชันเดียว `search_one_way(from, to, date, opts) -> list[Flight]` ส่วนอื่นของระบบไม่ import fast-flights ตรง เวลา library เปลี่ยน API จะแก้ที่เดียว
- ใช้ `fast-flights==3.1.0` โหมด `trip="one-way"`, `currency="THB"` (ส่งเป็น `curr=THB` ใน URL จึงได้เงินบาทแม้ runner อยู่ต่างประเทศ), จำนวนผู้โดยสารและชั้นที่นั่งจาก config และส่ง `max_stops` ไปให้ Google กรองด้วย
- ผลต่อเที่ยวบิน: ราคา (จำนวนเต็ม), สายการบิน, รหัสสายการบิน, เวลาออก/ถึง (เวลาท้องถิ่น), จำนวน stop, สนามบินต่อเครื่อง และรายละเอียดแต่ละ segment
- ระยะเวลารวม = เวลาบินทุก segment + เวลารอต่อเครื่อง โดยคิดเวลารอจากเวลาท้องถิ่นของสนามบินเดียวกัน จึงไม่ต้องรู้ timezone
- price insight ของ Google อยู่ใน `payload[5]` แต่ fast-flights 3.1 ไม่ได้อ่าน `source.py` จึงอ่านเอง ได้ช่วงราคาปกติ (`typical_low`–`typical_high`), ราคาถูกสุดที่ Google บอก (`google_lowest`) และรหัสระดับดิบ (`level_code` ซึ่ง Google ไม่ได้บอกความหมาย เห็นแค่ว่า 2 = typical) ส่วน `price_level` (low/typical/high) เราคำนวณเองจากช่วงราคาปกติ
- ตรวจทุกครั้งที่ค้น: ถ้าราคาถูกสุดที่เรา parse ได้ (ก่อนผ่านตัวกรองของเรา) ไม่เท่ากับ `google_lowest` จะ log เตือนและนับเป็น `mismatch` ในสรุปรอบ และแสดงบน dashboard เพื่อให้เห็นทันทีถ้า parser พลาดเที่ยวบินอีก
- ฟิลด์ที่ library ไม่มีให้เป็น null ไม่ใช่ error
- กรองตาม `max_stops`, `max_duration_h`, `exclude_airlines` หลังดึง แล้วเรียงตามราคา

**บั๊กของ fast-flights 3.1 ที่ต้องรู้**

- fast-flights อ่านแค่รายการ "Other flights" (`payload[3]`) แต่ข้ามรายการ "Top flights" (`payload[2]`) ซึ่งหลายครั้งมีราคาถูกที่สุดอยู่ เช่น CNX→FUK วันที่ 7 ม.ค. 27 ราคา Thai AirAsia ฿6,530 อยู่ใน Top flights ส่วน Other flights ถูกสุดแค่ ฿8,188 `source.py` จึงรวมทั้ง 2 รายการแล้วตัดตัวซ้ำก่อนส่งให้ parser ของ library (ข้อมูลชุดแรกที่ดึงก่อนแก้ถูกลบทิ้ง)
- ราคา "Cheapest from ฿…" ที่แท็บ Cheapest ของ Google (`payload[30]`) มีแค่ตัวเลข ไม่มีรายละเอียดเที่ยวบิน ส่วนใหญ่เท่ากับเที่ยวบินที่ถูกสุดในรายการ แต่บางครั้งต่ำกว่า เพราะ Google ค้นละเอียดขึ้นหลังหน้าโหลด แล้วเจอราคาที่ถูกกว่าซึ่งรายการในหน้ายังไม่มี (เช่น 30 ม.ค. 2027 รายการเริ่มที่ AirAsia ฿6,530 แต่ในเบราว์เซอร์แท็บ Cheapest แสดง AirAsia เที่ยวเดียวกันที่ ฿5,896 และ 7 ม.ค. ก็เคยเป็น ฿5,852 เทียบกับ ฿6,530) ระบบเก็บค่านี้เป็น `tab_price` เมื่อมันต่ำกว่าทุกเที่ยวในรายการ และตัวกรองของเราไม่ได้ตัดเที่ยวที่ถูกกว่าทิ้ง ราคาต่ำสุดของวันนั้น (`min_price` ใน history, ปฏิทิน, การแจ้งเตือน) จะใช้ค่านี้ ส่วนรายละเอียดเที่ยวบินยังเป็นของเที่ยวที่ถูกสุดในรายการ
- ถ้ามีเที่ยวบินใดในหน้าที่ Google ไม่แสดงราคา parser ของ library จะพังทั้งหน้า (`IndexError`) `source.py` จะตัดเที่ยวที่ไม่มีราคาออก แล้วให้ parser ของ library ทำงานใหม่โดยไม่ต้องยิง request ซ้ำ (มี fixture จากหน้าจริงใน `tests/fixtures/`)
- ถ้าหน้าที่ได้กลับมาไม่มีข้อมูลเที่ยวบิน (เช่น โดนบล็อก หน้า consent หรือ Google เปลี่ยน layout) จะ raise `PageError` แล้วเข้า retry โดย log บอกชนิดหน้า: `Google verify page (sgsync)` คือหน้า "Verifying..." ที่ Google สุ่มเช็ค session ใหม่ (เจอราว 7–10% ของ request, ลองใหม่ด้วย session ใหม่ก็ได้ผล), `BLOCKED by Google` คือหน้า captcha / unusual traffic (สัญญาณโดนบล็อกจริง), `Google consent page` และ `unknown page`
- ถ้า Google ตอบ `ErrorResponse` (`errorHasStatus: true`) ให้ดู code ตัวแรกของ `data:[code, …]`: code `3` คือไม่มีเที่ยวบิน (เช่น วันที่เกินตารางบินที่เปิดขาย) → `empty`; code อื่นถือว่าค้นไม่สำเร็จ → `PageError` → retry/`error`. **6 ธ.ค. 2026: runner ของ GitHub (IP ของ Microsoft ใน US) ได้ code `13` เกือบทุก request** ขณะที่เครื่องที่บ้านได้ผลปกติ fast-flights เดิมเหมาว่าเป็น "ไม่มีเที่ยวบิน" ทำให้ 2 รอบแรกบน GitHub บันทึก `empty` ผิดไป 472 วัน (ลบออกจาก data แล้ว)

**คุมความถี่ (กันโดนบล็อก)**

- เว้นระหว่าง request แบบสุ่ม `REQUEST_DELAY_S=4-9` วินาที (151 วัน ≈ 17–20 นาทีต่อรอบ)
- เพดาน `MAX_REQUESTS_PER_RUN=200` ต่อ 1 คำสั่ง scrape (ใน Actions คือต่อ 1 route เพราะแยก job กัน) ถ้าวันทั้งหมดเกิน ให้ค้นวันที่ยังไม่เคยเช็คก่อน แล้วตามด้วยวันที่เช็คนานที่สุด (ดูจาก `checked_at` ใน `data/latest`)
- สลับลำดับวันที่แบบสุ่มทุกรอบ ไม่ไล่เรียงวันเดิม
- วันที่ค้นครั้งล่าสุดแล้วไม่มีเที่ยวบินเลย (`empty` มักเป็นเพราะสายการบินยังไม่เปิดขาย) จะค้นซ้ำได้วันละครั้ง เพื่อเก็บโควตาไว้ให้วันที่มีราคา
- route ที่ตามอยู่ตอนนี้ (6 ธ.ค. 2026, บินตรงเท่านั้น): `bkk-kix` มิ.ย.–ส.ค. 27, `bkk-fuk-h1` ม.ค.–พ.ค. 27, `bkk-fuk-q4` ต.ค.–ธ.ค. 27 (ค้นทั้ง BKK และ DMK) รวม 335 วัน `cnx-fuk` ปิดไว้เพราะ CNX→FUK ไม่มีบินตรง (ข้อมูลเที่ยวต่อเครื่องที่เก็บก่อนหน้าถูกลบเมื่อเปลี่ยนเป็นบินตรง) แต่ละ route รันเป็น job แยกพร้อมกันและไม่มี route ไหนเกิน 200 วัน ทุกวันจึงถูกเช็คทุกรอบ (วันละ 3 ครั้ง)

**Retry และ health check**

- request ล้ม → retry 2 ครั้ง (รอ 15s, 60s) แล้วบันทึกเป็น `error` ไปวันถัดไป
- ล้มติดกัน 5 วัน → หยุด route นั้นในรอบนี้ (น่าจะโดนบล็อกหรือ library พัง)
- สถานะของแต่ละวัน: `ok` (มีเที่ยวผ่านตัวกรอง), `filtered` (Google มีเที่ยวบินแต่ถูกตัวกรองตัดหมด), `empty` (Google ไม่มีเที่ยวบิน), `error` (ค้นไม่สำเร็จ)
- สถานะของรอบ: `down` ถ้าค้นสำเร็จ (`ok`+`filtered`+`empty`) น้อยกว่า 50% ของวันที่วางแผนไว้ หรือไม่มีวันไหน `ok` เลย, `partial` ถ้ามีบางวันไม่สำเร็จ, `ok` ถ้าสำเร็จทุกวัน → ถ้า `down` ส่ง Telegram เตือนว่า scraper พัง และแสดงสถานะบน dashboard

## การเก็บข้อมูลใน repo

ประวัติเก็บเที่ยวที่ถูกสุดต่อวันต่อรอบใน `history/` และเที่ยวที่ถูกสุด `history_top_n` เที่ยว (ค่าเริ่มต้น 5) ใน `flights/` เพื่อเทียบสายการบินและสนามบิน (BKK vs DMK) ย้อนหลังได้ ประมาณ 3 route × ~110 วัน × 3 รอบ ≈ 1,000 แถว/วันใน `history/` (~35 MB/ปี) และ ≤ 5,000 แถว/วันใน `flights/` (~150 MB/ปี; จำนวนวันจะลดลงเองเมื่อวันออกเดินทางผ่านไป)

**กติกาเก็บข้อมูล (ตัดสินใจ 6 ธ.ค. 2026): ไม่ลบประวัติ**

- `history/` และ `flights/` เป็นแบบเขียนต่อท้ายเท่านั้น ห้ามลบหรือแก้ราคาในแถวเดิม
- ทุกแถวมี `search` = `Route.search_key` เช่น `BKK/DMK>KIX|stops:0|economy|adults:1|THB` บอกว่าค้นด้วยสนามบินและตัวกรองอะไร เปลี่ยน config แล้วไม่ต้องลบข้อมูลเก่า: dashboard, ราคาต่ำสุดที่เคยเจอ และ alert เทียบเฉพาะแถวที่ `search` ตรงกับ config ตอนนี้ (baseline ของ alert เก็บ `search` ไว้ด้วย ถ้าไม่ตรงจะเริ่ม baseline ใหม่)
- แถวที่รู้ว่าผิดให้ใส่ `quality=invalid:<เหตุผล>` แทนการลบ เช่น `invalid:google-error-13` (รอบที่ runner ของ GitHub โดน Google ปฏิเสธแต่บันทึกเป็น empty) แถวเหล่านี้ไม่ถูกนำไปใช้ แต่ยังอยู่ให้ตรวจย้อนหลัง
- ไฟล์ที่เขียนด้วยคอลัมน์ชุดเก่าจะถูกเพิ่มคอลัมน์ใหม่ (ค่าว่าง) ตอนเขียนครั้งถัดไป ไม่ทิ้งแถวเดิม
- ถ้าจำเป็นต้องย้ายข้อมูลจริงๆ (เช่น repo ใหญ่เกิน) ให้ย้ายไป `data/archive/` และบอกเจ้าของก่อน ห้ามลบ
- `latest/` เป็น snapshot เขียนทับได้ (ไม่ใช่ประวัติ) แต่ละวันเก็บ `search` ไว้ด้วย วันที่ `search` ไม่ตรง config จะไม่ขึ้นใน dashboard จนกว่าจะค้นใหม่

| ไฟล์ | เนื้อหา | วิธีเขียน |
| --- | --- | --- |
| `data/history/{route}/{YYYY-MM}.csv` | 1 แถวต่อ (รอบ, วันออกเดินทาง): `observed_at, depart_date, min_price, currency, airline, stops, duration_min, dep_time, arr_time, n_results, price_level, status, tab_price, search, quality` (`min_price` = ราคาแท็บ Cheapest ถ้าต่ำกว่า, `tab_price` ว่างถ้าไม่ได้ใช้) | append เท่านั้น, แยกไฟล์ตามเดือนที่เก็บ |
| `data/flights/{route}/{YYYY-MM}.csv` | `history_top_n` แถวต่อ (รอบ, วันออกเดินทาง): `observed_at, depart_date, rank, price, currency, airlines, airline_code, from_airport, to_airport, stops, layovers, dep_time, arr_time, arr_day_offset, duration_min, search, quality` | append เท่านั้น |
| `data/latest/{route}.json` | top N เที่ยวที่ถูกสุดต่อวันออกเดินทาง พร้อมรายละเอียด segment และ `checked_at` | เขียนทับเฉพาะวันที่ค้นสำเร็จ |
| `data/state.json` | ราคาต่ำสุดเท่าที่เคยเจอต่อ route, alert ที่ส่งแล้ว (กันส่งซ้ำ), สถานะรอบล่าสุด | เขียนทับ |
| `site/data/*.json` | ข้อมูลสรุปที่ dashboard ใช้ (ดูหัวข้อ Dashboard) | สร้างตอน build ไม่ commit (ใส่ `.gitignore`) |

เวลาเก็บเป็น ISO 8601 เวลาไทย (`+07:00`) ทุกแถวของรอบเดียวกันใช้ `observed_at` เป็นเวลาเริ่มรอบ ราคาเป็นจำนวนเต็มหน่วยบาท `arr_time` ที่ถึงวันถัดไปเขียนเป็น `17:00+1` แถวที่ค้นไม่สำเร็จยังบันทึกไว้ด้วย `status=error` และ `min_price` ว่าง เพื่อให้เห็นช่วงที่ scraper พัง ไฟล์ถูกเขียนทีละวันระหว่างรอบ ถ้า job โดน timeout กลางทาง ข้อมูลที่ค้นแล้วจะไม่หาย

## GitHub Actions workflow

ไฟล์เดียว `.github/workflows/track.yml` รันวันละ 3 รอบตามเวลาไทย 06:40, 13:20, 21:10 (cron ของ GitHub เป็น UTC และมักรันช้ากว่าเวลาที่ตั้ง จึงเลี่ยงนาทีที่ 0)

```yaml
name: track
on:
  schedule:
    - cron: "40 23 * * *"   # 06:40 BKK
    - cron: "20 6 * * *"    # 13:20 BKK
    - cron: "10 14 * * *"   # 21:10 BKK
  workflow_dispatch:
    inputs:
      route: { description: "route key (ว่าง = ทุก route)", required: false }
      dry_run: { type: boolean, default: false }
  push:
    paths: ["site/**", "tracker/build.py"]   # แก้หน้าเว็บแล้ว deploy ใหม่โดยไม่ scrape

concurrency: { group: track, cancel-in-progress: false }
permissions: { contents: write, pages: write, id-token: write }
```

Job `test`: `ruff check` + `pytest` (ไม่เรียก Google จริง)

Job `plan` (`needs: test`, ข้ามเมื่อ trigger เป็น `push`): `python -m tracker routes [--route X]` ส่งรายชื่อ route เป็น JSON ให้ matrix

Job `scrape` — **1 job ต่อ 1 route รันพร้อมกันบนคนละ runner** (`strategy.matrix`, `fail-fast: false`), `timeout-minutes: 45` (route ยาวสุด 151 วัน × ราว 9 วินาที ≈ 23 นาที):

1. checkout → setup uv → `uv sync --frozen`
2. `uv run python -m tracker scrape --route X --summary-out summaries/summary-X.json [--dry-run]` เขียนสรุปผลลงไฟล์แทน `state.json` เพราะหลาย job ใช้ `state.json` ร่วมกันไม่ได้ job จะล้ม (exit 1) เฉพาะเมื่อค้นสำเร็จไม่ถึงครึ่ง ส่วน route ที่ยังไม่มีเที่ยวบินขายเลยไม่นับว่าล้ม
3. อัปโหลดสรุปผลเป็น artifact
4. commit เฉพาะ `data/history/X/`, `data/flights/X/` กับ `data/latest/X.json` ด้วยข้อความ `data: X 2026-12-06 21:10 (+151 rows)` แล้ว `git pull --rebase && git push` (ลองใหม่ได้ 5 ครั้ง) แต่ละ job แตะคนละไฟล์จึง rebase ไม่ชนกัน ขั้นนี้ใส่ `if: ${{ !cancelled() }}` ข้อมูลที่ค้นได้ก่อนพังจึงยังถูก commit (แต่ถ้า job โดน timeout GitHub จะข้ามทุกขั้นที่เหลือ ข้อมูลของรอบนั้นจะหาย)

Job `finalize` (`needs: [plan, scrape]`, รันแม้บาง route ล้ม):

1. checkout `main` ล่าสุด (มีข้อมูลที่ทุก route เพิ่ง push) แล้วดาวน์โหลดสรุปผลทุก route
2. `python -m tracker finalize` รวมสรุปผลเป็น `state.json` → `last_run` และคิดสถานะรวม (`down` ถ้าค้นสำเร็จไม่ถึงครึ่ง หรือไม่มี route ไหนมีราคาเลย)
3. `python -m tracker alert` (ใช้ secrets `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`) ส่ง `--scrape-failed` ถ้ามี scrape job ไหนล้ม
4. commit `data/state.json`

Job `deploy` (`needs: [test, finalize]`, `if: ${{ !cancelled() && needs.test.result == 'success' }}`):

1. checkout ด้วย `ref: ${{ github.ref_name }}` เพื่อให้ได้ commit ข้อมูลล่าสุด (ถ้าไม่ใส่ จะได้ commit ที่ทำให้ workflow เริ่ม ซึ่งเป็นข้อมูลเก่า)
2. `uv run python -m tracker build` → สร้าง `site/data/*.json`
3. `actions/upload-pages-artifact` จาก `site/` → `actions/deploy-pages` (ถ้า Pages ตอบว่า "Deployment failed" จะรอ 60 วินาทีแล้วลองใหม่ 1 ครั้ง)

ล็อก concurrency แยกตาม job: `scrape-{route}` (route เดียวกันรันทีละรอบ), `finalize`, `pages` push โค้ดจึง test และ deploy ได้ทันทีโดยไม่ต้องรอ scrape

ต้องตั้งใน repo: Settings → Pages → Source = GitHub Actions และใส่ secrets ของ Telegram ถ้า scrape ล้มหรือถูกข้าม deploy ยังต้องรันได้จากข้อมูลเดิม (เงื่อนไข `!cancelled()` ข้างบน) แต่ถ้า test ตกจะไม่ deploy

commit ที่ bot push ด้วย `GITHUB_TOKEN` จะไม่ trigger workflow ซ้ำ จึงไม่เกิด loop

## Dashboard (GitHub Pages)

เว็บ static หน้าเดียวที่ `https://<user>.github.io/<repo>/` ใช้ hash routing (`#/cnx-fuk`) อ่าน JSON ใน `site/data/` แสดงราคาเป็นบาทมีคอมมา เวลาเป็นเวลาไทย และใช้บนมือถือได้

| หน้า | สิ่งที่แสดง |
| --- | --- |
| **Overview** `#/` | การ์ดต่อ route: ราคาถูกสุดตอนนี้ + วันออกเดินทาง, ต่ำสุดเท่าที่เคยเจอ + เจอเมื่อไหร่, sparkline 30 วัน, เวลาเช็คล่าสุด, แถบสถานะ scraper (ปกติ / พังบางส่วน / พัง) |
| **Route** `#/{route}` | (1) กราฟแท่งราคาล่าสุดต่อวันออกเดินทางทั้งช่วง (แกน X = วันออกเดินทาง, สี = ถูก/ปกติ/แพง เทียบกับทั้ง route, เส้นประ = target\_price) คลิกแท่งเปิดหน้าวันนั้น; (2) กราฟเส้นราคาต่ำสุดของ route ในแต่ละวันที่เก็บ; (3) ตาราง 10 วันที่ถูกที่สุดตอนนี้ |
| **วันออกเดินทาง** `#/{route}/{date}` | กราฟราคาของวันนี้ตามเวลาที่เก็บ, ตารางเที่ยวบินล่าสุด (สายการบิน, เวลาออก/ถึง, stops, เมืองต่อเครื่อง, ระยะเวลา, ราคา), ปุ่มเปิด Google Flights |

รายละเอียดที่ทำจริง:

- สีของแท่งราคาใช้ชุดสี diverging เทียบกับทุกวันในช่วงของ route: น้ำเงิน = ถูก (≤ percentile 25), เทา = ปกติ, แดง = แพง (≥ percentile 75) มี legend บอกช่วงราคา และ tooltip บอกระดับเป็นคำ เพราะเทากับแดงแยกกันยากสำหรับคนตาบอดสีในโหมดมืด
- กราฟแท่งบนมือถือเลื่อนแนวนอนได้ (กว้างอย่างน้อย 7px ต่อวัน) และมีตารางทุกวันใต้กราฟ (`ดูเป็นตาราง`)
- แถบสถานะ scraper มีจุดสีพร้อมข้อความเสมอ ถ้ารอบล่าสุดเก่ากว่า 14 ชม. จะขึ้นว่าไม่ได้เช็คนาน
- รองรับโหมดมืดตาม `prefers-color-scheme`
- Chart.js 4.4.1 จาก jsDelivr

ไฟล์ที่ `build` สร้าง:

- `site/data/index.json` — สรุปทุก route + สถานะรอบล่าสุด
- `site/data/{route}/calendar.json` — ราคาล่าสุดต่อวันออกเดินทาง
- `site/data/{route}/trend.json` — ราคาต่ำสุดของ route ต่อวันที่เก็บ
- `site/data/{route}/dates/{date}.json` — ประวัติราคาของวันนั้น + เที่ยวบินล่าสุด

ลิงก์ Google Flights ใช้ URL ที่ fast-flights สร้าง (ถ้ามี) หรือ `https://www.google.com/travel/flights?q=Flights%20from%20CNX%20to%20FUK%20on%202027-03-12%20oneway`

## แจ้งเตือน (Telegram)

ส่งผ่าน Telegram Bot API หลัง scrape ทุกรอบ รวมทุก alert ของรอบไว้ในข้อความเดียว ถ้าไม่ได้ตั้ง secrets ให้ข้ามโดยไม่ error

> รายละเอียดการแจ้งเตือนจะคุยกันอีกทีตอนทำ M4 ข้างล่างนี้เป็นสิ่งที่ตกลงกันไว้แล้ว

| Rule | เงื่อนไข | ตัวอย่าง |
| --- | --- | --- |
| `new_low` | ราคาถูกสุดของรอบต่ำกว่าต่ำสุดเท่าที่เคยเจอของ route (ตอนนี้ `min_drop_pct: 0` คือต่ำกว่าแม้แค่บาทเดียวก็แจ้ง) เทียบเฉพาะวันออกเดินทางที่ยังไม่ผ่านไป | ต่ำสุดใหม่ ฿8,100 (เดิม ฿8,188) |
| `target_price` | ใช้เมื่อตั้ง `alert.target_price` เท่านั้น: เที่ยวที่ผ่านตัวกรองราคา ≤ เป้า | CNX→FUK ฿5,850 · ศ. 12 มี.ค. 27 · FD+VZ · 1 stop |
| `scraper_down` | สถานะรอบเป็น `down` หรือ workflow ล้ม | scraper ได้ผล 12/151 วัน |

- รอบแรกที่ยังไม่มีประวัติ แจ้ง `new_low` ได้เลย
- ข้อความแสดงแค่วันที่ถูกที่สุด 1 วัน แล้วต่อท้ายว่ามีอีกกี่วันที่เข้าเงื่อนไข เช่น "และอีก 39 วันที่ต่ำกว่าเป้า" ส่วนรายละเอียดให้ไปดูที่ dashboard

กันส่งซ้ำ: `target_price` ของวันออกเดินทางเดิมแจ้งซ้ำเมื่อราคาลดลงอีกเท่านั้น, `scraper_down` แจ้งได้วันละครั้ง (บันทึกใน `data/state.json`) ทุกข้อความแนบลิงก์หน้าวันนั้นใน dashboard และลิงก์ Google Flights

การทำงานจริง (`tracker/alerts.py` + `tracker/telegram.py`):

- ขั้น `alert` อยู่ใน job `finalize` ซึ่งรันหลัง scrape ทุก route แม้บาง route จะล้ม และรันก่อนขั้น commit state เพื่อให้ state กันส่งซ้ำถูก commit ไปด้วย ถ้ามี scrape job ไหนล้มจะส่ง `--scrape-failed` เข้ามา
- `data/state.json` เก็บ `routes.{key}.low` (ราคาต่ำสุดที่ใช้เทียบ), `routes.{key}.target_sent` (ราคาที่แจ้งไปแล้วต่อวันออกเดินทาง) และ `alerts.scraper_down_date`
- ถ้าวันออกเดินทางของราคาต่ำสุดเดิมผ่านไปแล้ว ระบบจะตั้งค่าเทียบใหม่จากราคาปัจจุบันโดยไม่แจ้ง
- ถ้าส่ง Telegram ไม่สำเร็จจะไม่บันทึก state รอบถัดไปจึงส่งใหม่ ถ้ายังไม่ได้ตั้ง secrets จะพิมพ์ข้อความลง log แล้วบันทึก state ตามปกติ
- ลิงก์ dashboard สร้างจาก `GITHUB_REPOSITORY` หรือกำหนดเองผ่าน `DASHBOARD_URL`
- สั่งดูข้อความโดยไม่ส่งได้ด้วย `uv run python -m tracker alert --dry-run`

## โครงสร้างโปรเจกต์และ testing

```
FlightPriceTracker/
├─ .github/workflows/track.yml
├─ config/routes.yaml
├─ tracker/
│  ├─ __main__.py     # CLI: scrape | alert | build  (--route, --dry-run)
│  ├─ config.py       # Pydantic schema ของ routes.yaml
│  ├─ source.py       # ห่อ fast-flights (จุดเดียวที่ import library)
│  ├─ scrape.py       # วนวันที่, delay, retry, health
│  ├─ storage.py      # อ่าน/เขียน data/
│  ├─ alerts.py, telegram.py
│  └─ build.py        # data/ → site/data/
├─ site/ (index.html, app.js, style.css)
├─ data/ (history/, flights/, latest/, state.json)
├─ tests/ (fixtures/)
├─ pyproject.toml, uv.lock
└─ README.md
```

รันบนเครื่องตัวเองได้เหมือนใน Actions: `uv run python -m tracker scrape --route cnx-fuk` แล้ว `python -m http.server -d site` เพื่อดู dashboard

Testing (pytest, ไม่เรียก Google จริง):

- `source` — mock fast-flights แล้วตรวจการแปลงผล รวมกรณีฟิลด์หายและผลว่าง
- `scrape` — สร้างรายการวันถูก (ตัดวันอดีต, กรอง weekdays), เคารพ `MAX_REQUESTS_PER_RUN`, หยุดเมื่อล้มติดกัน 5 ครั้ง
- `alerts` — ทุก rule + กันส่งซ้ำ
- `build` — จาก fixture data ได้ JSON ตาม schema
- CI รัน `ruff` + `pytest` ทุก push ที่แก้โค้ด ถ้าตก ห้าม deploy

## Milestones

1. **M1 Scraper** — `scrape --route cnx-fuk` บนเครื่องตัวเองได้ราคาครบทุกวันในช่วง และเขียน `data/` ถูก format
2. **M2 Actions** — workflow รันตาม cron และ commit ข้อมูลเองต่อเนื่อง 3 วันโดยไม่โดนบล็อก
3. **M3 Dashboard** — 3 หน้าตาม spec ขึ้น GitHub Pages และเปิดบนมือถือได้
4. **M4 Alerts** — Telegram ส่งครบ 3 rule และไม่ส่งซ้ำ
5. **M5 Route ที่ 2** — เปิด `bkk-kix` ด้วยการแก้ YAML อย่างเดียว แล้วขึ้น dashboard อัตโนมัติ

**Phase 2 (ยังไม่ทำ)**

- ขากลับ: เพิ่ม route FUK → CNX แล้วให้ dashboard จับคู่ไป+กลับที่รวมกันถูกที่สุดตามจำนวนคืนที่กำหนด
- ค้นแบบแยกขา เช่น CNX → DMK + DMK → FUK
- สรุปรายสัปดาห์ทาง Telegram

**ตัดสินใจแล้ว (6 ธ.ค. 2026)**

- CNX→FUK ออกเดินทาง 1 ม.ค.–31 พ.ค. 2027 ทุกวัน ผู้ใหญ่ 1 คน
- ไม่ตั้งราคาเป้า เป้าหมายคือหาราคาที่ถูกที่สุด จึงแจ้งเตือนจาก `new_low` เป็นหลัก
- ใช้ `fast-flights` 3.1.0 ตัวหลัก เพราะได้เงินบาท ได้ผลครบ และใช้เวลาประมาณ 1 วินาทีต่อ request ยังไม่ต้องลอง `faster-flights`

**คำถามที่ยังเปิด**

- รายละเอียดการแจ้งเตือน (คุยกันตอน M4)
- runner ของ GitHub โดน Google ตอบ error 13 แทนผลค้นหา (6 ธ.ค. 2026, ดูหัวข้อ scraper) **จึงย้าย job `scrape` ไปรันบน self-hosted runner ที่บ้าน** (`runs-on: [self-hosted, home-ip]`) ส่วน test / plan / finalize / deploy ยังรันบน `ubuntu-latest`
  - runner ชื่อ `home-pc` (Windows) ติดตั้งที่ `D:/actions-runner/flight` เปิดด้วย Task Scheduler ชื่อ "GitHub runner - FlightPriceTracker" ทุกครั้งที่ login (ไม่มีสิทธิ์ admin จึงไม่ได้ลงเป็น service) ไฟล์ `.path` ของ runner ใส่ Git Bash ไว้หน้า PATH และ job ตั้ง `shell: bash`
  - ใน workflow ใช้ `TZ=UTC-7` แทน `TZ=Asia/Bangkok` เพราะ Git Bash ไม่มีฐานข้อมูล timezone
  - มี runner ตัวเดียว route จึงรันต่อกันทีละ job (ยิง request จาก IP บ้านทีละ route) ถ้าเครื่องปิด job จะรอคิวได้ถึง 24 ชม. แล้ว GitHub ยกเลิก
  - repo เป็น public: ตั้ง "Require approval for all outside collaborators" สำหรับ workflow จาก fork PR และ workflow ไม่มี trigger `pull_request` ห้ามเพิ่ม trigger นี้ให้ job ที่รันบน self-hosted runner
  - ถอนการติดตั้ง: ลบ task ใน Task Scheduler, `D:/actions-runner/flight/config.cmd remove --token <token จาก Settings → Actions → Runners>` แล้วลบโฟลเดอร์

## Sources

- [fast-flights (GitHub)](https://www.github.com/AWeirdDev/flights)
- [fast-flights docs](https://aweirddev.github.io/flights)
- [GitHub plans: Pages ใน repo public](https://docs.github.com/en/get-started/learning-about-github/githubs-plans)
- [GitHub Actions billing](https://docs.github.com/en/actions/reference/usage-limits-billing-and-administration)
- [Git scraping — Simon Willison](https://simonwillison.net/2020/Oct/9/git-scraping/)
