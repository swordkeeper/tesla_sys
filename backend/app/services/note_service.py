"""问题清单与每日陈述的文件存储。

目录结构（<data_dir>/fupan/，data_dir 由 TESLA_DATA_DIR 配置）：

    问题清单/问题清单-001.md     每册最多 100 条，满册自动开下一册
    每日陈述/YYYY/YYYY-MM.md     每月一个文件，按日期分节、按条追加

只做记录：问题不回答、陈述不总结，编号与时间由后端生成。
"""

import re
from datetime import date as Date
from datetime import datetime
from pathlib import Path

from app.core.config import get_settings
from app.schemas.note import Question, Statement

DATA_DIR = get_settings().data_dir / "fupan"
QUESTION_DIR = DATA_DIR / "问题清单"
STATEMENT_DIR = DATA_DIR / "每日陈述"

# 一册问题清单最多 100 条，超过后自动开下一册
BOOK_SIZE = 100

_Q_HEAD = re.compile(r"^##\s+(Q\d+)\s+·\s+(\d{4}-\d{2}-\d{2})\s+·\s+(★+☆*)\s*$")
_S_DAY = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\s*$")
_S_ITEM = re.compile(r"^###\s+第\s+\d+\s+条\s+·\s+(\d{2}:\d{2})\s*$")


def _day(value: Date | None) -> str:
    return (value or Date.today()).isoformat()


def _stars(count: int) -> str:
    count = max(1, min(5, count))
    return "★" * count + "☆" * (5 - count)


def _content_lines(content: str) -> list[str]:
    return [f"- {line.strip()}" for line in content.splitlines() if line.strip()]


class NoteService:
    # ---------- 问题 ----------
    def list_questions(self, stars: int | None = None) -> list[Question]:
        items: list[Question] = []
        for path in self._question_files():
            items.extend(self._parse_questions(path))
        items.sort(key=lambda q: q.code)
        if stars is not None:
            items = [q for q in items if q.stars == stars]
        return items

    def create_question(self, content: str, stars: int, day: Date | None) -> Question:
        items = self.list_questions()
        next_no = max((int(q.code[1:]) for q in items), default=0) + 1
        item = Question(code=f"Q{next_no:03d}", date=_day(day), stars=stars, content=content)
        items.append(item)
        self._save_questions(items)
        return item

    def _question_files(self) -> list[Path]:
        if not QUESTION_DIR.is_dir():
            return []
        return sorted(QUESTION_DIR.glob("问题清单-*.md"))

    def _parse_questions(self, path: Path) -> list[Question]:
        items: list[Question] = []
        head: tuple[str, str, int] | None = None
        lines: list[str] = []

        def flush() -> None:
            if head is not None:
                items.append(
                    Question(
                        code=head[0],
                        date=head[1],
                        stars=head[2],
                        content="\n".join(lines).strip(),
                    )
                )

        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.rstrip()
            m = _Q_HEAD.match(line)
            if m:
                flush()
                head = (m.group(1), m.group(2), m.group(3).count("★"))
                lines = []
                continue
            if head is None:
                continue
            text = line.strip()
            if text.startswith("#"):
                flush()
                head = None
                lines = []
                continue
            if not text or text == "---" or text.startswith(">"):
                continue
            if text.startswith("- "):
                text = text[2:]
            elif text.startswith("-"):
                text = text[1:].strip()
            if text:
                lines.append(text)
        flush()
        return items

    def _save_questions(self, items: list[Question]) -> None:
        ordered = sorted(items, key=lambda q: q.code)
        for index in range(0, max(len(ordered), 1), BOOK_SIZE):
            chunk = ordered[index : index + BOOK_SIZE]
            book = index // BOOK_SIZE + 1
            lines = [
                f"# 问题清单（第 {book} 册）",
                "",
                "> 只记录问题，不回答；每册满 100 条自动开下一册。",
                "",
                "---",
                "",
            ]
            for q in chunk:
                lines.append(f"## {q.code} · {q.date} · {_stars(q.stars)}")
                lines.append("")
                lines.extend(_content_lines(q.content))
                lines.append("")
            path = QUESTION_DIR / f"问题清单-{book:03d}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

    # ---------- 每日陈述 ----------
    def list_statements(self, day: Date | None = None) -> list[Statement]:
        items: list[Statement] = []
        for path in self._statement_files():
            items.extend(self._parse_statements(path))
        items.sort(key=lambda s: (s.date, s.time, s.id))

        numbered = [
            Statement(id=index, date=item.date, time=item.time, content=item.content)
            for index, item in enumerate(items, start=1)
        ]
        if day is not None:
            numbered = [s for s in numbered if s.date == day.isoformat()]
        return list(reversed(numbered))

    def create_statement(self, content: str, day: Date | None) -> Statement:
        date_text = _day(day)
        time_text = datetime.now().strftime("%H:%M")
        month = date_text[:7]

        items = self._parse_statements(self._month_path(month))
        items.append(Statement(id=0, date=date_text, time=time_text, content=content))
        self._save_month(month, items)

        for item in self.list_statements():
            if item.date == date_text and item.time == time_text and item.content == content:
                return item
        return Statement(id=0, date=date_text, time=time_text, content=content)

    def _statement_files(self) -> list[Path]:
        if not STATEMENT_DIR.is_dir():
            return []
        files = [p for p in STATEMENT_DIR.glob("*/*.md") if re.fullmatch(r"\d{4}-\d{2}", p.stem)]
        return sorted(files)

    def _month_path(self, month: str) -> Path:
        return STATEMENT_DIR / month[:4] / f"{month}.md"

    def _parse_statements(self, path: Path) -> list[Statement]:
        if not path.is_file():
            return []

        items: list[Statement] = []
        current_date: str | None = None
        current_time: str | None = None
        lines: list[str] = []

        def flush() -> None:
            if current_date and current_time:
                items.append(
                    Statement(
                        id=len(items) + 1,
                        date=current_date,
                        time=current_time,
                        content="\n".join(lines).strip(),
                    )
                )

        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.rstrip()
            m = _S_DAY.match(line)
            if m:
                flush()
                current_date, current_time, lines = m.group(1), None, []
                continue
            m = _S_ITEM.match(line)
            if m:
                flush()
                current_time, lines = m.group(1), []
                continue
            if current_time is None:
                continue
            text = line.strip()
            if text.startswith("#"):
                flush()
                current_date, current_time, lines = current_date, None, []
                continue
            if not text or text == "---" or text.startswith(">"):
                continue
            if text.startswith("- "):
                text = text[2:]
            elif text.startswith("-"):
                text = text[1:].strip()
            if text:
                lines.append(text)
        flush()
        return items

    def _save_month(self, month: str, items: list[Statement]) -> None:
        lines = [
            f"# 每日陈述 · {month}",
            "",
            "> 按月归档；每条陈述只记录，不总结、不点评。",
            "",
            "---",
            "",
        ]
        by_day: dict[str, list[Statement]] = {}
        for item in items:
            by_day.setdefault(item.date, []).append(item)

        for day in sorted(by_day):
            lines.append(f"## {day}")
            lines.append("")
            ordered = sorted(by_day[day], key=lambda s: (s.time, s.id))
            for index, item in enumerate(ordered, start=1):
                lines.append(f"### 第 {index} 条 · {item.time}")
                lines.append("")
                lines.extend(_content_lines(item.content))
                lines.append("")

        path = self._month_path(month)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
