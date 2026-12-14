# Incident Triage Copilot — Gemini 3 App (GSP1150 Extension)

แอปพลิเคชัน CLI ช่วยวิเคราะห์อาการเสียและ Error Log ด้านระบบเครือข่าย/ซอฟต์แวร์ ต่อยอดจาก Lab **GSP1150 (Introduction to Gemini 3)** โดยใช้ **Google Gen AI SDK (`google-genai`)** พัฒนาตามแนวทาง **Spec-Driven Development** (ออกแบบใน `SPEC.md` ก่อนลงมือเขียนโค้ด)

## ฟีเจอร์จาก Lab GSP1150 ที่นำมาใช้

| ฟีเจอร์ | การประยุกต์ใช้ในแอป |
| :--- | :--- |
| **System Instructions** | กำหนดบทบาท Senior SRE / Network Engineer บังคับไม่ให้แต่ง Error Code เอง และเน้นคำสั่งตรวจสอบแบบ Read-only ก่อน |
| **Structured Output (JSON)** | ใช้ Pydantic schema (`IncidentReport`) + `response_mime_type="application/json"` แปลงข้อความแจ้งเหตุเป็น Incident Ticket JSON ที่นำไปเชื่อมต่อระบบอื่นต่อได้ทันที |
| **Grounding with Google Search** | เปิด `types.Tool(google_search=types.GoogleSearch())` ค้นหาแนวทางแก้ไขและเอกสารทางการล่าสุดพร้อมดึง URL อ้างอิง เพื่อลด Hallucination |
| **Multimodality (Image)** | รองรับการแนบภาพแคปหน้าจอ Error (`--image`) ผ่าน `types.Part.from_bytes()` เพื่อวิเคราะห์ร่วมกับข้อความ |
| **Multi-turn Chat + Streaming (Bonus)** | ใช้ `client.chats.create()` เก็บบริบทของ Incident ที่วิเคราะห์แล้ว และตอบคำถามต่อเนื่องแบบ real-time ด้วย `send_message_stream()` |
| **Thinking Level Comparison (Bonus)** | มีแฟล็ก `--compare-thinking` เทียบคุณภาพคำตอบและ Latency ระหว่าง `thinking_level="LOW"` และ `"HIGH"` |

## เหตุผลการตั้งค่า `temperature`

- **Structured Triage & Search Grounding (`temperature = 0.2`):** งานจัดระดับความรุนแรง (`P1`–`P4`), จำแนกหมวดหมู่ และแนะนำคำสั่ง CLI ต้องการความแม่นยำและความสม่ำเสมอสูง (deterministic) การตั้งค่าต่ำช่วยลดความสุ่มและป้องกันไม่ให้โมเดลสร้างชื่อคำสั่งหรือ flag ที่ไม่มีอยู่จริง
- **Interactive Follow-up Chat (`temperature = 0.4`):** เพิ่มความยืดหยุ่นเล็กน้อยให้การอธิบายและโต้ตอบระหว่างช่วยไล่ดีบักอ่านเป็นธรรมชาติมากขึ้น โดยยังคงความน่าเชื่อถือทางเทคนิค

## ตัวอย่าง Input / Output
![1](1.png)
![2](2.png)
![3](3.png)
![4](4.png)

## วิธีติดตั้งและรันใช้งาน

```bash
# 1. สร้าง Virtual Environment และติดตั้ง Dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. ตั้งค่า Environment Variables (ห้าม commit .env)
cp .env.example .env
# แก้ไข .env และใส่ GEMINI_API_KEY จาก Google AI Studio

# 3. รันแอปพลิเคชัน
python app.py --issue "OSPF neighbor ระหว่าง router r1 กับ r2 ค้างที่สถานะ EXSTART หลังปรับ MTU บน interface eth1"

# (ทางเลือก) รันพร้อมโหมดเปรียบเทียบ thinking_level
python app.py --issue "PostgreSQL ขึ้น FATAL: remaining connection slots are reserved" --compare-thinking
