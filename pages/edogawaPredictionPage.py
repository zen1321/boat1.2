from datetime import date
from pathlib import Path
import sys

# プロジェクトルートを Python パスに追加
project_root = Path(__file__).resolve().parent.parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

import pandas as pd
import streamlit as st
from data.racer_course_repository import (
    get_racer_basic_info,
    get_racer_course_st_avg,
)
from data.racer_repository import (
    get_motor_score_from_db,
    get_rank_score_from_db,
    get_venue_type_from_db,
)
from data.venue_repository import get_course_score
from logic.betting.edogawa_betting import generate_edogawa_formation
from logic.exhibition.exhibition_st_score import calculate_race_exhibition_st_scores
from logic.racer.avg_st_score import calculate_avg_st_score
from logic.racer.win_rate_score import calculate_win_rate_score
from logic.snapshot_exporter import (
    build_prediction_snapshot,
    save_snapshot_to_daily_folder,
)

# 江戸川専用ロジックのインポート
from logic.venue.edogawa import (
    calculate_edogawa_exhibition_scores,
    calculate_race_edogawa_water_scores,
)

from logic.exhibition_exporter import (
    build_exhibition_payload,
    exhibition_file_to_json_bytes,
    extract_exhibition_and_course_rows,
    save_exhibition_json_to_folder,
)

# --- タイトル ＆ 画面遷移 ---
st.title("🌊 ボートレース江戸川 総合スコア予測（難水面・水流特化）")

col_head1, col_head2 = st.columns([7, 3])
with col_head1:
    st.caption("江戸川専用の風・水流条件と展示データを入力し、専用ロジックで予測と買い目を算出します。")
with col_head2:
    if st.button("⬅️ 管理画面へ戻る", type="secondary", use_container_width=True):
        st.switch_page("pages/programDataManagementPage.py")

st.markdown("---")

# ------------------------------------------------------------------------------
# 1. 江戸川専用の気象・水面（水流）条件設定エリア
# ------------------------------------------------------------------------------
st.subheader("⚙️ 江戸川 水面・気象コンディション設定")

selected_venue = "江戸川"

col_env1, col_env2, col_env3, col_env4 = st.columns(4)

with col_env1:
    wind_dir = st.selectbox(
        "風向",
        ["追い風", "向かい風", "横風", "無風"],
        key="edo_wind_dir",
    )

with col_env2:
    wind_speed_label = st.selectbox(
        "風速",
        ["0m", "5m未満", "5m以上"],
        key="edo_wind_spd_label",
    )
    if wind_speed_label == "0m":
        wind_speed = 0
    elif wind_speed_label == "5m未満":
        wind_speed = 1
    else:
        wind_speed = 5

with col_env3:
    tide_dir = st.selectbox(
        "潮流向",
        ["上げ潮", "下げ潮", "潮止まり"],
        key="edo_tide_dir",
    )

with col_env4:
    wave_speed_label = st.selectbox(
        "波速",
        ["0cm", "30cm未満", "30cm以上"],
        key="edo_wave_spd_label",
    )
    if wave_speed_label == "0cm":
        wave_speed = "無"
    elif wave_speed_label == "30cm未満":
        wave_speed = "弱"
    else:
        wave_speed = "強"

# 安定板装着オプションの追加
is_stabilizer = st.checkbox(
    "⚙️ 安定板装着（当地勝率に1.2倍の補正を適用）",
    key="edo_is_stabilizer",
)

# 番組表ページからの引き継ぎ（一度だけ取得してウィジェットの session_state に反映）
preset_date_str = st.session_state.pop("preset_event_date", None)
if preset_date_str:
    try:
        st.session_state["snapshot_race_date"] = date.fromisoformat(preset_date_str)
    except ValueError:
        pass

preset_race_no = st.session_state.pop("preset_race_number", None)
if preset_race_no in list(range(1, 13)):
    st.session_state["snapshot_race_no"] = int(preset_race_no)

# 画面上部のレース設定エリア（既存の設定と並べて配置）
col_date, col_race = st.columns([1, 1])
with col_date:
    selected_date = st.date_input(
        "開催日",
        value=st.session_state.get("snapshot_race_date", date.today()),
        key="snapshot_race_date",
    )
with col_race:
    selected_race_no = st.selectbox(
        "レース番号",
        options=list(range(1, 13)),
        index=list(range(1, 13)).index(st.session_state.get("snapshot_race_no", 1)),
        format_func=lambda r: f"{r}R",
        key="snapshot_race_no",
    )

edogawa_weather_info = {
    "venue": selected_venue,
    "wind_direction": wind_dir,
    "wind_speed": wind_speed,
    "tide_direction": tide_dir,
    "wave_speed": wave_speed,
    "is_stabilizer": is_stabilizer,
}

st.markdown("---")

# ------------------------------------------------------------------------------
# 2. データ入力グリッド（江戸川仕様: 展示タイム・直線・ST）
# ------------------------------------------------------------------------------
index_items = [
    "登録番号",
    "名前",
    "ランク",
    "2連対率",
    "今期",
    "全国",
    "当地",
    "展示",
    "ST",
]
columns = [f"{i+1}号艇" for i in range(6)]

if "edo_grid_df" not in st.session_state:
    st.session_state.edo_grid_df = pd.DataFrame(
        "", index=index_items, columns=columns, dtype=object
    )

st.subheader("📋 江戸川用データ貼り付け・入力")
raw_text = st.text_area(
    label="コピペ用エリア",
    key="edo_input_text",
    height=100,
    placeholder="データを貼り付け...",
    label_visibility="collapsed",
)

col_b1, col_b2, _ = st.columns([2, 2, 6])
with col_b1:
    if st.button("📥 表に反映する", type="primary", use_container_width=True):
        if raw_text.strip():
            import re

            lines = [line.strip() for line in raw_text.strip().splitlines() if line.strip()]
            for r, line in enumerate(lines):
                row_values = [v.strip() for v in re.split(r"\s+", line) if v.strip()]
                if not row_values:
                    continue
                first_val = row_values[0]
                if first_val in index_items:
                    target_row_idx = index_items.index(first_val)
                    clean_values = row_values[1:]
                else:
                    target_row_idx = min(r, len(index_items) - 1)
                    clean_values = row_values

                if target_row_idx < len(index_items):
                    cols_to_copy = min(len(clean_values), 6)
                    for c in range(cols_to_copy):
                        val_str = str(clean_values[c]).strip().replace("%", "").replace("％", "")
                        st.session_state.edo_grid_df.iloc[target_row_idx, c] = val_str

            # 選手基本情報の補完
            toban_idx = index_items.index("登録番号")
            name_idx = index_items.index("名前")
            rank_idx = index_items.index("ランク")
            st_idx = index_items.index("今期")

            for c in range(6):
                toban_val = str(st.session_state.edo_grid_df.iloc[toban_idx, c]).strip()
                if toban_val:
                    info = get_racer_basic_info(toban_val)
                    if info["name"]:
                        st.session_state.edo_grid_df.iloc[name_idx, c] = info["name"]
                    if info["rank"]:
                        st.session_state.edo_grid_df.iloc[rank_idx, c] = info["rank"]

                    # 貼り付け直後は枠番（1〜6コース）に合わせたコース別平均STを優先
                    course_st = get_racer_course_st_avg(toban_val, c + 1)
                    if course_st:
                        st.session_state.edo_grid_df.iloc[st_idx, c] = course_st
                    elif info["st_avg"]:
                        st.session_state.edo_grid_df.iloc[st_idx, c] = info["st_avg"]

            st.success("データを反映し、選手情報を補完しました！")
            st.rerun()
        else:
            st.warning("テキストが入力されていません。")

with col_b2:
    if st.button("🧹 表をリセット", use_container_width=True):
        st.session_state.edo_grid_df = pd.DataFrame(
            "", index=index_items, columns=columns, dtype=object
        )
        st.rerun()

edited_edo_df = st.data_editor(
    st.session_state.edo_grid_df,
    num_rows="fixed",
    use_container_width=True,
    key="edo_boat_editor",
)
st.session_state.edo_grid_df = edited_edo_df

# ------------------------------------------------------------------------------
# 3. 進入コース設定
# ------------------------------------------------------------------------------
st.markdown("---")
st.markdown("#### 🧭 進入コース設定")
course_cols = st.columns(6)
updated_edo_courses = []

st_idx = index_items.index("今期")
toban_idx = index_items.index("登録番号")
edo_st_updated = False

for i, col in enumerate(course_cols):
    pit_no = i + 1
    with col:
        c = st.selectbox(
            f"{pit_no}号艇",
            [1, 2, 3, 4, 5, 6],
            index=pit_no - 1,
            key=f"edo_course_{pit_no}",
        )
        updated_edo_courses.append(c)

        prev_course_key = f"_edo_applied_course_{pit_no}"
        if st.session_state.get(prev_course_key) != c:
            st.session_state[prev_course_key] = c
            toban_val = str(st.session_state.edo_grid_df.iloc[toban_idx, i]).strip()
            if toban_val:
                course_st = get_racer_course_st_avg(toban_val, c)
                if course_st:
                    st.session_state.edo_grid_df.iloc[st_idx, i] = course_st
                    edo_st_updated = True

if edo_st_updated:
    st.rerun()

# ------------------------------------------------------------------------------
# 4. 江戸川専用予測の実行
# ------------------------------------------------------------------------------
st.markdown("---")
if st.button("🚀 江戸川専用の予測を実行", type="primary", use_container_width=True):
    try:
        def safe_float(val, default=0.0):
            try:
                return float(val) if str(val).strip() != "" else default
            except (ValueError, TypeError):
                return default

        venue_type = get_venue_type_from_db("江戸川")

        # 水面・気象スコアの取得（JSON連動）
        water_scores = calculate_race_edogawa_water_scores(edogawa_weather_info)

        # 各艇の展示タイムリスト作成
        ex_times = []
        for i in range(6):
            chosen_course = updated_edo_courses[i]
            ex_col_data = edited_edo_df[f"{chosen_course}号艇"]
            ex_times.append(safe_float(ex_col_data.get("展示"), 6.70))

        # 江戸川専用展示評価スコアの算出（タイム速さベース）
        ex_scores = calculate_edogawa_exhibition_scores(
            ex_times=ex_times,
            wave_speed=wave_speed,
            wind_speed=wind_speed,
        )

        # 展示STスコア用のデータリスト作成
        race_st_data = []
        for i in range(6):
            pit_no = i + 1
            chosen_course = updated_edo_courses[i]
            racer_col_data = edited_edo_df[f"{pit_no}号艇"]
            ex_col_data = edited_edo_df[f"{chosen_course}号艇"]

            ex_st_val_raw = str(ex_col_data.get("ST", "")).strip()
            is_f = "f" in ex_st_val_raw.lower() or safe_float(ex_st_val_raw, 0.15) < 0.0

            if is_f:
                ex_st_float = -0.01
            elif ex_st_val_raw == "" or ex_st_val_raw == "-":
                ex_st_float = 0.0
            else:
                ex_st_float = safe_float(ex_st_val_raw, 0.15)

            avg_st_val = safe_float(racer_col_data.get("今期"), 0.15)

            race_st_data.append({
                "pit_no": pit_no,
                "exhibition_st": ex_st_float,
                "avg_st": avg_st_val,
                "is_flying": is_f,
            })

        ex_st_results = calculate_race_exhibition_st_scores(race_st_data)
        ex_st_dict = {res["pit_no"]: res for res in ex_st_results}

        results_list = []
        for i in range(6):
            pit_no = i + 1
            chosen_course = updated_edo_courses[i]
            col_data = edited_edo_df[f"{pit_no}号艇"]

            r_rank = str(col_data.get("ランク", "")).strip() or "B2"
            nat_win = safe_float(col_data.get("全国"), 5.0)
            loc_win = safe_float(col_data.get("当地"), 5.0)
            motor_rate = safe_float(col_data.get("2連対率"), 30.0)
            avg_st_val = safe_float(col_data.get("今期"), 0.15)

            rank_score = get_rank_score_from_db(r_rank)
            motor_score = get_motor_score_from_db(motor_rate, venue_type)
            course_score = get_course_score("江戸川", chosen_course)

            win_score = calculate_win_rate_score(
                nat_win,
                loc_win,
                venue="江戸川",
                is_stabilizer=edogawa_weather_info.get("is_stabilizer", False),
            )
            st_score = calculate_avg_st_score(avg_st_val)

            racer_base_subtotal = round(
                rank_score + win_score + motor_score + st_score + course_score, 2
            )

            ex_st_score = ex_st_dict[pit_no]["exhibition_st_score"]
            ex_eval_score = ex_scores[i]
            wind_tide_score = water_scores.get(chosen_course, 0.0)

            total_score = round(
                racer_base_subtotal + ex_eval_score + ex_st_score + wind_tide_score, 2
            )

            results_list.append({
                "pit_no": pit_no,
                "entry_course": chosen_course,
                "total_score": total_score,
                "racer_base_subtotal": racer_base_subtotal,
                "rank_score": rank_score,
                "win_score": win_score,
                "motor_score": motor_score,
                "st_score": st_score,
                "course_score": course_score,
                "ex_eval_score": ex_eval_score,
                "ex_st_score": ex_st_score,
                "wind_tide_score": wind_tide_score,
            })

        # 予測順位の付与
        results_list.sort(key=lambda x: x["total_score"], reverse=True)
        for idx, r in enumerate(results_list):
            r["predicted_rank"] = idx + 1

        boat_scores = {r["pit_no"]: r["total_score"] for r in results_list}

        # 江戸川専用買い目の生成
        edogawa_result = generate_edogawa_formation(boat_scores, edogawa_weather_info)

        st.success("【江戸川】予測集計が完了しました！")

        # 結果表示：買い目
        st.subheader("🎫 3連単推奨買い目 (江戸川専用フォーメーション)")
        col_res1, col_res2, col_res3 = st.columns(3)
        with col_res1:
            st.metric(label="軸 (1着候補)", value=f"{edogawa_result['chassis_1st']}号艇")
        with col_res2:
            st.metric(label="信頼度", value=edogawa_result["confidence"])
        with col_res3:
            st.metric(label="展開ランク", value=edogawa_result["development_rank"])

        st.info(f"💡 **買い目方針:** {edogawa_result['betting_policy']}")

        bets_list = edogawa_result.get("recommended_bets", [])
        if bets_list:
            df_bets = pd.DataFrame(bets_list)
            df_bets.columns = ["買い目 (3連単)", "推奨配分 (%)"]
            st.dataframe(df_bets, use_container_width=True, hide_index=True)
        else:
            st.warning("推奨買い目が生成されませんでした。")

        st.markdown("---")

        # 総合評価一覧テーブル
        st.subheader("📊 各艇の江戸川総合スコア詳細")
        table_rows = []
        for r in results_list:
            table_rows.append({
                "予測順位": f"{r['predicted_rank']}位",
                "艇番": f"{r['pit_no']}号艇",
                "進入": f"{r['entry_course']}コース",
                "総合スコア": r["total_score"],
                "選手基本": r["racer_base_subtotal"],
                "階級": r["rank_score"],
                "勝率": r["win_score"],
                "モーター": r["motor_score"],
                "平均ST": r["st_score"],
                "コース": r["course_score"],
                "展示": r["ex_eval_score"],
                "展示ST": r["ex_st_score"],
                "風＋水面": r["wind_tide_score"],
            })

        df_results = pd.DataFrame(table_rows)
        st.dataframe(df_results, use_container_width=True, hide_index=True)

        # --- 予想スナップショットの生成・セッション保存（江戸川専用） ---
        predictions_payload = []
        for r in results_list:
            pit = r["pit_no"]
            course = r["entry_course"]
            racer_col = edited_edo_df[f"{pit}号艇"]
            ex_col = edited_edo_df[f"{course}号艇"]

            ex_st_raw = str(ex_col.get("ST", "")).strip()
            is_flying = "f" in ex_st_raw.lower() or safe_float(ex_st_raw, 0.15) < 0.0

            score_breakdown = {
                "racer_base_subtotal": r["racer_base_subtotal"],
                "rank_score": r["rank_score"],
                "win_score": r["win_score"],
                "motor_score": r["motor_score"],
                "st_score": r["st_score"],
                "course_score": r["course_score"],
                "ex_eval_score": r["ex_eval_score"],
                "ex_st_score": r["ex_st_score"],
                "wind_tide_score": r["wind_tide_score"],
            }

            predictions_payload.append(
                {
                    "predicted_rank": r["predicted_rank"],
                    "pit_no": pit,
                    "entry_course": course,
                    "racer_id": str(racer_col.get("登録番号", "")).strip(),
                    "racer_name": str(racer_col.get("名前", "")).strip(),
                    "rank": str(racer_col.get("ランク", "")).strip() or "B2",
                    "total_score": r["total_score"],
                    "score_breakdown": score_breakdown,
                    "exhibition_time": safe_float(ex_col.get("展示"), None),
                    "exhibition_st": ex_st_raw,
                    "is_flying": is_flying,
                }
            )

        betting_payload = {
            "chassis_1st": edogawa_result.get("chassis_1st"),
            "development_rank": edogawa_result.get("development_rank"),
            "confidence": edogawa_result.get("confidence"),
            "betting_policy": edogawa_result.get("betting_policy"),
            "recommended_bets": bets_list,
        }

        snapshot = build_prediction_snapshot(
            venue_name=selected_venue,
            race_no=selected_race_no,
            logic_type="edogawa",
            weather_info=edogawa_weather_info,
            predictions=predictions_payload,
            betting_info=betting_payload,
            race_date=selected_date.strftime("%Y-%m-%d"),
        )

        app_root = Path(__file__).resolve().parents[1]
        saved_path = save_snapshot_to_daily_folder(
            snapshot=snapshot,
            output_dir=app_root / "exported_snapshots",
        )

        st.session_state["edo_last_saved_snapshot_path"] = str(saved_path)
        st.session_state["edo_last_saved_race_label"] = (
            f"{snapshot['race_info']['date']} / {snapshot['race_info']['venue_name']} "
            f"{snapshot['race_info']['race_no']}R（edogawa）"
        )

        # 1. edogawaPredictionPage 側の変数（updated_edo_courses / edited_edo_df）を使用
        courses_by_pit = {
            pit: updated_edo_courses[pit - 1]
            for pit in range(1, 7)
        }

        ex_rows = extract_exhibition_and_course_rows(
            grid_df=edited_edo_df,
            courses_by_pit=courses_by_pit,
            exhibition_by_course=True,
        )

        ex_payload = build_exhibition_payload(
            race_date=selected_date.strftime("%Y-%m-%d"),
            venue_name=selected_venue,
            race_no=selected_race_no,
            rows=ex_rows,
            logic_type="edogawa",
        )

        ex_dir = Path(__file__).resolve().parents[1] / "exported_snapshots"
        saved_ex_path = save_exhibition_json_to_folder(payload=ex_payload, output_dir=ex_dir)
        st.session_state["last_exhibition_json_path"] = str(saved_ex_path)

    except Exception as e:
        st.error(f"計算中にエラーが発生しました: {e}")

# --- 予想スナップショット（JSON）ダウンロードエリア ---
if "edo_last_saved_snapshot_path" in st.session_state:
    st.markdown("---")
    st.subheader("📁 予想スナップショット自動保存（JSON）")
    st.caption(f"直近反映レース: {st.session_state.get('edo_last_saved_race_label', '')}")
    st.code(st.session_state["edo_last_saved_snapshot_path"], language="text")

if "last_exhibition_json_path" in st.session_state:
    ex_path = Path(st.session_state["last_exhibition_json_path"])
    if ex_path.exists():
        st.caption(f"📄 展示・進入コースJSON出力先: `{ex_path}`")
        st.download_button(
            label=f"📥 {ex_path.name} をダウンロード",
            data=exhibition_file_to_json_bytes(ex_path),
            file_name=ex_path.name,
            mime="application/json",
            key=f"dl_exhibition_file_{ex_path.stem}",
        )