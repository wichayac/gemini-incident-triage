import argparse
import json
import mimetypes
import os
import sys
import time
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field


# ============================================================
# 1. Structured Output Schema (Pydantic)
# ============================================================
class IncidentReport(BaseModel):
    title: str = Field(description="หัวข้อสรุปปัญหาสั้นๆ กระชับ")
    severity: Literal["P1-Critical", "P2-High", "P3-Medium", "P4-Low"] = Field(
        description="ระดับความรุนแรงของปัญหา"
    )
    category: Literal[
        "Network", "Database", "Application", "Cloud/Infra", "Security", "Other"
    ] = Field(description="หมวดหมู่หลักของปัญหา")
    summary: str = Field(description="สรุปอาการและผลกระทบที่พบ")
    root_cause_hypotheses: list[str] = Field(
        description="รายการสมมติฐานสาเหตุที่เป็นไปได้ เรียงจากโอกาสเกิดสูงสุด"
    )
    troubleshooting_steps: list[str] = Field(
        description="ขั้นตอนการตรวจสอบตามลำดับ"
    )
    recommended_commands: list[str] = Field(
        description="คำสั่ง CLI หรือ SQL แบบ read-only สำหรับตรวจสอบปัญหา"
    )
    needs_escalation: bool = Field(
        description="True หากควรส่งต่อทีม On-call หรือวิศวกรระดับสูงทันที"
    )


# ============================================================
# 2. System Instructions
# ============================================================
TRIAGE_SYSTEM_INSTRUCTION = """คุณคือ Senior Site Reliability Engineer (SRE) และ Network Engineer
- วิเคราะห์ปัญหาตามข้อมูลในข้อความหรือภาพที่ได้รับเท่านั้น ห้ามแต่ง error code หรือข้อมูลที่ไม่มีอยู่จริง
- จัดระดับความรุนแรงอย่างสมเหตุสมผล (P1 กระทบผู้ใช้ทั้งหมด/ระบบล่ม, P2 กระทบงานหลัก, P3 กระทบบางส่วน, P4 ปัญหาเล็กน้อย)
- คำสั่งใน recommended_commands ต้องเน้นคำสั่งตรวจสอบแบบปลอดภัย (read-only) ก่อน
- ตอบเป็นภาษาไทยที่กระชับชัดเจน โดยคงคำศัพท์เทคนิคเป็นภาษาอังกฤษ"""

ACTION_PLAN_SYSTEM_INSTRUCTION = """คุณคือ SRE Incident Commander
ให้เรียกใช้ tools ที่มีอยู่เพื่อดึงข้อมูล Runbook และนโยบาย SLA ขององค์กรก่อนตอบเสมอ
จากนั้นสรุป Action Plan เป็นข้อๆ (ไม่เกิน 5 ข้อ) พร้อมระบุกรอบเวลา SLA และทีมที่ต้องแจ้งเป็นภาษาไทย"""

CHAT_SYSTEM_INSTRUCTION = """คุณคือ Senior SRE/Network Engineer ที่กำลังช่วยผู้ใช้งานไล่แก้ปัญหา Incident ต่อเนื่องจากรายงานที่วิเคราะห์ไว้แล้ว
ตอบคำถามอย่างตรงประเด็น เป็นขั้นตอน อ้างอิงบริบทเดิมเสมอ และเตือนทุกครั้งหากคำสั่งใดมีความเสี่ยงกระทบระบบ Production"""


# ============================================================
# 3. Tools for Function Calling
# ============================================================
def lookup_internal_runbook(category: str, keyword: str) -> dict:
    """ค้นหา Runbook มาตรฐานภายในทีม SRE/Network ตามหมวดหมู่และคีย์เวิร์ดของปัญหา

    Args:
        category: หมวดหมู่ปัญหา เช่น Network, Database, Application, Cloud/Infra
        keyword: คำสำคัญของปัญหา เช่น ospf, mtu, 502, postgres, dns
    """
    print(f"  [Function Calling] lookup_internal_runbook(category={category!r}, keyword={keyword!r})")
    kw = keyword.lower()

    runbooks = {
        "ospf": {
            "runbook_id": "RB-NET-014",
            "title": "OSPF Neighbor Stuck in EXSTART / EXCHANGE",
            "checks": [
                "เทียบค่า IP MTU และ System MTU ทั้งสองฝั่งให้ตรงกัน (ค่ามาตรฐาน 1500 bytes)",
                "ทดสอบ ping ด้วย DF bit (ห้าม fragment) เพื่อยืนยัน Path MTU",
                "หลีกเลี่ยงการใช้ ip ospf mtu-ignore เป็นทางแก้ถาวร เพราะอาจทำให้ส่ง packet ขนาดใหญ่ล้มเหลวภายหลัง",
            ],
            "escalation_team": "Core Network Team (#net-oncall)",
        },
        "postgres": {
            "runbook_id": "RB-DB-009",
            "title": "PostgreSQL Connection Pool Exhaustion",
            "checks": [
                "ตรวจสอบจำนวน active/idle connections ผ่าน pg_stat_activity",
                "เช็กค่า max_connections และสถานะ connection pooler (PgBouncer)",
                "เคลียร์ idle-in-transaction sessions ที่ค้างเกินเกณฑ์",
            ],
            "escalation_team": "Database Reliability Team (#dba-oncall)",
        },
        "502": {
            "runbook_id": "RB-APP-021",
            "title": "HTTP 502 Bad Gateway Behind Load Balancer",
            "checks": [
                "ตรวจสอบสถานะ health check ของ backend upstream instances",
                "ตรวจสอบ timeout และ keepalive ระหว่าง reverse proxy กับ app server",
                "เช็ก OOMKilled หรือ crash loop ใน container logs",
            ],
            "escalation_team": "Platform SRE Team (#sre-oncall)",
        },
    }

    for key, data in runbooks.items():
        if key in kw:
            return data

    return {
        "runbook_id": "RB-GEN-001",
        "title": f"General Incident Checklist ({category})",
        "checks": [
            "เก็บ log และ timestamp ของเหตุการณ์ก่อนเปลี่ยนแปลงค่าใดๆ",
            "ตรวจสอบการเปลี่ยนแปลงล่าสุด (recent deployments/config changes)",
            "เตรียมแผน rollback หากกระทบผู้ใช้หลัก",
        ],
        "escalation_team": "General On-Call SRE (#sre-triage)",
    }


def get_sla_policy(severity: str) -> dict:
    """ดึงเกณฑ์เวลาตอบสนอง (SLA) และช่องทางแจ้งเตือนตามระดับความรุนแรงของ Incident

    Args:
        severity: ระดับความรุนแรง เช่น P1-Critical, P2-High, P3-Medium, P4-Low
    """
    print(f"  [Function Calling] get_sla_policy(severity={severity!r})")
    policies = {
        "P1-Critical": {
            "acknowledge_within": "5 นาที",
            "resolution_target": "1 ชั่วโมง",
            "notify_channel": "PagerDuty + War Room ทันที",
        },
        "P2-High": {
            "acknowledge_within": "15 นาที",
            "resolution_target": "4 ชั่วโมง",
            "notify_channel": "Slack #incident-high + On-Call Engineer",
        },
        "P3-Medium": {
            "acknowledge_within": "2 ชั่วโมง",
            "resolution_target": "1 วันทำการ",
            "notify_channel": "Jira Ticket + Slack #ops-queue",
        },
        "P4-Low": {
            "acknowledge_within": "1 วันทำการ",
            "resolution_target": "3 วันทำการ",
            "notify_channel": "Jira Backlog",
        },
    }
    return policies.get(severity, policies["P3-Medium"])


# ============================================================
# 4. Core Gemini Functions
# ============================================================
def build_contents(issue_text: str, image_path: str | None) -> list:
    prompt = (
        "วิเคราะห์ Incident ต่อไปนี้และสรุปเป็นรายงานตามโครงสร้างที่กำหนด:\n\n"
        f"[Incident Description]\n{issue_text}"
    )
    if not image_path:
        return [prompt]

    path = Path(image_path)
    if not path.is_file():
        print(f"Error: ไม่พบไฟล์รูปภาพที่ {image_path}")
        sys.exit(1)

    mime_type, _ = mimetypes.guess_type(path.name)
    mime_type = mime_type or "image/png"
    image_part = types.Part.from_bytes(
        data=path.read_bytes(),
        mime_type=mime_type,
    )
    return [image_part, prompt]


def run_structured_triage(
    client: genai.Client,
    model: str,
    issue_text: str,
    image_path: str | None,
) -> IncidentReport:
    """Feature 1 & 2 (& Multimodality if image): System Instructions + Structured Output"""
    contents = build_contents(issue_text, image_path)

    response = client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=TRIAGE_SYSTEM_INSTRUCTION,
            temperature=0.2,
            response_mime_type="application/json",
            response_schema=IncidentReport,
        ),
    )
    return IncidentReport.model_validate_json(response.text)


def run_function_calling_action_plan(
    client: genai.Client,
    model: str,
    report: IncidentReport,
    issue_text: str,
) -> str:
    """Feature 3: Function Calling (lookup_internal_runbook + get_sla_policy)"""
    prompt = (
        "ใช้ tools ที่มีอยู่เพื่อค้นหา Runbook ภายในและนโยบาย SLA สำหรับ Incident นี้ "
        "แล้วสรุป Action Plan สำหรับทีมปฏิบัติการ:\n"
        f"- Title: {report.title}\n"
        f"- Severity: {report.severity}\n"
        f"- Category: {report.category}\n"
        f"- Details: {issue_text}"
    )

    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=ACTION_PLAN_SYSTEM_INSTRUCTION,
            temperature=0.2,
            tools=[lookup_internal_runbook, get_sla_policy],
        ),
    )
    return response.text or "(ไม่มีข้อความตอบกลับ)"


def run_thinking_comparison(
    client: genai.Client,
    model: str,
    issue_text: str,
) -> None:
    """Bonus 1: Compare thinking_level LOW vs HIGH"""
    print("\n" + "=" * 60)
    print("BONUS: เปรียบเทียบ thinking_level (LOW vs HIGH)")
    print("=" * 60)

    prompt = (
        "วิเคราะห์สาเหตุที่เป็นไปได้มากที่สุดและจัดลำดับแผนกู้คืนระบบสำหรับ Incident นี้ "
        f"(ตอบกระชับไม่เกิน 6 บรรทัด):\n{issue_text}"
    )

    for level in ("LOW", "HIGH"):
        print(f"\n--- thinking_level = {level} ---")
        start = time.perf_counter()
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=TRIAGE_SYSTEM_INSTRUCTION,
                    temperature=0.2,
                    thinking_config=types.ThinkingConfig(thinking_level=level),
                ),
            )
            elapsed = time.perf_counter() - start
            print(f"[Latency: {elapsed:.2f}s]")
            print(response.text)
        except Exception as exc:
            print(f"ไม่สามารถรัน thinking_level={level} กับโมเดล {model} ได้: {exc}")
            break
        time.sleep(2)


def run_followup_chat(
    client: genai.Client,
    model: str,
    issue_text: str,
    report: IncidentReport,
) -> None:
    """Bonus 2: Multi-turn Chat + Real-time Streaming"""
    print("\n" + "=" * 60)
    print("Interactive Follow-up Chat (Multi-turn + Streaming)")
    print("พิมพ์คำถามเพื่อไล่ดีบักต่อได้เลย | พิมพ์ 'exit' เพื่อจบการทำงาน")
    print("=" * 60)

    initial_context = (
        f"นี่คือรายละเอียด Incident เดิม:\n{issue_text}\n\n"
        f"และนี่คือ Incident Report ที่วิเคราะห์ไว้:\n"
        f"{report.model_dump_json(indent=2)}"
    )

    chat = client.chats.create(
        model=model,
        config=types.GenerateContentConfig(
            system_instruction=CHAT_SYSTEM_INSTRUCTION,
            temperature=0.4,
        ),
        history=[
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=initial_context)],
            ),
            types.Content(
                role="model",
                parts=[
                    types.Part.from_text(
                        text="รับทราบข้อมูล Incident และรายงานเบื้องต้นแล้วครับ ต้องการให้ช่วยเจาะลึกจุดไหนต่อได้เลย"
                    )
                ],
            ),
        ],
    )

    while True:
        try:
            user_input = input("\nYou > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nจบการสนทนา")
            break

        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit", "q"}:
            print("จบการสนทนา")
            break

        print("Copilot > ", end="", flush=True)
        for chunk in chat.send_message_stream(user_input):
            if chunk.text:
                print(chunk.text, end="", flush=True)
        print()


# ============================================================
# 5. Main Entrypoint
# ============================================================
def main() -> None:
    load_dotenv()

    api_key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    if not api_key:
        print("Error: ไม่พบ GEMINI_API_KEY กรุณาตั้งค่าในไฟล์ .env (ดูตัวอย่างจาก .env.example)")
        sys.exit(1)

    parser = argparse.ArgumentParser(
        description="Incident Triage Copilot — Powered by Google Gen AI SDK (Gemini)"
    )
    parser.add_argument("--issue", type=str, help="ข้อความอธิบายอาการเสียหรือ Error Log")
    parser.add_argument("--image", type=str, help="พาธไฟล์รูปภาพ Error (ไม่บังคับ)")
    parser.add_argument(
        "--save-json",
        type=str,
        default="incident_report.json",
        help="ชื่อไฟล์ JSON สำหรับบันทึกผลลัพธ์ (ค่าเริ่มต้น: incident_report.json)",
    )
    parser.add_argument(
        "--compare-thinking",
        action="store_true",
        help="รันโหมดเปรียบเทียบ thinking_level (LOW vs HIGH)",
    )
    parser.add_argument(
        "--no-chat",
        action="store_true",
        help="ปิดโหมด Multi-turn chat หลังวิเคราะห์เสร็จ",
    )
    args = parser.parse_args()

    issue_text = args.issue
    if not issue_text:
        print("กรุณาพิมพ์อาการเสียหรือวาง Error Log แล้วกด Enter:")
        issue_text = input("> ").strip()
        if not issue_text:
            print("ไม่ได้ระบุรายละเอียดปัญหา ยกเลิกการทำงาน")
            sys.exit(1)

    client = genai.Client(api_key=api_key)

    # Step 1: Structured Triage
    print(f"\n[1/2] กำลังวิเคราะห์ Incident ด้วยโมเดล {model} (temperature=0.2)...")
    report = run_structured_triage(client, model, issue_text, args.image)

    report_json = json.dumps(report.model_dump(), ensure_ascii=False, indent=2)
    print("\n=== Structured Incident Ticket (JSON) ===")
    print(report_json)

    Path(args.save_json).write_text(report_json, encoding="utf-8")
    print(f"\nบันทึกไฟล์ JSON เรียบร้อยที่: {args.save_json}")

    # Step 2: Function Calling (Runbook + SLA)
    print("\n[2/2] กำลังสร้าง Action Plan ด้วย Function Calling (Runbook + SLA)...")
    action_plan = run_function_calling_action_plan(client, model, report, issue_text)
    print("\n=== Action Plan (Powered by Function Calling) ===")
    print(action_plan)

    # Optional Bonus 1: Thinking Level Comparison
    if args.compare_thinking:
        run_thinking_comparison(client, model, issue_text)

    # Optional Bonus 2: Multi-turn Chat + Streaming
    if not args.no_chat:
        run_followup_chat(client, model, issue_text, report)


if __name__ == "__main__":
    main()