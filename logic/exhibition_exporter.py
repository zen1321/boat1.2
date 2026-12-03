# logic/exhibition_exporter.py
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import pandas as pd


def _to_float_or_none(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace("−", "-").replace("－", "-")
    if s == "" or s in {"-", "—", "―"}:
        return None
    if s.startswith("."):
        s = "0" + s
    try:
        return float(s)
    except ValueError:
        return None


def _to_int_or_default(val: Any, default: int) -> int:
    if val is None:
        return default
    s = str(val).strip().replace("号艇", "").replace("コース", "")
    try:
        return int(float(s))
    except ValueError:
        return default


def extract_exhibition_and_course_rows(
    grid_df: pd.DataFrame,
    courses_by_pit: Dict[int, int],
    exhibition_by_course: bool = True,
) -> List[Dict[str, Any]]:
    """
    「2. データ確認・微調整」と「🧭 進入コース設定」から指定項目だけを抽出する。
    抽出項目:
      - 選手番号 (racer_no)
      - 艇番号 (pit_no)
      - 進入コース (entry_course)
      - 展示 (exhibition)
      - 周回 (lap)
      - 周り足 (turn_foot)
      - 直線 (straight)
      - ST (st)
    """
    rows: List[Dict[str, Any]] = []

    for pit_no in range(1, 7):
        pit_col = f"{pit_no}号艇"
        entry_course = _to_int_or_default(courses_by_pit.get(pit_no, pit_no), pit_no)
        course_col = f"{entry_course}号艇" if 1 <= entry_course <= 6 else pit_col

        # 選手番号（「登録番号」または「選手番号」行に対応）
        racer_no = ""
        for row_label in ["登録番号", "選手番号"]:
            if row_label in grid_df.index and pit_col in grid_df.columns:
                racer_no = str(grid_df.loc[row_label, pit_col]).strip()
                if racer_no:
                    break

        def _get_metric(metric_name: str) -> Optional[float]:
            if metric_name not in grid_df.index:
                return None
            # 展示・周回・周り足・直線・ST が進入コース列基準の運用に対応
            target_cols = [course_col, pit_col] if exhibition_by_course else [pit_col, course_col]
            for col_name in target_cols:
                if col_name in grid_df.columns:
                    raw_val = str(grid_df.loc[metric_name, col_name]).strip()
                    if raw_val != "":
                        return _to_float_or_none(raw_val)
            return None

        rows.append(
            {
                "選手番号": racer_no,
                "艇番号": pit_no,
                "進入コース": entry_course,
                "展示": _get_metric("展示"),
                "周回": _get_metric("周回"),
                "周り足": _get_metric("周り足"),
                "直線": _get_metric("直線"),
                "ST": _get_metric("ST"),
            }
        )

    return rows


def build_exhibition_payload(
    race_date: str,
    venue_name: str,
    race_no: int,
    rows: List[Dict[str, Any]],
    logic_type: str = "standard",
) -> Dict[str, Any]:
    """出力用の辞書データを生成する。"""
    now = datetime.now()
    return {
        "date": race_date,
        "venue_name": venue_name,
        "race_no": int(race_no),
        "logic_type": logic_type,
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "entries": rows,
    }


def save_exhibition_json_to_folder(
    payload: Dict[str, Any],
    output_dir: Path,
) -> Path:
    """
    pred_YYYY-MM-DD.json とは別ファイル（exhibition_YYYY-MM-DD.json）へ保存・更新する。
    同一（date, venue_name, race_no, logic_type）は上書きする。
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    race_date = str(payload.get("date") or datetime.now().strftime("%Y-%m-%d")).strip()
    file_path = output_dir / f"exhibition_{race_date}.json"

    races: List[Dict[str, Any]] = []
    if file_path.exists():
        try:
            existing = json.loads(file_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and isinstance(existing.get("races"), list):
                races = existing["races"]
        except Exception:
            races = []

    venue = str(payload.get("venue_name") or "")
    race_no = int(payload.get("race_no") or 0)
    logic_type = str(payload.get("logic_type") or "standard")

    replaced = False
    for idx, item in enumerate(races):
        if (
            str(item.get("venue_name") or "") == venue
            and int(item.get("race_no") or 0) == race_no
            and str(item.get("logic_type") or "standard") == logic_type
        ):
            races[idx] = payload
            replaced = True
            break

    if not replaced:
        races.append(payload)

    races.sort(
        key=lambda r: (
            str(r.get("venue_name") or ""),
            int(r.get("race_no") or 0),
            str(r.get("logic_type") or ""),
        )
    )

    doc = {
        "race_date": race_date,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(races),
        "races": races,
    }
    file_path.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return file_path


def exhibition_file_to_json_bytes(file_path: Path) -> bytes:
    """保存済み exhibition_YYYY-MM-DD.json をダウンロード用バイト列として返す。"""
    return file_path.read_bytes()