# Flight Price Tracker

เช็คราคาตั๋วเที่ยวเดียวจาก Google Flights ด้วย [fast-flights](https://github.com/AWeirdDev/flights) โดยสั่งรันเองบนเครื่อง (ไม่มี GitHub Actions และไม่รันตามเวลา) เก็บประวัติราคาใน `data/` และดู dashboard ในเครื่อง รายละเอียดทั้งหมดอยู่ใน [Flight Price Tracker — Spec.md](Flight%20Price%20Tracker%20—%20Spec.md)

## Scrape

ดับเบิลคลิก `scrape.cmd` หรือสั่งจาก PowerShell ให้เปิดหน้าต่าง cmd ใหม่:

```powershell
Start-Process cmd -ArgumentList '/c','D:\Engine\FlightPriceTracker\scrape.cmd'
Start-Process cmd -ArgumentList '/c','D:\Engine\FlightPriceTracker\scrape.cmd --route cnx-fuk --limit 5 --dry-run'
```

หน้าต่างจะแสดงทุกวันที่ค้นพร้อม progress เช่น `[ 30/150  20% eta 20m00s] bkk-kix 2027-01-05 ok  6,530 THB` จากนั้น build ข้อมูล dashboard แล้วค้างหน้าต่างไว้ให้อ่าน args ทั้งหมดส่งต่อให้ `tracker scrape` ไม่ใส่ `--route` = ทุก route ที่เปิดอยู่

scrape.cmd ไม่ commit, ไม่ push, ไม่ส่ง Telegram

## เพิ่มหรือแก้เส้นทาง

แก้ [config/routes.yaml](config/routes.yaml) รอบถัดไปจะค้นเส้นทางนั้นเอง

## คำสั่งอื่น

ต้องมี `.venv` (สร้างด้วย [uv](https://docs.astral.sh/uv/) `uv sync`)

```sh
.venv\Scripts\python -m tracker build                       # data/ → site/data/
.venv\Scripts\python -m http.server -d site 8000            # เปิด http://localhost:8000
.venv\Scripts\python -m tracker alert --dry-run             # ดูข้อความ Telegram โดยไม่ส่ง
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
```

ตัวแปรสภาพแวดล้อม:

| ตัวแปร | ค่า default | ความหมาย |
| --- | --- | --- |
| `REQUEST_DELAY_S` | `4-9` | เว้นระหว่าง request แบบสุ่ม (วินาที) |
| `MAX_REQUESTS_PER_RUN` | `200` | เพดานจำนวน request ต่อ 1 คำสั่ง scrape |
