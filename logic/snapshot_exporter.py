# logic/snapshot_exporter.py
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def build_prediction_snapshot(
    venue_name: str,
    race_no: int,
    logic_type: str,
    weather_info: Dict[str, Any],
    predictions: List[Dict[str, Any]],
    betting_info: Dict[str, Any],
    race_date: Optional[str] = None,
) -> Dict[str, Any]:
    """1レース分の予測結果からJSONスナップショット辞書を生成する。"""
    now = datetime.now()
    target_date = race_date or now.strftime("%Y-%m-%d")
    date_compact = target_date.replace("-", "")
    snapshot_id = f"{date_compact}_{venue_name}_{int(race_no)}R_{logic_type}_{int(now.timestamp())}"

    return {
        "schema_version": "1.0",
        "snapshot_id": snapshot_id,
        "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "logic_type": logic_type,
        "race_info": {
            "date": target_date,
            "venue_name": venue_name,
            "race_no": int(race_no),
        },
        "conditions": weather_info,
        "predictions": predictions,
        "betting": betting_info,
    }


def upsert_daily_snapshot_store(
    snapshot: Dict[str, Any],
    existing_store: Optional[Dict[str, Any]] = None,
    store_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    開催日ごとのJSONストア（{"race_date": ..., "snapshots": [...]})にスナップショットを追加・更新する。
    - 同一（競艇場・レース番号・ロジック種別）が存在する場合は上書き更新
    - 新規の場合は末尾に追加し、競艇場・レース番号順にソートして保持
    - store_dir を指定した場合はローカルファイル（pred_YYYY-MM-DD.json）にも自動保存
    """
    race_info = snapshot.get("race_info") or {}
    race_date = str(race_info.get("date") or datetime.now().strftime("%Y-%m-%d")).strip()

    snapshots: List[Dict[str, Any]] = []
    if isinstance(existing_store, dict) and str(existing_store.get("race_date") or "") == race_date:
        if isinstance(existing_store.get("snapshots"), list):
            snapshots = list(existing_store["snapshots"])
    elif store_dir is not None:
        file_path = store_dir / f"pred_{race_date}.json"
        if file_path.exists():
            try:
                loaded = json.loads(file_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("snapshots"), list):
                    snapshots = loaded["snapshots"]
            except Exception:
                snapshots = []

    venue = str(race_info.get("venue_name") or "")
    race_no = int(race_info.get("race_no") or 0)
    logic_type = str(snapshot.get("logic_type") or "standard")

    replaced = False
    for idx, item in enumerate(snapshots):
        item_info = item.get("race_info") or {}
        if (
            str(item_info.get("venue_name") or "") == venue
            and int(item_info.get("race_no") or 0) == race_no
            and str(item.get("logic_type") or "standard") == logic_type
        ):
            snapshots[idx] = snapshot
            replaced = True
            break

    if not replaced:
        snapshots.append(snapshot)

    # 競艇場・レース番号・ロジック順に見やすく並べ替え
    snapshots.sort(
        key=lambda x: (
            str((x.get("race_info") or {}).get("venue_name") or ""),
            int((x.get("race_info") or {}).get("race_no") or 0),
            str(x.get("logic_type") or ""),
        )
    )

    store_obj = {
        "schema_version": "1.1",
        "race_date": race_date,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(snapshots),
        "snapshots": snapshots,
    }

    if store_dir is not None:
        store_dir.mkdir(parents=True, exist_ok=True)
        (store_dir / f"pred_{race_date}.json").write_text(
            json.dumps(store_obj, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return store_obj


def daily_store_to_json_bytes(store_obj: Dict[str, Any]) -> bytes:
    """日次スナップショットストア辞書をUTF-8のJSONバイト列に変換する。"""
    return json.dumps(store_obj, ensure_ascii=False, indent=2).encode("utf-8")


def build_daily_snapshot_filename(race_date: str) -> str:
    """日次ダウンロード用のファイル名（例: pred_2026-11-27.json）を生成する。"""
    return f"pred_{race_date}.json"

def save_snapshot_to_daily_folder(
    snapshot: Dict[str, Any],
    output_dir: Path,
) -> Path:
    """
    指定フォルダ（存在しなければ自動作成）内の日付別JSON（pred_YYYY-MM-DD.json）へ
    スナップショットを追加・更新する。
    同一（競艇場・レース番号・ロジック種別）が存在する場合は上書きする。
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    race_info = snapshot.get("race_info") or {}
    race_date = str(race_info.get("date") or datetime.now().strftime("%Y-%m-%d")).strip()
    file_path = output_dir / f"pred_{race_date}.json"

    snapshots: List[Dict[str, Any]] = []
    if file_path.exists():
        try:
            loaded = json.loads(file_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("snapshots"), list):
                snapshots = loaded["snapshots"]
            elif isinstance(loaded, list):
                snapshots = loaded
        except Exception:
            snapshots = []

    venue = str(race_info.get("venue_name") or "")
    race_no = int(race_info.get("race_no") or 0)
    logic_type = str(snapshot.get("logic_type") or "standard")

    replaced = False
    for idx, item in enumerate(snapshots):
        item_info = item.get("race_info") or {}
        if (
            str(item_info.get("venue_name") or "") == venue
            and int(item_info.get("race_no") or 0) == race_no
            and str(item.get("logic_type") or "standard") == logic_type
        ):
            snapshots[idx] = snapshot
            replaced = True
            break

    if not replaced:
        snapshots.append(snapshot)

    snapshots.sort(
        key=lambda x: (
            str((x.get("race_info") or {}).get("venue_name") or ""),
            int((x.get("race_info") or {}).get("race_no") or 0),
            str(x.get("logic_type") or ""),
        )
    )

    payload = {
        "schema_version": "1.1",
        "race_date": race_date,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(snapshots),
        "snapshots": snapshots,
    }
    file_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return file_path