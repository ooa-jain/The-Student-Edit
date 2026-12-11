"""Excel and CSV exports: one row per response, one column per question."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config, questions as Q

HEAD_FILL = PatternFill("solid", fgColor="0B1F3A")
HEAD_FONT = Font(bold=True, color="FFFFFF")


def _ist(dt):
    if not isinstance(dt, datetime):
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(config.IST).strftime("%Y-%m-%d %H:%M")


async def _questions(db):
    return [d async for d in db.questions.find({}, {"_id": 0}).sort("order", 1)]


FIXED = ["Submitted (IST)", "Name", "Programme & section", "Minutes taken", "Device",
         "Counsellor requested", "Counsellor status", "Counsellor note"]


async def _rows(db, flt, qs):
    async for r in db.responses.find(flt).sort("submitted_at", 1):
        sup, meta, amap = r.get("support") or {}, r.get("meta") or {}, r.get("answers_map") or {}
        secs = meta.get("section_seconds") or []
        yield ([_ist(r.get("submitted_at")), r["student"]["name"], r["student"]["programme"],
                round(r["duration_s"] / 60, 1) if r.get("duration_s") else "", meta.get("device", ""),
                "Yes" if sup.get("requested") else "No", sup.get("status") or "", sup.get("note") or ""]
               + [secs[i] if i < len(secs) else "" for i in range(len(Q.SECTIONS))]
               + [amap.get(q["key"], "") for q in qs])


def _header(qs):
    return FIXED + [f"Seconds in: {s}" for s in Q.SECTIONS] + [q["text"] for q in qs]


def _style_header(ws, ncols):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[get_column_letter(c)].width = 18 if c > 3 else 24
    ws.freeze_panes = "C2"
    ws.row_dimensions[1].height = 60


async def workbook(db, flt) -> bytes:
    qs = await _questions(db)
    wb = Workbook()
    ws = wb.active
    ws.title = "Responses"
    head = _header(qs)
    ws.append(head)
    async for row in _rows(db, flt, qs):
        ws.append(row)
    _style_header(ws, len(head))

    sup = wb.create_sheet("Counsellor requests")
    sup.append(["Submitted (IST)", "Name", "Programme & section", "Contact", "Status", "Note", "Updated by", "Updated (IST)"])
    async for r in db.responses.find({**flt, "support.requested": True}).sort("submitted_at", 1):
        s = r["support"]
        sup.append([_ist(r.get("submitted_at")), r["student"]["name"], r["student"]["programme"], s.get("contact", ""),
                    s.get("status", ""), s.get("note", ""), s.get("updated_by") or "", _ist(s.get("updated_at"))])
    _style_header(sup, 8)

    dr = wb.create_sheet("Unfinished surveys")
    dr.append(["Name", "Programme & section", "Furthest section", "Answers given", "Device", "Started (IST)", "Last saved (IST)"])
    async for d in db.drafts.find({"submitted": False}).sort("updated_at", -1):
        step = min(d.get("step_max", 0), len(Q.SECTIONS) - 1)
        dr.append([d.get("name", ""), d.get("programme", ""), f"{step + 1}. {Q.SECTIONS[step]}", d.get("answered", 0),
                   d.get("device", ""), _ist(d.get("started_at")), _ist(d.get("updated_at"))])
    _style_header(dr, 7)

    qsheet = wb.create_sheet("Questions")
    qsheet.append(["Code", "Question", "Type", "Group"])
    for q in qs:
        qsheet.append([q["code"], q["text"], q.get("kind", ""), q.get("group", "")])
    _style_header(qsheet, 4)
    qsheet.column_dimensions["B"].width = 80

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def csv_bytes(db, flt) -> bytes:
    qs = await _questions(db)
    buf = io.StringIO()
    buf.write("﻿")  # BOM so Excel reads UTF-8
    w = csv.writer(buf)
    w.writerow(_header(qs))
    async for row in _rows(db, flt, qs):
        w.writerow(row)
    return buf.getvalue().encode("utf-8")
