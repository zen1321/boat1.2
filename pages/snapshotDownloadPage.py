import json
import sys
from pathlib import Path
import streamlit as st

# プロジェクトルートを Python パスに追加（pages/ から2階層上を想定）
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from logic.snapshot_exporter import (
    build_daily_snapshot_filename,
    daily_store_to_json_bytes,
)

st.title("📥 予想ファイル ダウンロード")
st.caption("作成した予想スナップショット（JSON）を確認し、ダウンロードできます。")

col_nav1, col_nav2, _ = st.columns([2, 2, 6])
with col_nav1:
    if st.button("🚤 通常予測画面へ", use_container_width=True):
        st.switch_page("pages/scorePredictionPage.py")
with col_nav2:
    if st.button("🌊 江戸川予測画面へ", use_container_width=True):
        st.switch_page("pages/edogawaPredictionPage.py")

st.divider()

# ------------------------------------------------------------------------------
# 1. 保存済みフォルダ（exported_snapshots）からの日次JSONダウンロード
# ------------------------------------------------------------------------------
st.subheader("📁 日次予想JSON（保存フォルダから選択）")

snapshot_dir = project_root / "exported_snapshots"
st.caption(f"参照フォルダ: `{snapshot_dir}`")
json_files = sorted(snapshot_dir.glob("*.json"), reverse=True) if snapshot_dir.exists() else []

if json_files:
    file_map = {f.name: f for f in json_files}
    selected_name = st.selectbox(
        "ダウンロードする日次ファイルを選択",
        options=list(file_map.keys()),
        key="dl_page_selected_file",
    )
    target_path = file_map[selected_name]

    try:
        raw_bytes = target_path.read_bytes()
        parsed_obj = json.loads(raw_bytes.decode("utf-8"))

        if isinstance(parsed_obj, dict) and isinstance(parsed_obj.get("snapshots"), list):
            snaps = parsed_obj["snapshots"]
            st.info(
                f"開催日: **{parsed_obj.get('race_date', '-')}** / "
                f"収録レース数: **{len(snaps)} 件** / "
                f"最終更新: {parsed_obj.get('updated_at', '-')}"
            )
            race_summary = [
                {
                    "開催日": (s.get("race_info") or {}).get("date"),
                    "競艇場": (s.get("race_info") or {}).get("venue_name"),
                    "R": (s.get("race_info") or {}).get("race_no"),
                    "ロジック": s.get("logic_type"),
                    "作成日時": s.get("created_at"),
                }
                for s in snaps
                if isinstance(s, dict)
            ]
            if race_summary:
                st.dataframe(race_summary, hide_index=True, use_container_width=True)
        else:
            st.info(f"ファイルサイズ: {len(raw_bytes):,} bytes")

        st.download_button(
            label=f"⬇️ {target_path.name} をダウンロード",
            data=raw_bytes,
            file_name=target_path.name,
            mime="application/json",
            type="primary",
            key=f"dl_btn_{target_path.name}",
        )
    except Exception as e:
        st.error(f"ファイルの読み込みに失敗しました: {e}")
else:
    st.info(f"`{snapshot_dir}` にまだJSONファイルがありません。予測画面で予想を実行すると自動生成されます。")

# ------------------------------------------------------------------------------
# 2. セッション保持中のスナップショット（フォールバック用）
# ------------------------------------------------------------------------------
daily_stores = st.session_state.get("daily_snapshot_stores", {})
single_snaps = [
    st.session_state[k]
    for k in ["edo_latest_prediction_snapshot", "latest_prediction_snapshot"]
    if isinstance(st.session_state.get(k), dict)
]

if daily_stores or single_snaps:
    st.divider()
    st.subheader("⚡ 現在のセッション内データから直接ダウンロード")

    for r_date, store_obj in sorted(daily_stores.items(), reverse=True):
        if isinstance(store_obj, dict) and isinstance(store_obj.get("snapshots"), list):
            st.download_button(
                label=f"⬇️ {r_date} 分JSON（セッション内 {len(store_obj['snapshots'])}件）",
                data=daily_store_to_json_bytes(store_obj),
                file_name=build_daily_snapshot_filename(r_date),
                mime="application/json",
                key=f"dl_session_daily_{r_date}",
            )

    for idx, snap in enumerate(single_snaps):
        info = snap.get("race_info") or {}
        label_txt = (
            f"⬇️ {info.get('date', '')} {info.get('venue_name', '')} "
            f"{info.get('race_no', '')}R（{snap.get('logic_type', '')}）単発JSON"
        )
        st.download_button(
            label=label_txt,
            data=daily_store_to_json_bytes(store_obj),
            file_name=build_daily_snapshot_filename(r_date),
            mime="application/json",
            key=f"dl_session_single_{idx}_{snap.get('snapshot_id', idx)}",
        )