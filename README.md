# Flight Price Tracker

เช็คราคาตั๋วเที่ยวเดียวจาก Google Flights ด้วย [fast-flights](https://github.com/AWeirdDev/flights) วันละ 3 รอบผ่าน GitHub Actions เก็บประวัติราคาใน `data/` และแสดงผลบน GitHub Pages รายละเอียดทั้งหมดอยู่ใน [Flight Price Tracker — Spec.md](Flight%20Price%20Tracker%20—%20Spec.md)

## เพิ่มหรือแก้เส้นทาง

แก้ [config/routes.yaml](config/routes.yaml) แล้ว commit รอบถัดไปจะค้นเส้นทางนั้นเอง

## รันบนเครื่องตัวเอง

ต้องมี [uv](https://docs.astral.sh/uv/)

```sh
uv sync
uv run python -m tracker scrape --route cnx-fuk             # ค้นทุกวันในช่วง แล้วเขียน data/
uv run python -m tracker scrape --route cnx-fuk --limit 5 --dry-run   # ลอง 5 วัน ไม่เขียนไฟล์
uv run python -m tracker build                              # data/ → site/data/
uv run python -m http.server -d site 8000                   # เปิด http://localhost:8000
uv run pytest
uv run ruff check .
```

ตัวแปรสภาพแวดล้อม:

| ตัวแปร | ค่า default | ความหมาย |
| --- | --- | --- |
| `REQUEST_DELAY_S` | `4-9` | เว้นระหว่าง request แบบสุ่ม (วินาที) |
| `MAX_REQUESTS_PER_RUN` | `200` | เพดานจำนวน request ต่อ 1 คำสั่ง scrape (ใน Actions แยก job ละ route) |

## Runner ที่บ้าน

job `scrape` รันบน self-hosted runner `home-pc` (เครื่องที่บ้าน) เพราะ Google ไม่ตอบผลค้นหาให้ runner ของ GitHub ต้องเปิดเครื่องไว้ช่วง 06:40 / 13:20 / 21:10 ถ้าเครื่องปิด job จะรอในคิวและรันเมื่อเปิดเครื่อง (ไม่เกิน 24 ชม.) รายละเอียดอยู่ใน spec หัวข้อความเสี่ยง
