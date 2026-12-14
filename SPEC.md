# SPEC.md — Incident Triage Copilot

## 1. Problem & Goal
เมื่อเกิดปัญหาด้านระบบเครือข่าย (Network) หรือซอฟต์แวร์ ผู้ดูแลระบบมักได้รับข้อมูลแจ้งเหตุแบบไม่เป็นระเบียบ เช่น ข้อความแชต สกรีนช็อต Error หรือ Log สั้นๆ ทำให้เสียเวลาจัดระดับความรุนแรงและค้นหาวิธีแก้ไข

**Incident Triage Copilot** เป็นแอปพลิเคชัน CLI ที่พัฒนาด้วย **Google Gen AI SDK (`google-genai`)** เพื่อรับข้อความอาการเสีย (และภาพหน้าจอ Error แบบไม่บังคับ) แล้ววิเคราะห์ออกมาเป็น Incident Ticket ในรูปแบบ JSON ที่นำไปส่งต่อระบบ Ticketing/Automation ได้ พร้อมตรวจสอบเอกสารอ้างอิงล่าสุดผ่าน Google Search และเปิดห้องแชตต่อยอดเพื่อช่วยไล่ดีบักแบบโต้ตอบ

## 2. Input & Output Specification

### Input
1. **Incident Description (Required):** ข้อความอธิบายอาการเสียหรือ Error Log ผ่าน CLI (`--issue` หรือพิมพ์ผ่าน prompt)
2. **Error Screenshot (Optional — Multimodality):** พาธไฟล์รูปภาพหน้าจอ Error (`--image path/to/error.png`)
3. **Interactive Follow-up (Multi-turn Chat):** คำถามเพิ่มเติมจากผู้ใช้หลังได้รับ Ticket เพื่อไล่หาสาเหตุเชิงลึก

### Output
1. **Structured Incident Report (JSON):** แสดงบน Terminal และบันทึกเป็นไฟล์ `incident_report.json` ตาม Schema:
   - `title` (string): หัวข้อปัญหาแบบกระชับ
   - `severity` (enum): `P1-Critical` | `P2-High` | `P3-Medium` | `P4-Low`
   - `category` (enum): `Network` | `Database` | `Application` | `Cloud/Infra` | `Security` | `Other`
   - `summary` (string): สรุปผลกระทบและอาการที่พบ
   - `root_cause_hypotheses` (list[string]): สมมติฐานสาเหตุที่เป็นไปได้ เรียงตามความเป็นไปได้
   - `troubleshooting_steps` (list[string]): ขั้นตอนการตรวจสอบตามลำดับ
   - `recommended_commands` (list[string]): คำสั่ง CLI/SQL ที่ปลอดภัยสำหรับตรวจสอบ (Read-only เป็นหลัก)
   - `needs_escalation` (boolean): ต้องส่งต่อทีมระดับสูงทันทีหรือไม่
2. **Grounded Reference Check (Text + URLs):** สรุปแนวทางแก้ไขจากเอกสารทางการล่าสุดพร้อมแหล่งที่มาผ่าน Google Search Grounding
3. **Streaming Chat Response:** ข้อความตอบกลับแบบ real-time โดยจำบริบทของ Incident เดิม

## 3. System Instruction & Prompt Design

### System Instruction (Triage Role)
> คุณคือ Senior Site Reliability Engineer (SRE) และ Network Engineer ที่มีประสบการณ์สูง
> - วิเคราะห์ปัญหาตามหลักฐานจากข้อความหรือภาพที่ได้รับเท่านั้น ห้ามแต่งชื่อ error code หรือค่า config ขึ้นมาเอง
> - จัดระดับความรุนแรงอย่างสมเหตุสมผล (P1 สำหรับระบบล่มกระทบผู้ใช้ทั้งหมด, P2 กระทบฟีเจอร์หลัก, P3 กระทบบางส่วน, P4 สอบถาม/ปัญหาเล็กน้อย)
> - คำสั่งที่แนะนำใน `recommended_commands` ต้องเน้นคำสั่งตรวจสอบแบบปลอดภัย (read-only) ก่อนคำสั่งที่เปลี่ยนแปลงระบบ
> - ตอบเป็นภาษาไทยที่กระชับ ชัดเจน โดยคงศัพท์เทคนิคเป็นภาษาอังกฤษ

### Prompt Template (Triage)
```text
วิเคราะห์ Incident ต่อไปนี้และสรุปเป็นรายงานตามโครงสร้าง JSON ที่กำหนด:

[Incident Description]
{issue_text}